from __future__ import annotations

from core import desktop_access


def test_live_observe_declares_process_scope_for_startup_inventory():
    assert desktop_access.required_scopes(
        "jarvis_intelligence", {"action": "observe", "include_startup": True}
    ) == ("processes",)


def test_live_observe_combines_startup_and_screen_scopes():
    required = desktop_access.required_scopes(
        "jarvis_intelligence", {
            "action": "observe",
            "include_startup": True,
            "include_screen": True,
            "include_devices": True,
        },
    )
    assert required == ("screen_observation", "processes", "devices")


def test_hibernated_mission_observe_startup_still_uses_same_central_scope_map():
    # The worker calls the same collector, whose scope check must agree with
    # the action registry's required-scope declaration.
    assert "processes" in desktop_access.required_scopes(
        "jarvis_intelligence", {"action": "observe", "include_startup": True}
    )
