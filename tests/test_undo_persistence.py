from __future__ import annotations

import json
from pathlib import Path

from core import undo


def _sandbox(monkeypatch, tmp_path):
    store = tmp_path / "undo-store"
    monkeypatch.setattr(undo, "_STORE_DIR", store)
    monkeypatch.setattr(undo, "_STATE_PATH", store / "stack.json")
    monkeypatch.setattr(undo, "_BACKUP_DIR", store / "snapshots")
    root = tmp_path.resolve()

    def safe_path(raw):
        try:
            target = Path(raw).resolve(strict=False)
            return target if target == root or target.is_relative_to(root) else None
        except Exception:
            return None

    monkeypatch.setattr(undo, "_safe_path", safe_path)
    with undo._lock:
        undo._stack.clear()
        undo._persist_locked()
    return store


def _restart_stack():
    with undo._lock:
        undo._stack.clear()
        undo._load_persistent()


def test_created_file_undo_survives_restart_and_removes_only_original_state(
    tmp_path, monkeypatch
):
    _sandbox(monkeypatch, tmp_path)
    target = tmp_path / "new.txt"
    target.write_text("created by jarvis", encoding="utf-8")
    undo.push_undo(
        "created new.txt", lambda: "closure path should not run",
        durable={"kind": "remove_created", "path": str(target)},
    )

    undo.clear()
    _restart_stack()
    assert undo.peek() == "created new.txt"
    result = undo.undo_last()

    assert "Removed 'new.txt'" in result
    assert not target.exists()


def test_undo_refuses_to_delete_a_file_changed_after_creation(tmp_path, monkeypatch):
    _sandbox(monkeypatch, tmp_path)
    target = tmp_path / "new.txt"
    target.write_text("created by jarvis", encoding="utf-8")
    undo.push_undo(
        "created new.txt", lambda: "unsafe closure must not run",
        durable={"kind": "remove_created", "path": str(target)},
    )
    target.write_text("edited by the user", encoding="utf-8")

    result = undo.undo_last()
    assert "changed after the operation" in result
    assert target.read_text(encoding="utf-8") == "edited by the user"


def test_overwritten_text_restores_from_integrity_checked_backup_after_restart(
    tmp_path, monkeypatch
):
    store = _sandbox(monkeypatch, tmp_path)
    target = tmp_path / "notes.txt"
    target.write_text("original contents", encoding="utf-8")
    target.write_text("new contents", encoding="utf-8")
    undo.push_undo(
        "wrote to notes.txt", lambda: "unsafe closure must not run",
        durable={
            "kind": "restore_file", "path": str(target),
            "before_exists": True, "before_text": "original contents",
        },
    )

    persisted = json.loads((store / "stack.json").read_text(encoding="utf-8"))
    assert len(persisted["entries"]) == 1
    assert persisted["entries"][0]["descriptor"]["backup_name"].endswith(".bak")
    undo.clear()
    _restart_stack()
    result = undo.undo_last()

    assert "Restored the previous contents" in result
    assert target.read_text(encoding="utf-8") == "original contents"


def test_undo_will_not_overwrite_a_newer_file_version(tmp_path, monkeypatch):
    _sandbox(monkeypatch, tmp_path)
    target = tmp_path / "notes.txt"
    target.write_text("original", encoding="utf-8")
    target.write_text("jarvis edit", encoding="utf-8")
    undo.push_undo(
        "wrote to notes.txt", lambda: "unsafe closure must not run",
        durable={
            "kind": "restore_file", "path": str(target),
            "before_exists": True, "before_text": "original",
        },
    )
    target.write_text("newer user change", encoding="utf-8")

    result = undo.undo_last()
    assert "changed after the write" in result
    assert target.read_text(encoding="utf-8") == "newer user change"


def test_session_only_action_is_a_restart_barrier(tmp_path, monkeypatch):
    store = _sandbox(monkeypatch, tmp_path)
    target = tmp_path / "durable.txt"
    target.write_text("created", encoding="utf-8")
    undo.push_undo(
        "created durable.txt", lambda: "undo",
        durable={"kind": "remove_created", "path": str(target)},
    )
    undo.push_undo("changed volume", lambda: "volume restored")

    undo.clear()
    persisted = json.loads((store / "stack.json").read_text(encoding="utf-8"))
    assert persisted["entries"] == []
    assert undo.history() == []
