from __future__ import annotations

from core.action_loader import ActionRecord, ActionRegistry
from core.intelligence.mission_tools import MISSION_ACTIONS, WORKER_ACTIONS, MissionTools


def _registry():
    records = {
        name: ActionRecord(
            name=name,
            description=f"{name} test action",
            parameters={"type": "OBJECT", "properties": {}},
            handler=lambda parameters: "ok",
            valid=True,
        )
        for name in ("browser_control", "computer_control")
    }
    return ActionRegistry(records, logger=lambda *_: None)


def test_live_mission_gets_browser_and_computer_control_tools(tmp_path):
    registry = _registry()
    mission = MissionTools(
        tmp_path / "live", ["browser_control", "computer_control"],
        registry=registry,
    )

    assert {"browser_control", "computer_control"} <= MISSION_ACTIONS
    assert mission.action_names == {"browser_control", "computer_control"}
    declared = {item["name"] for item in mission.declarations()}
    assert {"browser_control", "computer_control"} <= declared


def test_hibernated_worker_never_gets_interactive_control_tools(tmp_path):
    mission = MissionTools(
        tmp_path / "worker", ["browser_control", "computer_control"],
        registry=_registry(), worker_mode=True,
    )

    assert "browser_control" not in WORKER_ACTIONS
    assert "computer_control" not in WORKER_ACTIONS
    assert mission.action_names == set()
    declared = {item["name"] for item in mission.declarations()}
    assert "browser_control" not in declared
    assert "computer_control" not in declared
