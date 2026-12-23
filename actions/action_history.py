"""Read-only access to the privacy-minimal action journal."""
from __future__ import annotations

import json
import time


def action_history(parameters: dict | None = None) -> str:
    params = parameters if isinstance(parameters, dict) else {}
    action = str(params.get("action") or "recent").strip().lower()
    if action != "recent":
        return "Unknown action. Use action='recent'."
    try:
        limit = max(1, min(50, int(params.get("limit") or 20)))
    except (TypeError, ValueError):
        return "The history limit must be an integer from 1 to 50."

    from core.action_journal import recent_actions
    rows = recent_actions(limit)
    if not rows:
        return "No action journal entries are available yet."

    safe_rows = []
    for row in rows:
        item = {
            "time": time.strftime(
                "%Y-%m-%d %H:%M:%S",
                time.localtime(float(row.get("timestamp") or 0)),
            ),
            "event": str(row.get("event") or "")[:20],
            "action_id": str(row.get("action_id") or "")[:16],
        }
        if row.get("tool"):
            item["tool"] = str(row["tool"])[:80]
        if isinstance(row.get("arguments"), dict):
            item["arguments"] = row["arguments"]
        if row.get("status"):
            item["status"] = str(row["status"])[:20]
        if row.get("duration_ms") is not None:
            item["duration_ms"] = row["duration_ms"]
        safe_rows.append(item)
    return json.dumps(safe_rows, ensure_ascii=False, indent=2)


TOOL = {
    "name": "action_history",
    "description": (
        "Read the recent local JARVIS action journal. Shows action start/finish, "
        "tool name, safe target metadata, status and duration. It never returns "
        "passwords, tokens, message bodies, form values, file contents, full paths "
        "or command lines. Use when the user asks what JARVIS recently did."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["recent"]},
            "limit": {"type": "INTEGER", "description": "How many recent journal events to return (1-50)."},
        },
        "required": ["action"],
    },
    "handler": action_history,
}
