from __future__ import annotations

import json

import pytest

from core.intelligence.mission_tools import MissionTools
from core.tasks.engine import TaskEngine


@pytest.fixture(autouse=True)
def _autonomy_test_grant(tmp_path, monkeypatch):
    from core import authorization, desktop_access, desktop_control
    monkeypatch.setattr(authorization, "_POLICY_PATH", tmp_path / "authorization.json")
    monkeypatch.setattr(authorization, "_AUDIT_PATH", tmp_path / "authorization-audit.jsonl")
    monkeypatch.setattr(desktop_access, "_POLICY_PATH", tmp_path / "desktop-access.json")
    monkeypatch.setattr(desktop_control, "_STOP_PATH", tmp_path / "desktop-control.json")
    desktop_control.clear_emergency_stop("test_setup")
    desktop_access.grant()
    yield
    desktop_control.clear_emergency_stop("test_teardown")

class LiveRegistry:
    def __init__(self):
        self.calls = []

    def has(self, name):
        return name == "open_app"

    def get_tool_declarations(self):
        return [{
            "name": "open_app",
            "description": "Open an installed application.",
            "parameters": {
                "type": "OBJECT",
                "properties": {"app_name": {"type": "STRING"}},
                "required": ["app_name"],
            },
        }]

    def run(self, name, args, context):
        self.calls.append((name, dict(args)))
        return "status=done action=open_app verified=true"


def _call(name, args, index):
    return {
        "text": "",
        "calls": [{"id": f"call-{index}", "name": name, "args": args}],
    }


def test_hibernated_mission_yields_and_resumes_live_without_repeating_actions(tmp_path):
    registry = LiveRegistry()
    mode = {"worker": True}
    declarations_seen = []
    responses = [
        _call("mission_plan", {
            "action": "set",
            "title": "Open Notepad",
            "summary": "Open the requested application and verify it.",
            "steps": ["Open Notepad"],
        }, 1),
        _call("mission_plan", {
            "action": "update", "step_id": "s01", "status": "in_progress",
        }, 2),
        _call("mission_request_foreground", {
            "step_id": "s01",
            "reason": "Opening Notepad requires the live desktop.",
        }, 3),
        _call("open_app", {"app_name": "Notepad"}, 4),
        _call("mission_verify", {
            "action": "tool_result", "step_id": "s01", "tool_name": "open_app",
        }, 5),
        _call("mission_plan", {
            "action": "update", "step_id": "s01", "status": "done",
            "result": "Notepad opened and a verified tool receipt was recorded.",
        }, 6),
        {"text": "Notepad was opened and the verified result was saved.", "calls": []},
    ]

    def ask(_system, _turns, declarations):
        declarations_seen.append({item["name"] for item in (declarations or [])})
        assert responses, "unexpected model round"
        return responses.pop(0)

    def tools_factory(task, profile):
        return MissionTools(
            tmp_path / "tasks" / task["id"],
            profile.tools,
            registry=registry,
            task_id=task["id"],
            worker_mode=mode["worker"],
            log=lambda *_: None,
        )

    engine = TaskEngine(
        tmp_path / "tasks",
        tmp_path / "reports",
        [tmp_path / "agents"],
        tools_factory=tools_factory,
        ask_fn=ask,
        autostart=False,
        log=lambda *_: None,
    )
    task = engine.start(
        "Open Notepad and confirm it opened.",
        agent="mission_commander",
        minutes=30,
        rounds=100,
        deliver="silent",
    )
    tid = task["id"]

    engine._flags[tid] = {
        "cancel": False, "finish": False, "halt": False, "pause": False,
    }
    engine._run(tid)

    parked = engine.get(tid)
    assert parked["status"] == "paused"
    assert parked["resume_on_foreground"] is True
    assert parked["pause_reason"] == "foreground_required"
    assert parked["foreground_request"]["step_id"] == "s01"
    assert registry.calls == []

    turns = engine.store.load_turns(tid)
    assert any(
        result.get("result", "").startswith("status=foreground_required")
        for turn in turns if turn.get("role") == "tool"
        for result in turn.get("results", [])
    )
    assert "mission_request_foreground" in declarations_seen[0] or any(
        "mission_request_foreground" in names for names in declarations_seen
    )
    worker_names = next(names for names in declarations_seen if "mission_request_foreground" in names)
    assert "mission_delegate" in worker_names
    assert "open_app" not in worker_names

    # The live desktop supplies its ActionRegistry before this automatic resume.
    mode["worker"] = False
    assert engine.resume_foreground_waiters() == [tid]
    resumed = engine.get(tid)
    assert resumed["status"] == "queued"
    assert resumed["resume_on_foreground"] is False
    assert resumed["pause_reason"] == ""

    engine._flags[tid] = {
        "cancel": False, "finish": False, "halt": False, "pause": False,
    }
    engine._run(tid)

    finished = engine.get(tid)
    assert finished["status"] == "done"
    assert registry.calls == [("open_app", {"app_name": "Notepad"})]
    assert not responses
    active_names = declarations_seen[-1]
    assert "open_app" in active_names
    assert "mission_request_foreground" not in active_names
    plan = json.loads((tmp_path / "tasks" / tid / "mission.json").read_text(encoding="utf-8"))
    assert plan["status"] == "done"
    assert plan["steps"][0]["verification"]["status"] == "passed"
    assert "AUTOMATED MISSION STATUS" not in finished["result"]


