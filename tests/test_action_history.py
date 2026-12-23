from __future__ import annotations

import json

from actions import action_history


def test_action_history_returns_only_safe_journal_fields(monkeypatch):
    monkeypatch.setattr(
        "core.action_journal.recent_actions",
        lambda limit: [{
            "timestamp": 1798000000,
            "event": "finished",
            "action_id": "1234567890abcdef",
            "tool": "file_controller",
            "arguments": {"action": "write", "name_name": "notes.txt"},
            "status": "returned",
            "duration_ms": 4.2,
            "secret": "must never appear",
        }],
    )
    result = json.loads(action_history.action_history({"action": "recent", "limit": 5}))
    assert result[0]["tool"] == "file_controller"
    assert result[0]["arguments"]["name_name"] == "notes.txt"
    assert "secret" not in result[0]


def test_action_history_rejects_invalid_action_and_limit():
    assert "Unknown action" in action_history.action_history({"action": "delete"})
    assert "integer" in action_history.action_history({"action": "recent", "limit": "many"})
