from __future__ import annotations

import json
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from actions import file_controller
from actions.desktop_access import desktop_access as desktop_access_action
from core import authorization, confirm, desktop_access
from core.action_loader import ActionRecord, ActionRegistry
from core.intelligence import perception
from core.intelligence.perception import collect_snapshot


def _patch_paths(tmp_path):
    return (
        patch.object(desktop_access, "_POLICY_PATH", tmp_path / "desktop_access.json"),
        patch.object(authorization, "_POLICY_PATH", tmp_path / "policy.json"),
        patch.object(authorization, "_AUDIT_PATH", tmp_path / "audit.jsonl"),
    )


def test_desktop_access_is_disabled_by_default(tmp_path):
    patches = _patch_paths(tmp_path)
    with patches[0], patches[1], patches[2]:
        assert desktop_access.is_granted() is False
        assert desktop_access.status()["scopes"] == []


def test_full_grant_persists_all_scopes_across_reads(tmp_path):
    patches = _patch_paths(tmp_path)
    with patches[0], patches[1], patches[2]:
        granted = desktop_access.grant()
        assert granted["enabled"] is True
        assert set(granted["scopes"]) == set(desktop_access.FULL_DESKTOP_SCOPES)
        assert desktop_access.is_granted()
        assert desktop_access.is_granted("filesystem")
        stored = json.loads((tmp_path / "desktop_access.json").read_text(encoding="utf-8"))
        assert stored["enabled"] is True


def test_revoke_removes_every_scope_and_persists(tmp_path):
    patches = _patch_paths(tmp_path)
    with patches[0], patches[1], patches[2]:
        desktop_access.grant()
        revoked = desktop_access.revoke()
        assert revoked["enabled"] is False
        assert revoked["scopes"] == []
        assert revoked["revoked_at"] is not None
        assert desktop_access.is_granted() is False


def test_only_local_desktop_tools_require_the_grant():
    assert desktop_access.requires_access("computer_control")
    assert desktop_access.requires_access("screen_perception")
    assert desktop_access.requires_access("file_controller")
    assert desktop_access.requires_access("focus_mode")
    assert desktop_access.requires_access("highlight_screen_target")
    assert desktop_access.requires_access("wait_for_guidance_click")
    assert desktop_access.requires_access("show_screen_marks")
    assert not desktop_access.requires_access("study_engine")
    assert not desktop_access.requires_access("web_search")


def test_registry_blocks_desktop_actions_until_grant_and_allows_after(tmp_path):
    patches = _patch_paths(tmp_path)
    calls = []
    record = ActionRecord(
        name="computer_control",
        valid=True,
        handler=lambda parameters: calls.append(parameters) or "executed",
    )
    registry = ActionRegistry({"computer_control": record}, logger=lambda *_: None)
    with patches[0], patches[1], patches[2]:
        blocked = registry.run("computer_control", {"action": "click"})
        assert "OBSERVER_MODE" in blocked
        assert calls == []
        desktop_access.grant()
        allowed = registry.run("computer_control", {"action": "click"})
        assert allowed == "executed"
        assert len(calls) == 1


def test_full_grant_does_not_silently_approve_code_execution():
    assert desktop_access.may_run_code_without_repeat_confirmation(
        "code_helper", "code_execution"
    ) is False
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        patches = _patch_paths(root)
        with patches[0], patches[1], patches[2]:
            desktop_access.grant()
            assert not desktop_access.may_run_code_without_repeat_confirmation(
                "code_helper", "code_execution"
            )
            assert not desktop_access.may_run_code_without_repeat_confirmation(
                "send_message", "code_execution"
            )
            assert not desktop_access.may_run_code_without_repeat_confirmation(
                "code_helper", "external_commitment"
            )



def test_filesystem_grant_allows_paths_outside_home_and_revoke_closes_them(tmp_path):
    home = tmp_path / "home"
    outside = tmp_path / "outside"
    home.mkdir()
    outside.mkdir()
    patches = _patch_paths(tmp_path)
    with (
        patches[0],
        patches[1],
        patches[2],
        patch.object(file_controller, "_SAFE_ROOTS", [home]),
    ):
        assert file_controller._is_safe_path(home)
        assert not file_controller._is_safe_path(outside)
        desktop_access.grant()
        assert file_controller._is_safe_path(outside)
        desktop_access.revoke()
        assert not file_controller._is_safe_path(outside)

def test_grant_requires_hud_confirmation_and_persists_only_after_acceptance(tmp_path):
    patches = _patch_paths(tmp_path)
    shown = []
    shown_event = threading.Event()
    results = []
    worker = None
    try:
        with patches[0], patches[1], patches[2]:
            confirm.bind(
                show=lambda title, detail: (shown.append((title, detail)), shown_event.set()),
                hide=lambda: None,
                log=lambda *_: None,
            )
            worker = threading.Thread(
                target=lambda: results.append(desktop_access_action({"action": "grant"}))
            )
            worker.start()
            assert shown_event.wait(1), "the HUD did not request the one-time grant"
            assert "Grant JARVIS full computer access?" in shown[0][0]
            assert desktop_access.is_granted() is False
            confirm.resolve(True)
            worker.join(2)
            assert not worker.is_alive(), "the grant tool did not receive the HUD decision"
            assert confirm.wait_for_workers(timeout=2)
            assert "FULL_DESKTOP_ACCESS_GRANTED" in results[0]
            assert desktop_access.is_granted() is True
    finally:
        if worker is not None and worker.is_alive():
            confirm.resolve(False)
            worker.join(1)
        confirm.bind(show=None, hide=None, log=None)


def test_revoke_stops_active_focus_window_monitor(tmp_path):
    patches = _patch_paths(tmp_path)
    with patches[0], patches[1], patches[2]:
        desktop_access.grant()
        with patch("actions.focus_mode.stop_for_desktop_revocation") as stop_focus:
            desktop_access.revoke()
        stop_focus.assert_called_once_with()
        assert not desktop_access.is_granted()


def test_screen_process_and_network_observation_are_blocked_without_grant():
    with patch.object(desktop_access, "has_scopes", return_value=False):
        for requested in (
            {"include_screen": True},
            {"include_screen_text": True},
            {"include_visual": True},
            {"include_processes": True},
            {"include_network": True},
            {"include_startup": True},
        ):
            try:
                collect_snapshot(**requested)
            except PermissionError as exc:
                assert "DESKTOP_SCOPE_REQUIRED" in str(exc)
            else:
                raise AssertionError(f"observation bypassed the desktop grant: {requested}")


def test_screen_process_and_network_observation_work_after_grant():
    with (
        patch.object(desktop_access, "has_scopes", return_value=True),
        patch.object(perception, "_system_metrics", return_value={"cpu_percent": 3}),
        patch.object(perception, "_process_summary", return_value=[{"name": "app.exe"}]),
        patch.object(perception, "_screen_snapshot", return_value={"app": "Editor"}),
    ):
        snapshot = collect_snapshot(
            include_screen=True,
            include_processes=True,
            include_network=True,
            include_tasks=False,
        )
    assert snapshot["screen"]["app"] == "Editor"
    assert snapshot["processes"] == [{"name": "app.exe"}]


def test_desktop_access_grant_and_revoke_are_classified_as_reversible():
    assert authorization.classify_action(
        "desktop_access", {"action": "grant"}
    ) == "reversible_change"
    assert authorization.classify_action(
        "desktop_access", {"action": "revoke"}
    ) == "reversible_change"
