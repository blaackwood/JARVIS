"""Portable JARVIS state shared between paired desktop installations.

Secrets and machine-bound settings stay local. This module exports the user-owned
state that can safely move between macOS and Windows.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any

from core.app_paths import app_data_dir

_VERSION = 1
_MAX_STATE_BYTES = 900_000
_MAX_TASK_FILE_BYTES = 4_000_000
_MAX_SYNC_FILE_BYTES = 2_000_000
_MAX_HISTORY_ROWS = 5_000
_SECRET_KEY = re.compile(
    r"(^|[_-])(api[_-]?key|access[_-]?(token|key)|refresh[_-]?token|worker[_-]?token|"
    r"pair[_-]?code|password|passwd|secret|client[_-]?secret|authorization|"
    r"cookie|private[_-]?key|credentials?|creds|auth|oauth|tokens?)([_-]|$)",
    re.IGNORECASE,
)
_LOCAL_KEY = re.compile(
    r"(^|[_-])(device[_-]?id|device[_-]?name|machine[_-]?id|hardware[_-]?id|"
    r"input[_-]?device|output[_-]?device|display[_-]?id|monitor[_-]?id|"
    r"audio[_-]?(input|output)[_-]?id|scheduler[_-]?id|window[_-]?(geometry|state)|"
    r"local[_-]?only|os[_-]?system|path|directory|folder|workdir)([_-]|$)",
    re.IGNORECASE,
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(\b(?:api[_ -]?key|access[_ -]?(?:token|key)|refresh[_ -]?token|worker[_ -]?token|"
    r"pair[_ -]?code|password|passwd|client[_ -]?secret|authorization|cookie|secret|token|"
    r"credential|creds|oauth)\b"
    r"\s*[:=]\s*)([\"']?)([^\s,;\"'}]+)"
)
_BEARER = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]{16,}")
_BASIC = re.compile(r"(?i)(\bBasic\s+)[A-Za-z0-9+/=]{20,}")
_LOCAL_KEYS = {
    "os_system", "input_device", "output_device", "local_only",
    "device_id", "device_name", "machine_id", "hardware_id", "window_geometry",
    "window_state", "display_id", "monitor_id", "audio_input_id", "audio_output_id",
}
_FILE_NAMES = {
    "memory/user_profile_dossier.md",
    "memory/news_history.json",
    "config/jarvis.ico",
}
_SQLITE_FILES = {"memory/study_engine.sqlite3"}
_TASK_FILE = re.compile(r"^[A-Za-z0-9_.-]{1,180}\.json$")


def _json_read(path: Path, default):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value
    except (OSError, ValueError, TypeError):
        return default


def _atomic_write(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".cloudsync.tmp")
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        try:
            path.chmod(mode)
        except OSError:
            pass
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _portable(value: Any, key: str = ""):
    normalized = str(key or "").strip().lower()
    if (normalized in _LOCAL_KEYS or _LOCAL_KEY.search(normalized)
            or _SECRET_KEY.search(normalized)):
        return None
    if isinstance(value, dict):
        result = {}
        for child_key, child_value in value.items():
            child = _portable(child_value, str(child_key))
            if child is not None:
                result[str(child_key)] = child
        return result
    if isinstance(value, list):
        return [item for item in (_portable(v) for v in value) if item is not None]
    if isinstance(value, str):
        value = _BEARER.sub(r"\1[REDACTED]", value)
        value = _BASIC.sub(r"\1[REDACTED]", value)
        value = _SECRET_ASSIGNMENT.sub(r"\1\2[REDACTED]", value)
        return value
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return str(value)


def _sanitized_json_bytes(raw: bytes) -> bytes:
    decoded = json.loads(raw.decode("utf-8"))
    safe = _portable(decoded)
    return json.dumps(safe, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _sanitized_text_bytes(raw: bytes) -> bytes:
    text = raw.decode("utf-8")
    text = _BEARER.sub(r"\1[REDACTED]", text)
    text = _BASIC.sub(r"\1[REDACTED]", text)
    text = _SECRET_ASSIGNMENT.sub(r"\1\2[REDACTED]", text)
    return text.encode("utf-8")


def _canonical_hash(value: dict) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _compressed_file(data: bytes) -> dict:
    if len(data) > _MAX_SYNC_FILE_BYTES:
        raise ValueError("A portable JARVIS file exceeds the 2 MB sync limit.")
    compressed = gzip.compress(data, compresslevel=6, mtime=0)
    return {
        "encoding": "gzip+base64",
        "sha256": hashlib.sha256(data).hexdigest(),
        "data": base64.b64encode(compressed).decode("ascii"),
    }


def _decode_file(value: dict) -> bytes:
    if not isinstance(value, dict) or value.get("encoding") != "gzip+base64":
        raise ValueError("Unsupported cloud file encoding.")
    encoded = str(value.get("data") or "")
    if len(encoded) > 3_000_000:
        raise ValueError("Cloud file payload is too large.")
    compressed = base64.b64decode(encoded, validate=True)
    with gzip.GzipFile(fileobj=BytesIO(compressed), mode="rb") as stream:
        raw = stream.read(_MAX_SYNC_FILE_BYTES + 1)
    if len(raw) > _MAX_SYNC_FILE_BYTES:
        raise ValueError("Decompressed cloud file exceeds the 2 MB limit.")
    return raw


def _sqlite_snapshot(path: Path) -> bytes:
    """Take a transactionally consistent SQLite snapshot, including committed WAL data."""
    with tempfile.TemporaryDirectory(prefix="jarvis-cloud-sqlite-") as tmp:
        destination = Path(tmp) / "snapshot.sqlite3"
        with sqlite3.connect(str(path), timeout=10) as source:
            with sqlite3.connect(str(destination), timeout=10) as backup:
                source.backup(backup, pages=256, sleep=0.05)
        return destination.read_bytes()


def _file_matches_snapshot(path: Path, snapshot: dict | None, *, sqlite=False,
                           sanitize_json=False, sanitize_text=False) -> bool:
    """Only apply server state when this file has not changed since it was sent."""
    if snapshot is None:
        return not path.exists()
    expected = str(snapshot.get("sha256") or "") if isinstance(snapshot, dict) else ""
    if not expected:
        return False
    if not path.is_file():
        return False
    try:
        if sqlite:
            current = _sqlite_snapshot(path)
        elif sanitize_json:
            current = _sanitized_json_bytes(path.read_bytes())
        elif sanitize_text:
            current = _sanitized_text_bytes(path.read_bytes())
        else:
            current = path.read_bytes()
    except (OSError, ValueError, UnicodeDecodeError, sqlite3.Error):
        return False
    return hashlib.sha256(current).hexdigest() == expected


def _portable_file_target(root: Path, relative: str):
    """Resolve only explicitly portable, non-executable user files."""
    if relative in _FILE_NAMES or relative in _SQLITE_FILES:
        return root / relative
    path = Path(relative)
    if relative.startswith("agents/") and path.name == relative.split("/", 1)[1] and path.suffix.lower() == ".md":
        return root / "agents" / path.name
    if relative.startswith("reports/") and path.name == relative.split("/", 1)[1] and path.suffix.lower() == ".md":
        return root / "reports" / path.name
    return None


def _routine_snapshot(data_root: Path) -> dict:
    path = data_root / "memory" / "routines.json"
    source = _json_read(path, {})
    source = source if isinstance(source, dict) else {}
    source_hash = _canonical_hash(source) if path.is_file() else ""
    source = source if isinstance(source, dict) else {}
    items = {}
    rows = source.get("routines") if isinstance(source.get("routines"), list) else []
    for original in rows:
        if not isinstance(original, dict):
            continue
        if str(original.get("source") or "") == "reminder":
            # Reminder objects have OS scheduler IDs; they have their own
            # platform-neutral /api/reminders sync endpoint.
            continue
        row = json.loads(json.dumps(original, ensure_ascii=False))
        options = row.get("options")
        if isinstance(options, dict):
            options.pop("jarvis_reminder", None)
            row["options"] = options
        row = _portable(row)
        builtin = str(original.get("builtin") or "").strip()
        rid = str(original.get("id") or "").strip()
        key = "builtin:" + builtin if original.get("system") and builtin else "routine:" + rid
        if rid and key not in {"routine:"} and isinstance(row, dict):
            items[key] = row
    return {
        "source_hash": source_hash,
        "meta": {
            "version": int(source.get("version") or 1),
            "quiet_hours": str(source.get("quiet_hours") or ""),
            "seeded": bool(source.get("seeded")),
        },
        "items": items,
    }


def collect_app_state() -> dict:
    """Build a size-bounded snapshot of portable settings, routines and tasks."""
    root = app_data_dir()
    config = _json_read(root / "config" / "api_keys.json", {})
    config = config if isinstance(config, dict) else {}
    settings = _portable(config) or {}

    routines = _routine_snapshot(root)
    task_files = {}
    task_root = root / "memory" / "tasks"
    if task_root.is_dir():
        for path in sorted(task_root.glob("*.json")):
            if not _TASK_FILE.fullmatch(path.name) or path.name.endswith(".tmp"):
                continue
            raw = path.read_bytes()
            if len(raw) > _MAX_TASK_FILE_BYTES:
                raise ValueError("A JARVIS task checkpoint exceeds the 4 MB sync limit.")
            try:
                raw = _sanitized_json_bytes(raw)
            except (UnicodeDecodeError, ValueError, TypeError):
                # Task JSON that cannot be safely parsed is omitted rather than
                # uploaded without credential filtering.
                continue
            # Compressed after recursively removing credential-bearing keys
            # and redacting bearer/basic tokens in text fields.
            task_files[path.name] = _compressed_file(raw)

    history = []
    history_path = root / "memory" / "conversations" / "history.jsonl"
    if history_path.is_file():
        with history_path.open("r", encoding="utf-8") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(row, dict) and row.get("speaker") in {"user", "assistant"} and row.get("text"):
                    clean = _portable(row)
                    if isinstance(clean, dict):
                        history.append(clean)
        history = history[-_MAX_HISTORY_ROWS:]

    files = {}
    for relative in sorted(_FILE_NAMES):
        path = root / relative
        if path.is_file():
            raw = path.read_bytes()
            try:
                raw = (_sanitized_json_bytes(raw) if path.suffix.lower() == ".json"
                       else _sanitized_text_bytes(raw))
            except (UnicodeDecodeError, ValueError, TypeError):
                continue
            files[relative] = _compressed_file(raw)
    for relative in sorted(_SQLITE_FILES):
        path = root / relative
        if path.is_file():
            files[relative] = _compressed_file(_sqlite_snapshot(path))

    agent_dir = root / "agents"
    if agent_dir.is_dir():
        for path in sorted(agent_dir.glob("*.md")):
            try:
                raw = _sanitized_text_bytes(path.read_bytes())
            except (OSError, UnicodeDecodeError):
                continue
            files["agents/" + path.name] = _compressed_file(raw)

    reports = root / "reports"
    if reports.is_dir():
        report_files = sorted(reports.glob("*.md"))
        if len(report_files) > 100:
            report_files = report_files[-100:]
        for path in report_files:
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            safe = _sanitized_text_bytes(text.encode("utf-8"))
            files["reports/" + path.name] = _compressed_file(safe)

    state = {
        "version": _VERSION,
        "settings": settings,
        "routines": routines,
        "tasks": task_files,
        "history": history,
        "files": files,
    }
    encoded = json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > _MAX_STATE_BYTES:
        raise ValueError("Portable JARVIS state exceeds the 900 KB cloud sync limit.")
    return state


def _overlay(local: dict, remote: dict) -> dict:
    result = dict(local)
    for key, value in remote.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _overlay(result[key], value)
        else:
            result[key] = value
    return result


def _write_routines(root: Path, snapshot: dict) -> None:
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("items"), dict):
        return
    path = root / "memory" / "routines.json"
    current = _json_read(path, {})
    current = current if isinstance(current, dict) else {}
    local_rows = current.get("routines") if isinstance(current.get("routines"), list) else []
    local_reminders = [
        row for row in local_rows
        if isinstance(row, dict) and str(row.get("source") or "") == "reminder"
    ]
    meta = snapshot.get("meta") if isinstance(snapshot.get("meta"), dict) else {}
    remote_rows = [
        row for row in snapshot["items"].values()
        if isinstance(row, dict) and str(row.get("source") or "") != "reminder"
    ]
    ids = {str(row.get("id") or "") for row in remote_rows}
    for row in local_reminders:
        if str(row.get("id") or "") not in ids:
            remote_rows.append(row)
    updated = {
        "version": int(meta.get("version") or 1),
        "quiet_hours": str(meta.get("quiet_hours") or ""),
        "seeded": bool(meta.get("seeded")),
        "routines": remote_rows,
    }
    try:
        from core.routines import desktop
        engine = desktop.engine()
    except Exception:
        engine = None
    if engine is not None:
        with engine._lock:
            engine._doc = updated
            engine._save()
            engine._wake.set()
    else:
        payload = json.dumps(updated, ensure_ascii=False, indent=2).encode("utf-8")
        _atomic_write(path, payload)


_MISSING = object()


def _same(left, right) -> bool:
    if left is _MISSING or right is _MISSING:
        return left is right
    return left == right


def _merge_local_value(base, local, remote):
    """Three-way local apply: keep edits made after the snapshot was sent."""
    if _same(remote, base):
        return local
    if _same(local, base):
        return remote
    if _same(local, remote):
        return local
    if isinstance(local, dict) and isinstance(remote, dict):
        base_map = base if isinstance(base, dict) else {}
        result = dict(local)
        for key in set(base_map) | set(local) | set(remote):
            value = _merge_local_value(
                base_map.get(key, _MISSING), local.get(key, _MISSING),
                remote.get(key, _MISSING)
            )
            if value is _MISSING:
                result.pop(key, None)
            else:
                result[key] = value
        return result
    return local


def _restore_sqlite_snapshot(target: Path, raw: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="jarvis-cloud-restore-") as tmp:
        staged = Path(tmp) / "incoming.sqlite3"
        staged.write_bytes(raw)
        with sqlite3.connect(str(staged), timeout=10) as source:
            with sqlite3.connect(str(target), timeout=10) as destination:
                source.backup(destination, pages=256, sleep=0.05)


def apply_app_state(state: dict | None, base_state: dict | None = None) -> dict:
    """Apply server state without replacing local secrets/devices or in-flight edits."""
    if not isinstance(state, dict) or int(state.get("version") or 0) < 1:
        return {"settings": False, "routines": False, "tasks": 0, "history": 0, "files": 0}

    root = app_data_dir()
    changed = {
        "settings": False, "routines": False, "tasks": 0,
        "tasks_deleted": 0, "history": 0, "files": 0
    }

    settings = state.get("settings")
    if isinstance(settings, dict):
        path = root / "config" / "api_keys.json"
        local = _json_read(path, {})
        local = local if isinstance(local, dict) else {}
        base_settings = base_state.get("settings") if isinstance(base_state, dict) else None
        if not isinstance(base_settings, dict):
            base_settings = {}
        merged = _merge_local_value(base_settings, local, settings)
        if merged != local:
            _atomic_write(path, json.dumps(merged, ensure_ascii=False, indent=2).encode("utf-8"))
            changed["settings"] = True

    routines = state.get("routines")
    if isinstance(routines, dict):
        base_routines = base_state.get("routines") if isinstance(base_state, dict) else None
        source_hash = base_routines.get("source_hash") if isinstance(base_routines, dict) else None
        routine_path = root / "memory" / "routines.json"
        before = _json_read(routine_path, {})
        # If the local routine store changed after upload, keep those live edits;
        # they will be sent on the next periodic sync instead of being lost.
        current_routines = _json_read(routine_path, {}) if routine_path.is_file() else {}
        unchanged = (_canonical_hash(current_routines) == source_hash
                     if routine_path.is_file() and source_hash else not routine_path.exists())
        if unchanged:
            _write_routines(root, routines)
        after = _json_read(routine_path, {})
        changed["routines"] = before != after

    task_files = state.get("tasks")
    if isinstance(task_files, dict):
        task_root = root / "memory" / "tasks"
        for name, encoded in task_files.items():
            if not isinstance(name, str) or not _TASK_FILE.fullmatch(name) or name.endswith(".tmp"):
                continue
            raw = _decode_file(encoded)
            target = task_root / name
            base_tasks = base_state.get("tasks") if isinstance(base_state, dict) else None
            base_file = base_tasks.get(name) if isinstance(base_tasks, dict) else None
            if not _file_matches_snapshot(target, base_file, sanitize_json=True):
                continue
            if not target.is_file() or target.read_bytes() != raw:
                _atomic_write(target, raw)
                changed["tasks"] += 1
        base_tasks = base_state.get("tasks") if isinstance(base_state, dict) else None
        if isinstance(base_tasks, dict):
            for name, base_file in base_tasks.items():
                if name in task_files or not isinstance(name, str) or not _TASK_FILE.fullmatch(name):
                    continue
                target = task_root / name
                if _file_matches_snapshot(target, base_file, sanitize_json=True):
                    try:
                        target.unlink(missing_ok=True)
                        changed["tasks_deleted"] += 1
                    except OSError:
                        pass

    remote_history = state.get("history")
    if isinstance(remote_history, list):
        path = root / "memory" / "conversations" / "history.jsonl"
        local_rows = []
        if path.is_file():
            with path.open("r", encoding="utf-8") as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                    except (ValueError, TypeError):
                        continue
                    if isinstance(row, dict):
                        local_rows.append(row)
        combined = {}
        for row in local_rows + [r for r in remote_history if isinstance(r, dict)]:
            key = (str(row.get("timestamp") or ""), str(row.get("session_id") or ""),
                   str(row.get("speaker") or ""), str(row.get("text") or ""))
            combined[key] = row
        ordered = sorted(combined.values(), key=lambda row: str(row.get("timestamp") or ""))
        if ordered != local_rows:
            payload = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
                              for row in ordered).encode("utf-8")
            _atomic_write(path, payload)
            changed["history"] = max(0, len(ordered) - len(local_rows))

    files = state.get("files")
    if isinstance(files, dict):
        for relative, encoded in files.items():
            if not isinstance(relative, str):
                continue
            target = _portable_file_target(root, relative)
            if target is None:
                continue
            base_files = base_state.get("files") if isinstance(base_state, dict) else None
            base_file = base_files.get(relative) if isinstance(base_files, dict) else None
            is_sqlite = relative in _SQLITE_FILES
            is_text = relative.endswith(".md") and not is_sqlite
            if not _file_matches_snapshot(
                target, base_file, sqlite=is_sqlite,
                sanitize_json=relative.endswith(".json"),
                sanitize_text=is_text,
            ):
                continue
            raw = _decode_file(encoded)
            if is_sqlite:
                current_hash = hashlib.sha256(_sqlite_snapshot(target)).hexdigest() if target.is_file() else ""
                incoming_hash = hashlib.sha256(raw).hexdigest()
                if current_hash != incoming_hash:
                    _restore_sqlite_snapshot(target, raw)
                    changed["files"] += 1
            elif not target.is_file() or target.read_bytes() != raw:
                _atomic_write(target, raw)
                changed["files"] += 1

        # Deletions propagate only when the local file is byte-for-byte the
        # version this desktop uploaded. Local edits in flight are never removed.
        base_files = base_state.get("files") if isinstance(base_state, dict) else None
        if isinstance(base_files, dict):
            for relative, base_file in base_files.items():
                if relative in files:
                    continue
                target = _portable_file_target(root, relative)
                if target is None:
                    continue
                is_sqlite = relative in _SQLITE_FILES
                is_text = relative.endswith(".md") and not is_sqlite
                if _file_matches_snapshot(
                    target, base_file, sqlite=is_sqlite,
                    sanitize_json=relative.endswith(".json"),
                    sanitize_text=is_text,
                ):
                    try:
                        target.unlink(missing_ok=True)
                        changed["files"] += 1
                    except OSError:
                        pass
    return changed
