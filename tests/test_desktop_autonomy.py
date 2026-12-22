from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import patch

from core import authorization, desktop_access, desktop_control


class TestDesktopAutonomy:
    def setup_method(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.policy_path = root / "policy.json"
        self.audit_path = root / "decisions.jsonl"
        self.access_path = root / "desktop_access.json"
        self.stop_path = root / "desktop_control.json"
        self.patches = [
            patch.object(authorization, "_POLICY_PATH", self.policy_path),
            patch.object(authorization, "_AUDIT_PATH", self.audit_path),
            patch.object(desktop_access, "_POLICY_PATH", self.access_path),
            patch.object(desktop_control, "_STOP_PATH", self.stop_path),
        ]
        for item in self.patches:
            item.start()
        desktop_control.clear_emergency_stop("test_setup")

    def teardown_method(self):
        desktop_control.clear_emergency_stop("test_teardown")
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_default_mode_is_read_only_observer(self):
        assert authorization.get_policy()["mode"] == "observer"
        allowed, _ = desktop_control.mode_allows_action(
            "computer_control", {"action": "screenshot"}, "read_only"
        )
        assert allowed
        allowed, reason = desktop_control.mode_allows_action(
            "computer_control", {"action": "click"}, "reversible_change"
        )
        assert not allowed
        assert "OBSERVER_MODE" in reason

    def test_mode_policy_migrates_legacy_value_to_autonomous(self):
        self.policy_path.parent.mkdir(parents=True, exist_ok=True)
        self.policy_path.write_text(
            '{"version":1,"mode":"autonomous_balanced","classes":{}}',
            encoding="utf-8",
        )
        assert authorization.get_policy()["mode"] == "autonomous"

    def test_mode_switch_persists_and_is_audited(self):
        authorization.set_mode("assisted")
        assert authorization.get_policy()["mode"] == "assisted"
        assert "desktop_autonomy_mode_changed" in self.audit_path.read_text(encoding="utf-8")

    def test_mode_scope_sets_are_progressively_broader(self):
        observer = set(desktop_access.scopes_for_mode("observer"))
        assisted = set(desktop_access.scopes_for_mode("assisted"))
        autonomous = set(desktop_access.scopes_for_mode("autonomous"))
        full = set(desktop_access.scopes_for_mode("full_access"))
        assert observer == {"screen_observation", "processes"}
        assert observer < assisted < autonomous < full
        assert "terminal" not in autonomous
        assert "filesystem_workspace" in autonomous
        assert "filesystem" not in autonomous

    def test_partial_scope_grant_does_not_claim_full_access(self):
        granted = desktop_access.grant_scopes(
            desktop_access.scopes_for_mode("observer"), reference="observer"
        )
        assert granted["enabled"] is True
        assert desktop_access.has_scopes(("screen_observation", "processes"))
        assert not desktop_access.is_granted()
        assert desktop_access.missing_scopes(("filesystem",)) == ["filesystem"]

    def test_scope_map_distinguishes_reading_from_interaction(self):
        assert desktop_access.required_scopes(
            "screen_perception", {"action": "inspect"}
        ) == ("screen_observation",)
        assert desktop_access.required_scopes(
            "screen_perception", {"action": "click", "target": "Save"}
        ) == ("screen_observation", "keyboard_mouse")
        assert desktop_access.required_scopes(
            "file_controller", {"action": "list"}
        ) == ("filesystem_workspace",)
        assert desktop_access.required_scopes(
            "file_processor", {"action": "convert"}
        ) == ("filesystem",)
        assert desktop_access.required_scopes(
            "jarvis_intelligence", {"include_screen": True}
        ) == ("screen_observation",)
        assert desktop_access.required_scopes(
            "jarvis_intelligence", {"include_devices": True}
        ) == ("devices",)

    def test_assisted_allows_controls_but_not_unattended_missions(self):
        desktop_access.grant_scopes(desktop_access.scopes_for_mode("assisted"))
        authorization.set_mode("assisted")
        allowed, _ = desktop_control.mode_allows_action(
            "computer_control", {"action": "click"}, "reversible_change"
        )
        assert allowed
        allowed, reason = desktop_control.mode_allows_action(
            "jarvis_intelligence", {"action": "mission_start"}, "reversible_change"
        )
        assert not allowed
        assert "MISSION_REQUIRES_AUTONOMOUS_MODE" in reason

    def test_observer_keeps_mission_safety_controls_available(self):
        allowed, _ = desktop_control.mode_allows_action(
            "jarvis_intelligence", {"action": "mission_cancel"}, "reversible_change"
        )
        assert allowed
        allowed, _ = desktop_control.mode_allows_action(
            "jarvis_intelligence", {"action": "mission_pause"}, "reversible_change"
        )
        assert allowed
        allowed, _ = desktop_control.mode_allows_action(
            "jarvis_intelligence", {"action": "mission_start"}, "reversible_change"
        )
        assert not allowed
    def test_autonomous_allows_persisted_multi_step_missions(self):
        desktop_access.grant_scopes(desktop_access.scopes_for_mode("autonomous"))
        authorization.set_mode("autonomous")
        allowed, _ = desktop_control.mode_allows_action(
            "jarvis_intelligence", {"action": "mission_start"}, "reversible_change"
        )
        assert allowed
        assert desktop_access.has_scopes(("filesystem_workspace",))
        assert not desktop_access.has_scopes(("filesystem", "terminal"))

    def test_full_access_requires_all_scopes(self):
        authorization.set_mode("full_access")
        allowed, reason = desktop_control.mode_allows_action(
            "computer_control", {"action": "click"}, "reversible_change"
        )
        assert not allowed
        assert "FULL_ACCESS_NOT_GRANTED" in reason
        desktop_access.grant()
        allowed, _ = desktop_control.mode_allows_action(
            "computer_control", {"action": "click"}, "reversible_change"
        )
        assert allowed

    def test_emergency_stop_latches_and_blocks_new_desktop_actions(self):
        desktop_access.grant_scopes(desktop_access.scopes_for_mode("assisted"))
        authorization.set_mode("assisted")
        assert desktop_control.begin_operation("computer_control")
        with patch("core.intelligence.desktop.ensure", side_effect=RuntimeError("test isolation")):
            state = desktop_control.emergency_stop("escape")
        assert state["stopped"] is True
        assert state["active_total"] == 1
        allowed, reason = desktop_control.mode_allows_action(
            "computer_control", {"action": "click"}, "reversible_change"
        )
        assert not allowed
        assert "DESKTOP_EMERGENCY_STOP" in reason
        desktop_control.end_operation("computer_control")
        assert desktop_control.clear_emergency_stop("human_confirmed_resume")
        assert not desktop_control.is_stopped()


    def test_emergency_stop_stays_latched_if_persistent_flag_cannot_be_cleared(self):
        with patch("core.intelligence.desktop.ensure", side_effect=RuntimeError("test isolation")):
            desktop_control.emergency_stop("escape")
        with patch.object(desktop_control, "_write_stop_state", return_value=False):
            assert desktop_control.clear_emergency_stop("human_confirmed_resume") is False
        assert desktop_control.is_stopped()
    def test_emergency_stop_survives_an_application_restart(self):
        with patch("core.intelligence.desktop.ensure", side_effect=RuntimeError("test isolation")):
            desktop_control.emergency_stop("escape")
        assert self.stop_path.exists()
        desktop_control._STOP.clear()
        desktop_control._STOP_REASON = ""
        desktop_control._STOP_AT = 0.0
        assert desktop_control._load_stop_state()
        assert desktop_control.is_stopped()
        assert desktop_control.stop_status()["reason"] == "escape"
        assert desktop_control.clear_emergency_stop("human_confirmed_resume")
        assert not self.stop_path.exists()
    def test_permissions_expire_automatically(self):
        with patch("core.desktop_access.time.time", return_value=1000.0):
            desktop_access.grant_scopes(
                desktop_access.scopes_for_mode("observer"),
                reference="observer", ttl_seconds=3600,
            )
            assert desktop_access.has_scopes(("screen_observation",))
            assert desktop_access.status()["expires_at"] == 4600.0
        with patch("core.desktop_access.time.time", return_value=4601.0):
            assert not desktop_access.has_scopes(("screen_observation",))
            assert desktop_access.missing_scopes(("screen_observation",)) == ["screen_observation"]
            assert desktop_access.status()["enabled"] is False

    def test_downgrading_mode_removes_previous_higher_scopes(self):
        authorization.set_mode("full_access")
        desktop_access.grant_scopes(desktop_access.scopes_for_mode("full_access"))
        assert desktop_access.has_scopes(("system_settings", "terminal"))
        desktop_access.grant_scopes(desktop_access.scopes_for_mode("observer"))
        authorization.set_mode("observer")
        assert desktop_access.has_scopes(("screen_observation",))
        assert not desktop_access.has_scopes((
            "system_settings", "terminal", "filesystem", "filesystem_workspace"
        ))

    def test_old_full_grant_cannot_bypass_a_lower_active_mode(self):
        desktop_access.grant()
        authorization.set_mode("autonomous")
        assert desktop_access.has_scopes(("filesystem_workspace",))
        assert not desktop_access.has_scopes((
            "filesystem", "terminal", "system_settings", "devices"
        ))
        assert desktop_access.status()["scopes"] == list(
            desktop_access.scopes_for_mode("autonomous")
        )
        assert desktop_access.is_granted("filesystem") is False
        assert desktop_access.is_granted() is False
    def test_legacy_persistent_grant_migrates_to_24_hour_expiry(self):
        import json
        self.access_path.parent.mkdir(parents=True, exist_ok=True)
        legacy = {
            "version": 1,
            "enabled": True,
            "scopes": [
                "screen_observation", "keyboard_mouse", "applications",
                "filesystem", "terminal", "processes", "browser", "system_settings",
            ],
            "granted_at": 1000.0,
            "revoked_at": None,
            "platform": "Windows",
        }
        self.access_path.write_text(json.dumps(legacy), encoding="utf-8")
        authorization.set_mode("full_access")
        with patch("core.desktop_access.time.time", return_value=1001.0):
            assert desktop_access.status()["enabled"] is True
            assert desktop_access.has_scopes(("filesystem", "system_settings"))
            assert desktop_access.is_granted() is False
            assert desktop_access.status()["expires_at"] == 87400.0
        with patch("core.desktop_access.time.time", return_value=87401.0):
            assert not desktop_access.is_granted()
            assert desktop_access.status()["enabled"] is False
    def test_permission_duration_is_bounded(self):
        import pytest
        with pytest.raises(ValueError):
            desktop_access.grant_scopes(("screen_observation",), ttl_seconds=60)
        with pytest.raises(ValueError):
            desktop_access.grant_scopes(("screen_observation",), ttl_seconds=8 * 86400)
    def test_read_only_desktop_observation_remains_available_after_emergency_stop(self):
        from core.action_loader import ActionRecord, ActionRegistry

        desktop_access.grant_scopes(desktop_access.scopes_for_mode("observer"))
        authorization.set_mode("observer")
        calls = []
        registry = ActionRegistry(
            {"computer_control": ActionRecord(
                name="computer_control", valid=True,
                handler=lambda parameters: calls.append(parameters) or "observed",
            )},
            logger=lambda *_: None,
        )
        with patch("core.intelligence.desktop.ensure", side_effect=RuntimeError("test isolation")):
            desktop_control.emergency_stop("test")
        result = registry.run("computer_control", {"action": "screenshot"})
        assert result == "observed"
        assert calls == [{"action": "screenshot"}]

    def test_mission_cancel_remains_available_after_emergency_stop(self):
        from core.action_loader import ActionRecord, ActionRegistry

        calls = []
        registry = ActionRegistry(
            {"jarvis_intelligence": ActionRecord(
                name="jarvis_intelligence", valid=True,
                handler=lambda parameters: calls.append(parameters) or "cancelled",
            )},
            logger=lambda *_: None,
        )
        with patch("core.intelligence.desktop.ensure", side_effect=RuntimeError("test isolation")):
            desktop_control.emergency_stop("test")
        result = registry.run("jarvis_intelligence", {"action": "mission_cancel"})
        assert result == "cancelled"
        assert calls == [{"action": "mission_cancel"}]
    def test_observer_action_registry_blocks_desktop_modification(self):
        from core.action_loader import ActionRecord, ActionRegistry

        calls = []
        record = ActionRecord(
            name="computer_control",
            valid=True,
            handler=lambda parameters: calls.append(parameters) or "clicked",
        )
        registry = ActionRegistry(
            {"computer_control": record}, logger=lambda *_: None
        )
        result = registry.run(
            "computer_control", {"action": "click", "target": "Open"}
        )
        assert "OBSERVER_MODE" in result
        assert calls == []

    def test_device_registry_calls_need_explicit_device_scope(self):
        from core.action_loader import ActionRecord, ActionRegistry

        calls = []
        record = ActionRecord(
            name="home_assistant",
            valid=True,
            handler=lambda parameters: calls.append(parameters) or "status",
        )
        registry = ActionRegistry(
            {"home_assistant": record}, logger=lambda *_: None
        )
        result = registry.run("home_assistant", {"action": "status"})
        assert "DESKTOP_SCOPE_REQUIRED" in result
        assert calls == []
    def test_device_integrations_require_full_access_scope(self):
        assert "devices" not in desktop_access.scopes_for_mode("autonomous")
        assert "devices" in desktop_access.scopes_for_mode("full_access")
        assert desktop_access.required_scopes(
            "home_assistant", {"action": "status"}
        ) == ("devices",)
        assert desktop_access.required_scopes(
            "mqtt_control", {"action": "discover"}
        ) == ("devices",)
        assert desktop_access.required_scopes(
            "jarvis_intelligence", {"action": "watch_add", "source": "home_assistant"}
        ) == ("devices",)
        assert desktop_access.required_scopes(
            "jarvis_intelligence", {"action": "watch_add", "source": "system"}
        ) == ("processes",)
        assert desktop_access.required_scopes(
            "jarvis_intelligence", {"action": "watch_add", "source": "anticipation"}
        ) == ("processes",)
    def test_task_engine_refuses_to_start_mission_outside_autonomous_mode(self):
        import pytest
        from core.tasks.engine import TaskEngine

        engine = TaskEngine(
            Path(self.temp.name) / "tasks",
            Path(self.temp.name) / "reports",
            [Path(self.temp.name) / "agents"],
            autostart=False,
            log=lambda *_: None,
        )
        with pytest.raises(RuntimeError, match="MISSION_AUTONOMY_BLOCKED"):
            engine.start("Inspect the desktop and complete a task.", agent="mission_commander")

    def test_task_engine_recovers_running_mission_as_paused_when_emergency_stop_is_active(self):
        from core.tasks.engine import TaskEngine

        base = Path(self.temp.name)
        desktop_access.grant()
        engine = TaskEngine(
            base / "tasks", base / "reports", [base / "agents"],
            autostart=False, log=lambda *_: None,
        )
        task = engine.start("Inspect the desktop and complete a task.", agent="mission_commander")
        engine.store.update(task["id"], status="running")
        with patch("core.intelligence.desktop.ensure", side_effect=RuntimeError("test isolation")):
            desktop_control.emergency_stop("test_recovery")
        recovered = TaskEngine(
            base / "tasks", base / "reports", [base / "agents"],
            autostart=False, log=lambda *_: None,
        )
        row = recovered.get(task["id"])
        assert row["status"] == "paused"
        assert "emergency stop" in row["pause_reason"].lower()
    def test_persistent_watch_does_not_probe_after_mode_downgrade(self):
        from core.intelligence.watch_engine import WatchEngine

        desktop_access.grant_scopes(desktop_access.scopes_for_mode("autonomous"))
        authorization.set_mode("autonomous")
        probes = []
        engine = WatchEngine(
            Path(self.temp.name) / "watches.json",
            probe=lambda watch: probes.append(watch) or 99.0,
            clock=lambda: 10000.0,
            autostart=False,
        )
        engine.add(
            source="system", target="cpu", condition="above",
            value=50, interval_seconds=10,
        )
        authorization.set_mode("observer")
        assert engine.poll_once() == []
        assert probes == []

    def test_persistent_watch_does_not_probe_during_emergency_stop(self):
        from core.intelligence.watch_engine import WatchEngine

        desktop_access.grant_scopes(desktop_access.scopes_for_mode("autonomous"))
        authorization.set_mode("autonomous")
        probes = []
        engine = WatchEngine(
            Path(self.temp.name) / "watches.json",
            probe=lambda watch: probes.append(watch) or 99.0,
            clock=lambda: 10000.0,
            autostart=False,
        )
        engine.add(
            source="system", target="cpu", condition="above",
            value=50, interval_seconds=10,
        )
        with patch("core.intelligence.desktop.ensure", side_effect=RuntimeError("test isolation")):
            desktop_control.emergency_stop("test")
        assert engine.poll_once() == []
        assert probes == []

    def test_persistent_device_watch_requires_full_access(self):
        from core.intelligence.watch_engine import WatchEngine, WatchError
        import pytest

        desktop_access.grant_scopes(desktop_access.scopes_for_mode("autonomous"))
        authorization.set_mode("autonomous")
        engine = WatchEngine(
            Path(self.temp.name) / "watches.json", autostart=False
        )
        with pytest.raises(WatchError, match="permission scopes"):
            engine.add(
                source="home_assistant_health", target="ecosystem",
                condition="has_issues",
            )
        desktop_access.grant()
        watch = engine.add(
            source="home_assistant_health", target="ecosystem",
            condition="has_issues",
        )
        assert watch["source"] == "home_assistant_health"

    def test_mission_start_is_refused_when_scope_expires(self):
        desktop_access.grant_scopes(desktop_access.scopes_for_mode("autonomous"))
        authorization.set_mode("autonomous")
        expiry = desktop_access.status()["expires_at"]
        with patch("core.desktop_access.time.time", return_value=expiry + 1):
            allowed, reason = desktop_control.mode_allows_action(
                "jarvis_intelligence", {"action": "mission_start"}, "reversible_change"
            )
        assert not allowed
        assert "MISSION_AUTONOMY_PERMISSION_REQUIRED" in reason
    def test_computer_control_observation_actions_are_read_only(self):
        assert authorization.classify_action(
            "computer_control", {"action": "screenshot"}
        ) == "read_only"
        assert authorization.classify_action(
            "computer_control", {"action": "screenshot", "path": "C:/Users/Test/Desktop/cap.png"}
        ) == "reversible_change"
        assert desktop_access.required_scopes(
            "computer_control", {"action": "screenshot", "path": "C:/Users/Test/Desktop/cap.png"}
        ) == ("screen_observation", "filesystem_workspace")
        assert authorization.classify_action(
            "computer_control", {"action": "screen_find"}
        ) == "read_only"
        assert authorization.classify_action(
            "computer_control", {"action": "click"}
        ) == "reversible_change"
        assert authorization.classify_action(
            "computer_control", {"action": "hotkey", "keys": "shift+delete"}
        ) == "destructive_change"
        assert authorization.classify_action(
            "screen_perception", {"action": "press", "key": "delete"}
        ) == "destructive_change"
