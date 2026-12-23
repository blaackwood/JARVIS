from __future__ import annotations

import json

from core import action_journal


def test_action_journal_records_lifecycle_without_sensitive_payloads(tmp_path, monkeypatch):
    path = tmp_path / "actions.jsonl"
    monkeypatch.setattr(action_journal, "_PATH", path)

    action_id = action_journal.start_action(
        "browser_control",
        {
            "action": "fill_form",
            "url": "https://example.test/private/account?token=hidden",
            "text": "private message body",
            "password": "super-secret",
            "api_key": "key-value",
            "name": "report.pdf",
            "path": r"C:\Users\person\Documents\report.pdf",
        },
    )
    action_journal.finish_action(action_id, "returned", 12.345)

    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    assert rows[0]["event"] == "started"
    assert rows[1]["event"] == "finished"
    assert rows[0]["action_id"] == rows[1]["action_id"] == action_id
    assert rows[0]["arguments"]["url_host"] == "example.test"
    assert rows[0]["arguments"]["name_name"] == "report.pdf"
    assert rows[0]["arguments"]["text_chars"] == len("private message body")
    serialized = path.read_text(encoding="utf-8")
    assert "private message body" not in serialized
    assert "super-secret" not in serialized
    assert "key-value" not in serialized
    assert "C:\\Users\\person" not in serialized
    assert rows[1]["duration_ms"] == 12.35


def test_action_journal_classifies_interruption_and_denials():
    assert action_journal.classify_result(
        "DESKTOP_EMERGENCY_STOP: operation interrupted"
    ) == "interrupted"
    assert action_journal.classify_result(
        "Access denied: nothing was executed."
    ) == "blocked"
    assert action_journal.classify_result("File created: notes.txt") == "returned"


def test_recent_actions_skips_corrupt_lines(tmp_path, monkeypatch):
    path = tmp_path / "actions.jsonl"
    monkeypatch.setattr(action_journal, "_PATH", path)
    path.write_text('{"event":"started"}\nnot-json\n{"event":"finished"}\n',
                    encoding="utf-8")
    assert [row["event"] for row in action_journal.recent_actions(5)] == [
        "started", "finished"
    ]



def test_action_registry_wraps_real_dispatch_with_journal_lifecycle(tmp_path, monkeypatch):
    from core.action_loader import ActionRegistry

    monkeypatch.setattr(action_journal, "_PATH", tmp_path / "actions.jsonl")
    registry = ActionRegistry({}, logger=lambda _message: None)
    registry._run_impl = lambda name, parameters, ctx=None: "File created: notes.txt"

    result = registry.run("file_controller", {"action": "create_file", "name": "notes.txt"})

    rows = [json.loads(line) for line in
            (tmp_path / "actions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert result == "File created: notes.txt"
    assert [row["event"] for row in rows] == ["started", "finished"]
    assert rows[0]["tool"] == "file_controller"
    assert rows[1]["status"] == "returned"


def test_action_registry_closes_journal_entry_when_dispatch_raises(tmp_path, monkeypatch):
    from core.action_loader import ActionRegistry

    monkeypatch.setattr(action_journal, "_PATH", tmp_path / "actions.jsonl")
    registry = ActionRegistry({}, logger=lambda _message: None)

    def _crash(_name, _parameters, _ctx=None):
        raise RuntimeError("private exception detail")

    registry._run_impl = _crash
    try:
        registry.run("failing_tool", {"action": "execute"})
    except RuntimeError:
        pass
    else:
        raise AssertionError("the dispatch exception should propagate")

    rows = [json.loads(line) for line in
            (tmp_path / "actions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["status"] == "exception"
    assert "private exception detail" not in json.dumps(rows)


def test_action_journal_does_not_store_full_target_paths_or_window_titles(tmp_path, monkeypatch):
    path = tmp_path / "actions.jsonl"
    monkeypatch.setattr(action_journal, "_PATH", path)
    action_id = action_journal.start_action(
        "screen_perception",
        {
            "action": "inspect",
            "target": r"C:\\Users\\person\\Documents\\private.docx",
            "window_title": "Private patient records - private.docx",
        },
    )
    action_journal.finish_action(action_id, "returned", 1)

    serialized = path.read_text(encoding="utf-8")
    rows = [json.loads(line) for line in serialized.splitlines()]
    assert rows[0]["arguments"]["target_name"] == "private.docx"
    assert "window_title" not in rows[0]["arguments"]
    assert "C:\\\\Users\\\\person" not in serialized
    assert "Private patient records" not in serialized