def test_only_live_desktop_attachment_resumes_foreground_waiters(monkeypatch):
    from core.tasks import desktop

    class EngineStub:
        def __init__(self):
            self.called = 0

        def resume_foreground_waiters(self):
            self.called += 1
            return ["mission-foreground-1"]

    engine = EngineStub()
    monkeypatch.setattr(desktop, "_engine", engine)
    monkeypatch.setattr(desktop, "_action_registry", None)
    monkeypatch.setattr(desktop, "_player", None)

    assert desktop.ensure(player=object(), action_registry=object()) is engine
    assert engine.called == 1

    # A worker/no-UI attachment must not resume foreground-only work.
    monkeypatch.setattr(desktop, "_action_registry", None)
    assert desktop.ensure(player=object()) is engine
    assert engine.called == 1


def test_foreground_resume_does_not_unpause_user_paused_missions(tmp_path):
    engine = TaskEngine(
        tmp_path / "tasks", tmp_path / "reports", [tmp_path / "agents"],
        autostart=False, log=lambda *_: None,
    )
    engine.store.create({
        "id": "mission-live-waiter", "status": "paused",
        "resume_on_foreground": True, "events": [], "created": 1.0,
        "title": "Waiting for live interface",
    })
    engine.store.create({
        "id": "user-paused-task", "status": "paused",
        "resume_on_foreground": False, "events": [], "created": 2.0,
        "title": "Paused by user",
    })

    resumed = engine.resume_foreground_waiters()

    assert resumed == ["mission-live-waiter"]
    assert engine.get("mission-live-waiter")["status"] == "queued"
    assert engine.get("mission-live-waiter")["foreground_request"] is None
    assert engine.get("user-paused-task")["status"] == "paused"
    assert engine.get("user-paused-task")["resume_on_foreground"] is False


def test_foreground_request_requires_an_in_progress_step(tmp_path):
    tools = MissionTools(tmp_path, [], worker_mode=True, task_id="mission-test")
    names = {item["name"] for item in tools.declarations()}
    assert "mission_request_foreground" in names
    assert "mission_delegate" in names
    assert "open_app" not in names

    tools.execute("mission_plan", {
        "action": "set", "title": "Test", "steps": ["Open app"],
    })
    rejected = tools.execute("mission_request_foreground", {
        "step_id": "s01", "reason": "Need the live desktop.",
    })
    assert rejected.startswith("status=failed ")

    tools.execute("mission_plan", {
        "action": "update", "step_id": "s01", "status": "in_progress",
    })
    accepted = tools.execute("mission_request_foreground", {
        "step_id": "s01", "reason": "Need the live desktop.",
    })
    assert accepted.startswith("status=foreground_required ")
    assert tools.foreground_request["step_id"] == "s01"

    live_tools = MissionTools(tmp_path / "live", [], worker_mode=False)
    assert "mission_request_foreground" not in {
        item["name"] for item in live_tools.declarations()
    }
    assert live_tools.execute("mission_request_foreground", {
        "step_id": "s01", "reason": "Not available here.",
    }).startswith("status=failed ")
