from __future__ import annotations

import json
from pathlib import Path

from core import undo

_ORIGINAL_SAFE_PATH = undo._safe_path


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



def test_restart_resumes_when_process_stops_after_removing_a_created_file(
    tmp_path, monkeypatch
):
    _sandbox(monkeypatch, tmp_path)
    target = tmp_path / "created.txt"
    target.write_text("created", encoding="utf-8")
    undo.push_undo(
        "created created.txt", lambda: "closure should not run",
        durable={"kind": "remove_created", "path": str(target)},
    )

    original = undo._run_descriptor

    def apply_then_crash(descriptor):
        original(descriptor)
        raise RuntimeError("simulated process interruption after filesystem change")

    monkeypatch.setattr(undo, "_run_descriptor", apply_then_crash)
    first = undo.undo_last()
    assert "Could not finish undo" in first
    assert not target.exists()
    assert undo.peek() == "created created.txt"

    monkeypatch.setattr(undo, "_run_descriptor", original)
    _restart_stack()
    second = undo.undo_last()
    assert "already gone" in second
    assert not undo.can_undo()


def test_restart_resumes_when_process_stops_after_restoring_previous_file(
    tmp_path, monkeypatch
):
    _sandbox(monkeypatch, tmp_path)
    target = tmp_path / "notes.txt"
    target.write_text("original", encoding="utf-8")
    target.write_text("new contents", encoding="utf-8")
    undo.push_undo(
        "wrote to notes.txt", lambda: "closure should not run",
        durable={
            "kind": "restore_file", "path": str(target),
            "before_exists": True, "before_text": "original",
        },
    )

    original = undo._run_descriptor

    def apply_then_crash(descriptor):
        original(descriptor)
        raise RuntimeError("simulated process interruption after file restoration")

    monkeypatch.setattr(undo, "_run_descriptor", apply_then_crash)
    first = undo.undo_last()
    assert "Could not finish undo" in first
    assert target.read_text(encoding="utf-8") == "original"
    assert undo.peek() == "wrote to notes.txt"

    monkeypatch.setattr(undo, "_run_descriptor", original)
    _restart_stack()
    second = undo.undo_last()
    assert "already restored" in second
    assert target.read_text(encoding="utf-8") == "original"
    assert not undo.can_undo()


def test_directory_fingerprint_detects_same_size_content_replacement(
    tmp_path, monkeypatch
):
    _sandbox(monkeypatch, tmp_path)
    folder = tmp_path / "copy"
    folder.mkdir()
    child = folder / "data.txt"
    child.write_text("alpha", encoding="utf-8")
    before = undo._fingerprint(folder)
    original_mtime = child.stat().st_mtime_ns
    original_folder_mtime = folder.stat().st_mtime_ns

    child.write_text("bravo", encoding="utf-8")
    import os
    os.utime(child, ns=(original_mtime, original_mtime))
    os.utime(folder, ns=(original_folder_mtime, original_folder_mtime))

    assert not undo._matches(folder, before)


def test_oversized_files_are_not_given_restart_safe_undo(tmp_path, monkeypatch):
    _sandbox(monkeypatch, tmp_path)
    target = tmp_path / "large.bin"
    target.write_bytes(b"x" * (undo.MAX_HASH_BYTES + 1))
    assert undo._fingerprint(target) is None


def test_undo_path_validation_rejects_symlink_targets_and_parents(tmp_path, monkeypatch):
    _sandbox(monkeypatch, tmp_path)
    monkeypatch.setattr(undo, "_safe_path", _ORIGINAL_SAFE_PATH)
    monkeypatch.setattr("core.desktop_access.is_granted", lambda _scope: True)
    real_folder = tmp_path / "real"
    real_folder.mkdir()
    link = tmp_path / "alias"
    try:
        link.symlink_to(real_folder, target_is_directory=True)
    except (OSError, NotImplementedError):
        import pytest
        pytest.skip("symlink creation is unavailable on this runner")

    assert undo._safe_path(link / "file.txt") is None


def test_revoked_filesystem_permission_keeps_persistent_undo_until_regranted(
    tmp_path, monkeypatch
):
    _sandbox(monkeypatch, tmp_path)
    target = tmp_path / "revoked.txt"
    target.write_text("created", encoding="utf-8")
    undo.push_undo(
        "created revoked.txt", lambda: "closure should not run",
        durable={"kind": "remove_created", "path": str(target)},
    )
    undo.clear()
    _restart_stack()

    monkeypatch.setattr(undo, "_safe_path", _ORIGINAL_SAFE_PATH)
    monkeypatch.setattr("core.desktop_access.is_granted", lambda _scope: False)
    blocked = undo.undo_last()
    assert "permission is inactive" in blocked
    assert undo.peek() == "created revoked.txt"
    assert target.exists()

    monkeypatch.setattr("core.desktop_access.is_granted", lambda _scope: True)
    restored = undo.undo_last()
    assert "Removed 'revoked.txt'" in restored
    assert not target.exists()
