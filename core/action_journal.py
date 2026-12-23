"""Append-only, privacy-minimal journal for every built-in action dispatch.

The journal records intent and lifecycle, never secrets, message bodies, form
values, clipboard content, command lines, or full filesystem paths. It is
separate from the authorization-decision log: one answers "was it allowed?",
the other answers "what ran and how did it finish?".
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from core.app_paths import app_data_dir

_PATH = app_data_dir() / "memory" / "audit" / "actions.jsonl"
_LOCK = threading.RLock()
_MAX_BYTES = 8 * 1024 * 1024


def _short(value, limit: int = 100) -> str:
    return " ".join(str(value or "").split())[:limit]


def _leaf(value) -> str:
    raw = str(value or "").strip().strip('"').strip("'")
    if not raw:
        return ""
    try:
        return Path(raw.replace("\\", "/")).name[:120]
    except Exception:
        return raw.rsplit("/", 1)[-1].rsplit("\\", 1)[-1][:120]


def _safe_arguments(parameters: dict) -> dict:
    """Keep action context useful while refusing payloads and credential fields."""
    params = parameters if isinstance(parameters, dict) else {}
    safe = {}
    action = _short(params.get("action"), 48)
    if action:
        safe["action"] = action

    for key in ("app_name", "process_name"):
        value = _short(params.get(key), 100)
        if value:
            safe[key] = value
    target_label = _leaf(params.get("target"))
    if target_label:
        safe["target_name"] = target_label

    for key in ("path", "file_path", "destination", "name", "new_name"):
        value = _leaf(params.get(key))
        if value:
            safe[key + "_name"] = value

    raw_url = str(params.get("url") or "").strip()
    if raw_url:
        try:
            host = urlsplit(raw_url).hostname
        except Exception:
            host = None
        if host:
            safe["url_host"] = str(host)[:120]

    for key in ("x", "y", "x1", "y1", "x2", "y2", "count", "amount"):
        value = params.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            safe[key] = value

    # Record only lengths for payload-bearing fields; never persist their values.
    for key in ("text", "content", "message_text", "prompt", "query"):
        value = params.get(key)
        if isinstance(value, str) and value:
            safe[key + "_chars"] = min(len(value), 1_000_000)

    return safe


def _append(row: dict) -> None:
    try:
        _PATH.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        with _LOCK:
            # Bound growth without deleting the latest evidence. Rotate one
            # previous file; the active journal remains append-only.
            try:
                if _PATH.exists() and _PATH.stat().st_size >= _MAX_BYTES:
                    rotated = _PATH.with_suffix(".jsonl.1")
                    try:
                        rotated.unlink()
                    except FileNotFoundError:
                        pass
                    os.replace(_PATH, rotated)
            except OSError:
                pass
            with _PATH.open("a", encoding="utf-8") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
    except Exception:
        # Auditing must never prevent the user's requested operation.
        pass


def start_action(tool_name: str, parameters: dict | None = None) -> str:
    action_id = uuid.uuid4().hex
    _append({
        "timestamp": time.time(),
        "event": "started",
        "action_id": action_id,
        "tool": _short(tool_name, 80),
        "arguments": _safe_arguments(parameters or {}),
    })
    return action_id


def classify_result(result) -> str:
    value = str(result or "").strip().casefold()
    if "desktop_emergency_stop" in value or value.startswith("interrupted:"):
        return "interrupted"
    if any(term in value for term in (
        "action blocked", "access denied", "permission denied",
        "nothing was executed", "not authorized", "scope_required",
        "changed after the operation", "changed after the write",
        "already exists at the original location", "failed its integrity check",
        "undo_unavailable",
    )):
        return "blocked"
    if value.startswith(("error:", "could not ", "failed:", "tool '", "exception:")):
        return "failed"
    return "returned"


def finish_action(action_id: str, status: str, duration_ms: float) -> None:
    if not action_id:
        return
    allowed = {"returned", "blocked", "failed", "interrupted", "exception"}
    status = status if status in allowed else "failed"
    _append({
        "timestamp": time.time(),
        "event": "finished",
        "action_id": str(action_id)[:64],
        "status": status,
        "duration_ms": round(max(0.0, float(duration_ms)), 2),
    })


def recent_actions(limit: int = 30) -> list[dict]:
    """Return recent journal events with credentials and payloads already omitted."""
    limit = max(1, min(200, int(limit)))
    try:
        with _LOCK:
            lines = _PATH.read_text(encoding="utf-8").splitlines()[-limit:]
        output = []
        for line in lines:
            try:
                item = json.loads(line)
            except (ValueError, TypeError):
                continue
            if isinstance(item, dict):
                output.append(item)
        return output
    except (OSError, ValueError, TypeError):
        return []
