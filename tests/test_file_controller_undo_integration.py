from __future__ import annotations

import json
from pathlib import Path

from actions import file_controller
from core import undo


def _sandbox_undo(tmp_path, monkeypatch):
    store = tmp_path / "undo-state"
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
    monkeypatch.setattr(file_controller, "_SAFE_ROOTS", [root])
    with undo._lock:
        undo._stack.clear()
        undo._persist_locked()
    return store


def _restart_undo():
    with undo._lock:
        undo._stack.clear()
        undo._load_persistent()


def _run(action, **kwargs):
    return file_controller.file_controller({
        "action": action,
        **kwargs,
    })


def test_create_copy_move_rename_and_write_are_reversible_across_restart(
    tmp_path, monkeypatch
):
    store = _sandbox_undo(tmp_path, monkeypatch)
    workspace = tmp_path / "workspace"
    destination = tmp_path / "destination"
    workspace.mkdir()
    destination.mkdir()

    # Create: restart-safe removal of only the file JARVIS created.
    assert "File created" in _run(
        "create_file", path=str(workspace), name="created.txt", content="created"
    )
    created = workspace / "created.txt"
    assert created.read_text(encoding="utf-8") == "created"
    _restart_undo()
    assert "Removed 'created.txt'" in undo.undo_last()
    assert not created.exists()

    # Copy: undo removes the copy, never the source.
    source = workspace / "source.txt"
    source.write_text("source data", encoding="utf-8")
    assert "Copied:" in _run(
        "copy", path=str(workspace), name="source.txt", destination=str(destination)
    )
    copied = destination / "source.txt"
    assert copied.exists() and source.exists()
    _restart_undo()
    assert "Removed 'source.txt'" in undo.undo_last()
    assert not copied.exists() and source.exists()

    # Move: undo restores the original path.
    assert "Moved:" in _run(
        "move", path=str(workspace), name="source.txt", destination=str(destination)
    )
    moved = destination / "source.txt"
    assert moved.exists() and not source.exists()
    _restart_undo()
    assert "returned to" in undo.undo_last()
    assert source.exists() and not moved.exists()

    # Rename: undo returns the name to its prior value.
    assert "Renamed:" in _run(
        "rename", path=str(workspace), name="source.txt", new_name="renamed.txt"
    )
    renamed = workspace / "renamed.txt"
    assert renamed.exists() and not source.exists()
    _restart_undo()
    assert "returned to" in undo.undo_last()
    assert source.exists() and not renamed.exists()

    # Overwrite: restore the previous UTF-8 text from its checked backup.
    source.write_text("before", encoding="utf-8")
    assert "Written to" in _run(
        "write", path=str(workspace), name="source.txt", content="after"
    )
    assert source.read_text(encoding="utf-8") == "after"
    _restart_undo()
    assert "Restored the previous contents" in undo.undo_last()
    assert source.read_text(encoding="utf-8") == "before"

    persisted = json.loads((store / "stack.json").read_text(encoding="utf-8"))
    assert persisted["entries"] == []
