from __future__ import annotations

from importlib import import_module

from core.action_loader import ActionRecord, ActionRegistry
from core.authorization import DEFAULT_POLICY, classify_action


def test_send_message_is_classified_as_an_external_commitment():
    assert classify_action("send_message", {}) == "external_commitment"
    assert DEFAULT_POLICY["classes"]["external_commitment"] == "confirm"


def test_mission_forces_hud_confirmation_even_when_policy_allows_send(monkeypatch):
    authorization = import_module("core.authorization")
    confirm = import_module("core.confirm")
    decisions = []
    pending = {}
    executed = {}

    monkeypatch.setattr(
        authorization, "authorize",
        lambda *_args, **_kwargs: ("reversible_change", "allow"),
    )
    monkeypatch.setattr(
        authorization, "record",
        lambda *args, **kwargs: decisions.append((args, kwargs)),
    )
    monkeypatch.setattr(confirm, "pending_title", lambda: "")
    monkeypatch.setattr(
        confirm, "request",
        lambda **kwargs: pending.update(kwargs) or "CONFIRMATION_PENDING",
    )

    def handler(parameters):
        executed.update(parameters)
        return "status=done action=send_message verified=true"

    record = ActionRecord(
        name="send_message",
        description="Send a message",
        parameters={"type": "OBJECT", "properties": {}},
        handler=handler,
        valid=True,
    )
    registry = ActionRegistry({"send_message": record}, logger=lambda *_: None)
    parameters = {
        "receiver": "Ana",
        "platform": "WhatsApp",
        "message_text": "Oi, chego em 10 minutos.",
        "_jarvis_mission_force_confirmation": True,
        "_jarvis_mission_wait_for_result": True,
    }

    result = registry.run("send_message", parameters, {})

    assert result == "CONFIRMATION_PENDING"
    assert pending["wait_for_result"] is True
    assert "Ana" in pending["detail"]
    assert "WhatsApp" in pending["detail"]
    assert "Oi, chego em 10 minutos." in pending["detail"]
    assert executed == {}
    assert any(args[:3] == ("mission_confirmation_required", "external_commitment", "confirm")
               for args, _kwargs in decisions)

    # This is the callback the confirmation HUD runs after the human approves.
    final = pending["run"]()
    assert final == "status=done action=send_message verified=true"
    assert executed["receiver"] == "Ana"
    assert executed["message_text"] == "Oi, chego em 10 minutos."
    assert any(args[:3] == ("action_confirmed", "external_commitment", "allow_once")
               for args, _kwargs in decisions)


def test_mission_send_message_handler_waits_for_final_driver_result(monkeypatch):
    send_module = import_module("actions.send_message")
    calls = []

    monkeypatch.setattr(send_module, "_PYAUTOGUI", True)
    monkeypatch.setattr(
        send_module, "_resolve_platform",
        lambda platform: lambda receiver, message: (
            calls.append((platform, receiver, message))
            or "status=done action=send_message verified=true"
        ),
    )

    def unexpected_thread(*_args, **_kwargs):
        raise AssertionError("Mission message sending must wait synchronously for the driver result")

    monkeypatch.setattr(send_module.threading, "Thread", unexpected_thread)
    result = send_module.send_message(parameters={
        "receiver": "Ana",
        "platform": "WhatsApp",
        "message_text": "Oi!",
        "_jarvis_mission_wait_for_result": True,
    })

    assert result == "status=done action=send_message verified=true"
    assert calls == [("WhatsApp", "Ana", "Oi!")]
