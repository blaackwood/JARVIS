from __future__ import annotations

from core import authorization, desktop_access, desktop_control
from core.action_loader import ActionRecord, ActionRegistry


def test_desktop_action_emits_hud_indicator_and_tracks_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(authorization, "_POLICY_PATH", tmp_path / "policy.json")
    monkeypatch.setattr(authorization, "_AUDIT_PATH", tmp_path / "audit.jsonl")
    monkeypatch.setattr(desktop_access, "_POLICY_PATH", tmp_path / "desktop-access.json")
    monkeypatch.setattr(desktop_control, "_STOP_PATH", tmp_path / "desktop-control.json")
    desktop_control.clear_emergency_stop("test_setup")

    desktop_access.grant_scopes(desktop_access.scopes_for_mode("assisted"))
    authorization.set_mode("assisted")

    observed_active_state = []
    logs = []

    def handler(parameters):
        observed_active_state.append(desktop_control.has_active_operation())
        return "native action completed"

    record = ActionRecord(
        name="computer_control",
        valid=True,
        handler=handler,
    )
    registry = ActionRegistry({"computer_control": record}, logger=logs.append)

    result = registry.run(
        "computer_control",
        {"action": "click", "description": "the test button"},
    )

    assert result == "native action completed"
    assert observed_active_state == [True]
    assert desktop_control.has_active_operation() is False
    assert any(
        "JARVIS computer control active" in line
        and "Acompanhando a ação na tela" in line
        for line in logs
    )
    assert any("computer control action finished" in line for line in logs)
