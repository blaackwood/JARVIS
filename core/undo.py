"""Shared undo stack with guarded, restart-safe recovery for file operations.

Handlers still own the meaning of an inverse operation. Closures remain the
fast in-session path; selected file operations may additionally provide a
small serializable descriptor so the undo survives an application restart.

A persistent undo is executed only when the affected item still matches the
post-action fingerprint. If the user or another application has changed it,
JARVIS refuses to overwrite or delete that newer state.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from core.app_paths import app_data_dir

MAX_DEPTH = 10
MAX_FINGERPRINT_ENTRIES = 3000
MAX_HASH_BYTES = 5 * 1024 * 1024
MAX_TREE_HASH_BYTES = 50 * 1024 * 1024

_STORE_DIR = app_data_dir() / "memory" / "undo"
_STATE_PATH = _STORE_DIR / "stack.json"
_BACKUP_DIR = _STORE_DIR / "snapshots"


@dataclass
class _Entry:
    label: str
    undo: Callable[[], str] | None = None
    descriptor: dict | None = None
    at: float = field(default_factory=time.time)


_stack: list[_Entry] = []
_lock = threading.RLock()


def _stored_path(raw: str | Path) -> Path | None:
    """Validate a persisted absolute path without granting access to it."""
    try:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            return None
        absolute = Path(os.path.abspath(str(candidate)))
        if not absolute.is_absolute():
            return None
        # Never follow a symlink in the target path or any parent component.
        # Otherwise a path that was safe when recorded could be redirected
        # elsewhere before an undo is replayed after restart.
        probe = absolute
        while probe != probe.parent:
            if probe.is_symlink():
                return None
            probe = probe.parent
        return absolute.resolve(strict=False)
    except Exception:
        return None


def _safe_path(raw: str | Path) -> Path | None:
    target = _stored_path(raw)
    if target is None:
        return None
    try:
        home = Path.home().resolve()
        if target == home or target.is_relative_to(home):
            return target
        # Full filesystem undo is allowed only while the original broad grant
        # remains active. A persisted descriptor cannot grant itself access.
        from core.desktop_access import is_granted
        if is_granted("filesystem"):
            return target
    except Exception:
        return None
    return None


def _fingerprint(path: str | Path) -> dict | None:
    target = Path(path)
    try:
        if target.is_symlink():
            return None
        if not target.exists():
            return {"exists": False}
        if target.is_file():
            stat = target.stat()
            if stat.st_size > MAX_HASH_BYTES:
                return None
            digest = hashlib.sha256()
            with target.open("rb") as stream:
                for chunk in iter(lambda: stream.read(128 * 1024), b""):
                    digest.update(chunk)
            return {
                "exists": True, "kind": "file",
                "size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns),
                "sha256": digest.hexdigest(),
            }
        if target.is_dir():
            digest = hashlib.sha256()
            entries = 0
            total_bytes = 0
            hashed_bytes = 0
            for root, dirs, files in os.walk(target, followlinks=False):
                dirs[:] = sorted(dirs)
                for name in sorted(dirs + files):
                    child = Path(root) / name
                    if child.is_symlink():
                        return None
                    stat = child.stat()
                    rel = child.relative_to(target).as_posix()
                    kind = "d" if child.is_dir() else "f"
                    content_hash = ""
                    if child.is_file():
                        if stat.st_size > MAX_HASH_BYTES:
                            return None
                        hashed_bytes += int(stat.st_size)
                        if hashed_bytes > MAX_TREE_HASH_BYTES:
                            return None
                        file_digest = hashlib.sha256()
                        with child.open("rb") as stream:
                            for chunk in iter(lambda: stream.read(128 * 1024), b""):
                                file_digest.update(chunk)
                        content_hash = file_digest.hexdigest()
                    item = f"{kind}|{rel}|{stat.st_size}|{stat.st_mtime_ns}|{content_hash}\n"
                    digest.update(item.encode("utf-8", "surrogatepass"))
                    entries += 1
                    total_bytes += int(stat.st_size) if child.is_file() else 0
                    if entries > MAX_FINGERPRINT_ENTRIES:
                        return None
            stat = target.stat()
            return {
                "exists": True, "kind": "directory",
                "entries": entries, "size": total_bytes,
                "mtime_ns": int(stat.st_mtime_ns),
                "tree_sha256": digest.hexdigest(),
            }
        return None
    except (OSError, ValueError):
        return None


def _matches(path: Path, expected: dict | None) -> bool:
    current = _fingerprint(path)
    return bool(current is not None and expected is not None and current == expected)


def _backup_path(name: str) -> Path | None:
    value = str(name or "")
    if not value or Path(value).name != value or not value.endswith(".bak"):
        return None
    try:
        root = _BACKUP_DIR.resolve()
        target = (_BACKUP_DIR / value).resolve(strict=False)
        return target if target.parent == root else None
    except Exception:
        return None


def _remove_backup(descriptor: dict | None) -> None:
    if not isinstance(descriptor, dict):
        return
    backup = _backup_path(descriptor.get("backup_name", ""))
    if backup is not None:
        try:
            backup.unlink(missing_ok=True)
        except OSError:
            pass


def _prepare_descriptor(raw: dict | None) -> dict | None:
    if not isinstance(raw, dict):
        return None
    desc = dict(raw)
    kind = str(desc.get("kind") or "")

    if kind in {"remove_created", "remove_copy"}:
        path = _safe_path(desc.get("path", ""))
        if path is None:
            return None
        fingerprint = _fingerprint(path)
        if not fingerprint or not fingerprint.get("exists"):
            return None
        desc = {"kind": kind, "path": str(path), "fingerprint": fingerprint}
        return desc

    if kind == "move_back":
        source = _safe_path(desc.get("source", ""))
        moved = _safe_path(desc.get("moved", ""))
        if source is None or moved is None or source == moved:
            return None
        fingerprint = _fingerprint(moved)
        if not fingerprint or not fingerprint.get("exists"):
            return None
        desc = {
            "kind": kind, "source": str(source), "moved": str(moved),
            "fingerprint": fingerprint,
        }
        return desc

    if kind == "restore_file":
        target = _safe_path(desc.get("path", ""))
        if target is None or (target.exists() and not target.is_file()):
            return None
        fingerprint = _fingerprint(target)
        if not fingerprint or not fingerprint.get("exists"):
            return None
        before_exists = bool(desc.get("before_exists"))
        prepared = {
            "kind": kind, "path": str(target),
            "before_exists": before_exists,
            "after_fingerprint": fingerprint,
        }
        if before_exists:
            before_text = desc.get("before_text")
            if not isinstance(before_text, str):
                return None
            _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            backup_name = uuid.uuid4().hex + ".bak"
            backup = _BACKUP_DIR / backup_name
            data = before_text.encode("utf-8")
            backup.write_bytes(data)
            prepared["backup_name"] = backup_name
            prepared["before_sha256"] = hashlib.sha256(data).hexdigest()
        return prepared

    if kind == "move_many_back":
        entries = desc.get("entries")
        if not isinstance(entries, list) or not entries or len(entries) > 1000:
            return None
        prepared_entries = []
        for item in entries:
            if not isinstance(item, dict):
                return None
            source = _safe_path(item.get("source", ""))
            moved = _safe_path(item.get("moved", ""))
            if source is None or moved is None or source == moved:
                return None
            fingerprint = _fingerprint(moved)
            if not fingerprint or not fingerprint.get("exists"):
                return None
            prepared_entries.append({
                "source": str(source), "moved": str(moved),
                "fingerprint": fingerprint,
            })
        created_dirs = []
        for raw_path in desc.get("created_dirs", []):
            path = _safe_path(raw_path)
            if path is not None:
                created_dirs.append(str(path))
        return {"kind": kind, "entries": prepared_entries,
                "created_dirs": created_dirs}

    return None


def _persist_locked() -> None:
    """Save only the durable suffix after the newest session-only undo entry."""
    _STORE_DIR.mkdir(parents=True, exist_ok=True)
    last_barrier = max(
        (index for index, entry in enumerate(_stack) if entry.descriptor is None),
        default=-1,
    )
    rows = []
    for entry in _stack[last_barrier + 1:]:
        if entry.descriptor is not None:
            rows.append({
                "label": entry.label[:120],
                "at": entry.at,
                "descriptor": entry.descriptor,
            })
    temp = _STATE_PATH.with_suffix(".json.tmp")
    temp.write_text(json.dumps({"version": 1, "entries": rows[-MAX_DEPTH:]},
                               ensure_ascii=False, indent=2), encoding="utf-8")
    with temp.open("rb") as stream:
        os.fsync(stream.fileno())
    os.replace(temp, _STATE_PATH)


def _load_persistent() -> None:
    try:
        raw = json.loads(_STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("version") != 1:
            return
        rows = raw.get("entries")
        if not isinstance(rows, list):
            return
        loaded = []
        for row in rows[-MAX_DEPTH:]:
            if not isinstance(row, dict) or not isinstance(row.get("descriptor"), dict):
                continue
            descriptor = row["descriptor"]
            # Validate paths and the descriptor shape before making it runnable.
            if _validate_loaded_descriptor(descriptor):
                loaded.append(_Entry(
                    label=str(row.get("label") or "previous file change")[:120],
                    descriptor=descriptor,
                    at=float(row.get("at") or time.time()),
                ))
        _stack.extend(loaded)
    except (OSError, ValueError, TypeError):
        return


def _validate_loaded_descriptor(desc: dict) -> bool:
    kind = desc.get("kind")
    if kind in {"remove_created", "remove_copy"}:
        return _stored_path(desc.get("path", "")) is not None and isinstance(desc.get("fingerprint"), dict)
    if kind == "move_back":
        return (_stored_path(desc.get("source", "")) is not None
                and _stored_path(desc.get("moved", "")) is not None
                and isinstance(desc.get("fingerprint"), dict))
    if kind == "restore_file":
        if _stored_path(desc.get("path", "")) is None or not isinstance(desc.get("after_fingerprint"), dict):
            return False
        if desc.get("before_exists"):
            return (_backup_path(desc.get("backup_name", "")) is not None
                    and bool(desc.get("before_sha256")))
        return True
    if kind == "move_many_back":
        entries = desc.get("entries")
        return (isinstance(entries, list) and 0 < len(entries) <= 1000
                and all(isinstance(x, dict)
                        and _stored_path(x.get("source", "")) is not None
                        and _stored_path(x.get("moved", "")) is not None
                        and isinstance(x.get("fingerprint"), dict)
                        for x in entries)
                and all(_stored_path(x) is not None for x in desc.get("created_dirs", [])))
    return False


def push_undo(label: str, undo_fn: Callable[[], str],
              *, durable: dict | None = None) -> None:
    """Register an inverse; selected file actions may persist a safe descriptor.

    An entry without a durable descriptor forms a persistence barrier: after a
    restart, JARVIS will not pretend an older file undo is still the latest
    change when a newer in-session operation could not be restored.
    """
    if not callable(undo_fn):
        return
    try:
        prepared = _prepare_descriptor(durable) if durable is not None else None
        if durable is not None and prepared is None:
            print(f"[Undo] durable inverse unavailable; refusing an unsafe in-memory inverse: {str(label)[:80]}")
            def _unavailable():
                return "UNDO_UNAVAILABLE: I could not safely fingerprint this change, so I left it untouched."
            undo_fn = _unavailable
        entry = _Entry(label=str(label)[:120], undo=undo_fn, descriptor=prepared)
        with _lock:
            _stack.append(entry)
            while len(_stack) > MAX_DEPTH:
                removed = _stack.pop(0)
                _remove_backup(removed.descriptor)
            _persist_locked()
    except Exception as exc:
        print(f"[Undo] push failed: {exc}")


def can_undo() -> bool:
    with _lock:
        return bool(_stack)


def peek() -> str:
    with _lock:
        return _stack[-1].label if _stack else ""


def history() -> list[str]:
    with _lock:
        return [entry.label for entry in reversed(_stack)]


def _run_descriptor(desc: dict) -> str:
    kind = desc.get("kind")

    if kind in {"remove_created", "remove_copy"}:
        target = _safe_path(desc.get("path", ""))
        if target is None:
            return "Undo blocked: the original filesystem permission is inactive, or a path now resolves through a symbolic link."
        if not target.exists():
            return f"'{target.name}' is already gone."
        if not _matches(target, desc.get("fingerprint")):
            return f"'{target.name}' changed after the operation; leaving it untouched."
        if target.is_dir():
            if kind == "remove_created" and any(target.iterdir()):
                return f"'{target.name}' is no longer empty; leaving it untouched."
            if kind == "remove_copy":
                shutil.rmtree(target)
            else:
                target.rmdir()
        else:
            target.unlink()
        return f"Removed '{target.name}'."

    if kind == "move_back":
        source = _safe_path(desc.get("source", ""))
        moved = _safe_path(desc.get("moved", ""))
        if source is None or moved is None:
            return "Undo blocked: the original filesystem permission is inactive, or a path now resolves through a symbolic link."
        if not moved.exists():
            if source.exists() and _matches(source, desc.get("fingerprint")):
                return f"'{source.name}' was already restored to its original location."
            return f"'{moved.name}' is no longer at the moved location."
        if source.exists():
            return f"'{source.name}' already exists at the original location; no file was overwritten."
        if not _matches(moved, desc.get("fingerprint")):
            return f"'{moved.name}' changed after the move; leaving it in place."
        source.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(moved), str(source))
        return f"'{source.name}' returned to {source.parent.name}/."

    if kind == "restore_file":
        target = _safe_path(desc.get("path", ""))
        if target is None:
            return "Undo blocked: the original filesystem permission is inactive, or a path now resolves through a symbolic link."

        backup_data = None
        before_digest = ""
        if desc.get("before_exists"):
            backup = _backup_path(desc.get("backup_name", ""))
            if backup is None or not backup.is_file():
                return "The saved pre-change copy is missing; the current file was left untouched."
            backup_data = backup.read_bytes()
            before_digest = hashlib.sha256(backup_data).hexdigest()
            if before_digest != desc.get("before_sha256"):
                return "The saved pre-change copy failed its integrity check; nothing was overwritten."
            if target.exists() and target.is_file():
                current = _fingerprint(target)
                if current and current.get("sha256") == before_digest:
                    return f"'{target.name}' was already restored to its previous contents."
        elif not target.exists():
            return f"'{target.name}' was already removed; it did not exist before the operation."

        if not target.exists() or not target.is_file():
            return f"'{target.name}' is no longer a file; nothing was overwritten."
        if not _matches(target, desc.get("after_fingerprint")):
            return f"'{target.name}' changed after the write; leaving the newer contents untouched."
        if desc.get("before_exists"):
            temporary = target.with_name(target.name + ".jarvis-undo-" + uuid.uuid4().hex)
            try:
                temporary.write_bytes(backup_data or b"")
                os.replace(temporary, target)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
            return f"Restored the previous contents of '{target.name}'."
        target.unlink()
        return f"Removed '{target.name}' — it did not exist before the operation."

    if kind == "move_many_back":
        restored = 0
        skipped = 0
        resolved_entries = []
        for item in desc.get("entries", []):
            source = _safe_path(item.get("source", ""))
            moved = _safe_path(item.get("moved", ""))
            if source is None or moved is None:
                return "Undo blocked: the original filesystem permission is no longer active or a path now resolves through a symbolic link."
            resolved_entries.append((item, source, moved))
        resolved_dirs = []
        for raw in desc.get("created_dirs", []):
            folder = _safe_path(raw)
            if folder is None:
                return "Undo blocked: the original filesystem permission is no longer active or a folder path now resolves through a symbolic link."
            resolved_dirs.append(folder)

        for item, source, moved in resolved_entries:
            if not moved.exists():
                if source.exists() and _matches(source, item.get("fingerprint")):
                    restored += 1
                else:
                    skipped += 1
                continue
            if source.exists() or not _matches(moved, item.get("fingerprint")):
                skipped += 1
                continue
            source.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(moved), str(source))
            restored += 1
        for folder in resolved_dirs:
            try:
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
            except OSError:
                pass
        return f"{restored} file(s) restored; {skipped} left untouched because they changed or conflicted."

    return "Undo blocked: this stored operation type is not supported."


def undo_last() -> str:
    """Reverse the newest tracked action and retain it until execution returns.

    The stack lock is held during the inverse so a concurrent action cannot be
    inserted ahead of it. If the process dies mid-undo, the durable descriptor
    remains on disk; its inverse operations are idempotent and can be resumed.
    """
    started = time.perf_counter()
    with _lock:
        entry = _stack[-1] if _stack else None
        action_id = ""
        try:
            from core.action_journal import start_action
            action_id = start_action(
                "undo_manager",
                {"action": "undo", "target": entry.label if entry else "nothing to undo"},
            )
        except Exception:
            pass

        if entry is None:
            result = ("There is nothing to undo. I only track changes I made myself "
                      "and have a safe inverse for.")
        else:
            try:
                detail = (_run_descriptor(entry.descriptor) if entry.descriptor is not None
                          else entry.undo() if entry.undo is not None else "") or ""
                result = (detail if str(detail).startswith("UNDO_UNAVAILABLE:")
                          else f"Undone: {entry.label}." + (f" {detail}" if detail else ""))
                retryable_block = str(detail).startswith(
                    "Undo blocked: the original filesystem permission"
                )
                if retryable_block:
                    result += " The undo remains saved; restore the required permission and try again."
                else:
                    # Keep the entry until the inverse has returned. If the process
                    # crashes before this point, restart can safely recognize an
                    # already-applied inverse and finish the stack update.
                    _stack.pop()
                    try:
                        _persist_locked()
                    except Exception as persist_error:
                        _stack.append(entry)
                        result += (
                            " The change was applied, but the undo journal could not "
                            f"be updated ({type(persist_error).__name__}); it remains "
                            "tracked for a safe retry."
                        )
                    else:
                        _remove_backup(entry.descriptor)
            except Exception as exc:
                # Keep the entry and any before-image: the next attempt can
                # inspect what changed and continue without losing recovery.
                result = f"Could not finish undo for '{entry.label}': {exc}"

        if action_id:
            try:
                from core.action_journal import finish_action, classify_result
                finish_action(action_id, classify_result(result),
                              (time.perf_counter() - started) * 1000)
            except Exception:
                pass
        return result


def clear() -> None:
    """Drop in-session closures while retaining restart-safe file undo entries."""
    with _lock:
        last_barrier = max(
            (index for index, entry in enumerate(_stack) if entry.descriptor is None),
            default=-1,
        )
        retained = [entry for entry in _stack[last_barrier + 1:]
                    if entry.descriptor is not None]
        _stack[:] = retained[-MAX_DEPTH:]
        for entry in _stack:
            # The descriptor is now the source of truth; release captured
            # in-memory contents/settings closures during shutdown.
            entry.undo = None
        _persist_locked()


def _cleanup_orphan_backups() -> None:
    """Remove snapshots left behind by a crash before/after a stack update."""
    try:
        referenced = {
            str(entry.descriptor.get("backup_name") or "")
            for entry in _stack if isinstance(entry.descriptor, dict)
        }
        if not _BACKUP_DIR.is_dir():
            return
        for item in _BACKUP_DIR.iterdir():
            if (item.suffix == ".bak" and not item.is_symlink()
                    and item.name not in referenced and item.is_file()):
                try:
                    item.unlink()
                except OSError:
                    pass
    except OSError:
        pass


_load_persistent()
_cleanup_orphan_backups()
