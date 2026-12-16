from __future__ import annotations

import json

import pytest

from core import outcome
from core.authorization import DEFAULT_POLICY, classify_action
from core.intelligence.home_assistant import (
    HomeAssistantClient,
    HomeAssistantError,
    _normalise_url,
    _validate_service,
)
from core.intelligence.mission_tools import MissionTools
from core.intelligence.mission_verification import MissionVerificationError, MissionVerifier
from core.intelligence.watch_engine import WatchEngine, WatchError
from core.tasks import agents


class FakeRegistry:
    def __init__(self):
        self.calls = []

    def has(self, name):
        return name in {"open_app", "home_assistant", "send_message"}

    def get_tool_declarations(self):
        return [
            {"name": "open_app", "description": "Open an installed app.",
             "parameters": {"type": "OBJECT", "properties": {}}},
            {"name": "home_assistant", "description": "Read or control approved home devices.",
             "parameters": {"type": "OBJECT", "properties": {}}},
            {"name": "send_message", "description": "Send a message.",
             "parameters": {"type": "OBJECT", "properties": {}}},
        ]

    def run(self, name, args, context):
        self.calls.append((name, dict(args), context))
        return f"tool result for {name}"


class FakeRegistryWithScreen(FakeRegistry):
    def has(self, name):
        return name == "screen_perception"

    def get_tool_declarations(self):
        return [{
            "name": "screen_perception",
            "description": "Inspect and interact with the foreground screen.",
            "parameters": {"type": "OBJECT", "properties": {}},
        }]


def test_home_assistant_requires_local_http_or_https():
    assert _normalise_url("http://homeassistant.local:8123") == "http://homeassistant.local:8123"
    assert _normalise_url("https://ha.example.com") == "https://ha.example.com"
    with pytest.raises(HomeAssistantError):
        _normalise_url("http://ha.example.com")
    with pytest.raises(HomeAssistantError):
        _normalise_url("https://user:secret@ha.example.com")


def test_home_assistant_service_allowlist_and_bounds():
    payload = _validate_service(
        "light", "turn_on", "light.office", {"brightness_pct": 55}
    )
    assert payload == {"entity_id": "light.office", "brightness_pct": 55.0}
    with pytest.raises(HomeAssistantError):
        _validate_service("lock", "unlock", "lock.front_door")
    with pytest.raises(HomeAssistantError):
        _validate_service("light", "turn_on", "switch.office")
    with pytest.raises(HomeAssistantError):
        _validate_service("light", "turn_on", "light.office", {"brightness_pct": 140})
    with pytest.raises(HomeAssistantError):
        _validate_service("climate", "set_temperature", "climate.office", {})


def test_home_assistant_status_does_not_expose_or_require_a_token():
    status = HomeAssistantClient(base_url="", token="").status()
    assert status["configured"] is False
    assert "JARVIS_HOME_ASSISTANT_TOKEN" in status["message"]


def test_watch_engine_persists_events_and_respects_cooldown(tmp_path):
    now = [1_000.0]
    values = {"cpu": 92.0}
    notified = []
    started = []
    engine = WatchEngine(
        tmp_path / "watches.json",
        notify=notified.append,
        mission_start=lambda task, event: started.append((task, event)),
        probe=lambda watch: values[watch["target"]],
        clock=lambda: now[0],
        autostart=False,
    )
    watch = engine.add(
        source="system", target="cpu", condition="above", value=85,
        name="CPU crítico", interval_seconds=10, cooldown_seconds=60,
        mission="Investigue o processo que está consumindo CPU.",
    )

    first = engine.poll_once()
    assert len(first) == 1
    assert first[0]["watch_id"] == watch["id"]
    assert len(notified) == 1
    assert len(started) == 1

    now[0] += 20
    assert engine.poll_once() == []

    values["cpu"] = 22
    now[0] += 20
    assert engine.poll_once() == []

    values["cpu"] = 91
    now[0] += 20
    assert len(engine.poll_once()) == 1

    saved = json.loads((tmp_path / "watches.json").read_text(encoding="utf-8"))
    events = json.loads((tmp_path / "events.json").read_text(encoding="utf-8"))
    assert saved[0]["id"] == watch["id"]
    assert len(events) == 2
    engine.shutdown()


def test_watch_engine_validates_sources_and_thresholds(tmp_path):
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    with pytest.raises(WatchError):
        engine.add("camera", "front_door", "equals", "person")
    with pytest.raises(WatchError):
        engine.add("system", "cpu", "above", 101)
    with pytest.raises(WatchError):
        engine.add("process", "app.exe", "above", 10)
    engine.shutdown()


def test_mission_tools_only_expose_allowlisted_actions(tmp_path):
    registry = FakeRegistry()
    tools = MissionTools(
        tmp_path, ["search_web", "fetch_page", "notes", "write_file",
                   "open_app", "home_assistant", "send_message", "desktop_control",
                   "computer_settings", "dev_agent"],
        registry=registry, task_id="mission-123",
    )
    names = [decl["name"] for decl in tools.declarations()]
    assert len(names) == len(set(names))
    assert names.count("open_app") == 1
    assert names.count("home_assistant") == 1
    assert "send_message" not in names
    assert "desktop_control" not in names
    assert "computer_settings" not in names
    assert "dev_agent" not in names
    result = tools.execute("open_app", {"app_name": "Notepad"})
    assert "UNTRUSTED" in result
    assert registry.calls[0][0] == "open_app"
    rejected = tools.execute("send_message", {"to": "someone", "text": "hi"})
    assert rejected.startswith("status=failed ")
    assert len(registry.calls) == 1


def test_mission_plan_is_checkpointed_and_updates_steps(tmp_path):
    tools = MissionTools(tmp_path, [], task_id="mission-abc")
    result = tools.execute("mission_plan", {
        "action": "set", "title": "Prepare workspace",
        "summary": "Open the project and verify its tests.",
        "steps": ["Inspect project", "Run tests", "Summarize result"],
    })
    assert result.startswith("status=done ")
    saved = json.loads((tmp_path / "mission.json").read_text(encoding="utf-8"))
    assert saved["task_id"] == "mission-abc"
    assert len(saved["steps"]) == 3
    rejected = tools.execute("mission_plan", {
        "action": "update", "step_id": "s01", "status": "done",
        "result": "Project files and tests located.",
    })
    assert rejected.startswith("status=failed ")
    (tmp_path / "evidence.txt").write_text("Project files and tests located.", encoding="utf-8")
    verified = tools.execute("mission_verify", {
        "action": "file_contains", "step_id": "s01",
        "path": "evidence.txt", "text": "tests located",
    })
    assert verified.startswith("status=done ")
    tools.execute("mission_plan", {
        "action": "update", "step_id": "s01", "status": "done",
        "result": "Project files and tests located.",
    })
    updated = tools.execute("mission_plan", {"action": "read"})
    plan = json.loads((tmp_path / "mission.json").read_text(encoding="utf-8"))
    assert plan["steps"][0]["status"] == "done"
    assert plan["steps"][0]["verification"]["status"] == "passed"
    assert tools.completion_check()["ready"] is False
    assert "Inspect project" in updated


def test_mission_verifier_checks_files_without_exposing_contents(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    secret_text = "PRIVATE_TEST_SENTINEL_93a7"
    (workspace / "report.txt").write_text(f"Result: {secret_text}", encoding="utf-8")
    verifier = MissionVerifier(
        workspace, home=tmp_path / "home",
        process_probe=lambda: ["notepad.exe", "python.exe"],
    )

    exists = verifier.verify("file_exists", path="report.txt", kind="file")
    assert exists["passed"] is True
    contains = verifier.verify("file_contains", path="report.txt", text=secret_text)
    assert contains["passed"] is True
    assert secret_text not in json.dumps(contains)
    process = verifier.verify("process_running", process_name="NOTEPAD.EXE")
    assert process["passed"] is True
    with pytest.raises(MissionVerificationError):
        verifier.verify("file_exists", path=str(tmp_path / "outside.txt"))

    with pytest.raises(MissionVerificationError):
        verifier.verify("directory_contains", path=".", name="../secret")


def test_mission_recovery_persists_failures_and_caps_identical_retries(tmp_path):
    class FailingRegistry(FakeRegistry):
        def run(self, name, args, context):
            self.calls.append((name, dict(args), context))
            return "status=failed action=open_app reason=application_not_found"

    registry = FailingRegistry()
    tools = MissionTools(tmp_path, ["open_app"], registry=registry)
    args = {"app_name": "Missing Application"}
    first = tools.execute("open_app", args)
    second = tools.execute("open_app", args)
    third = tools.execute("open_app", args)

    assert first.startswith("status=failed ")
    assert second.startswith("status=failed ")
    assert third.startswith("status=failed ")
    assert len(registry.calls) == 2

    restored = MissionTools(tmp_path, ["open_app"], registry=registry)
    recovery_text = restored.execute("mission_recovery", {"action": "read"})
    recovery = json.loads(outcome.unwrap(recovery_text))
    unresolved = recovery["unresolved"]
    assert len(unresolved) == 2
    assert [item["attempt"] for item in unresolved] == [1, 2]

    resolved = restored.execute("mission_recovery", {
        "action": "resolve", "failure_id": unresolved[-1]["id"],
        "note": "Confirmed the app is not installed; switching to a browser-based alternative.",
    })
    assert resolved.startswith("status=done ")


def test_mission_cannot_finish_with_unresolved_failures_or_empty_block_reason(tmp_path):
    class FailingRegistry(FakeRegistry):
        def run(self, name, args, context):
            self.calls.append((name, dict(args), context))
            return "status=failed action=open_app reason=application_not_found"

    tools = MissionTools(tmp_path, ["open_app"], registry=FailingRegistry())
    tools.execute("mission_plan", {
        "action": "set", "title": "Open optional application",
        "summary": "Try to open the app and report if unavailable.",
        "steps": ["Open the application or report why it is blocked"],
    })
    empty_block = tools.execute("mission_plan", {
        "action": "update", "step_id": "s01", "status": "blocked",
    })
    assert empty_block.startswith("status=failed ")

    blocked = tools.execute("mission_plan", {
        "action": "update", "step_id": "s01", "status": "blocked",
        "note": "The application is not installed on this computer.",
    })
    assert blocked.startswith("status=done ")

    tools.execute("mission_plan", {
        "action": "update", "step_id": "s01", "status": "in_progress",
    })
    tools.execute("open_app", {"app_name": "Missing Application"})
    check = tools.completion_check()
    assert check["ready"] is False
    assert len(check["unresolved_failures"]) == 1

    failure_id = check["unresolved_failures"][0]["id"]
    tools.execute("mission_recovery", {
        "action": "resolve", "failure_id": failure_id,
        "note": "Confirmed the app is not installed; the step remains blocked.",
    })
    assert tools.completion_check()["ready"] is False


def test_mission_tool_result_receipt_can_verify_a_completed_step(tmp_path):
    class SuccessfulRegistry(FakeRegistry):
        def run(self, name, args, context):
            self.calls.append((name, dict(args), context))
            return "status=done action=opened verified=true"

    registry = SuccessfulRegistry()
    tools = MissionTools(tmp_path, ["open_app"], registry=registry)
    tools.execute("mission_plan", {
        "action": "set", "title": "Open the target app",
        "summary": "Open the selected application and confirm JARVIS observed success.",
        "steps": ["Open and verify the application"],
    })
    tools.execute("mission_plan", {
        "action": "update", "step_id": "s01", "status": "in_progress",
    })
    opened = tools.execute("open_app", {"app_name": "Notepad"})
    assert opened.startswith("status=done ")
    verified = tools.execute("mission_verify", {
        "action": "tool_result", "step_id": "s01", "tool_name": "open_app",
    })
    assert verified.startswith("status=done ")
    completed = tools.execute("mission_plan", {
        "action": "update", "step_id": "s01", "status": "done",
        "result": "The app was opened and the tool returned a verified success receipt.",
    })
    assert completed.startswith("status=done ")
    assert tools.completion_check()["ready"] is True


def test_mission_commander_is_available_without_external_profile_file(tmp_path):
    profiles = agents.load([tmp_path])
    assert "mission_commander" in profiles
    profile = profiles["mission_commander"]
    assert profile.minutes == 30
    assert "computer_settings" not in profile.tools
    assert "desktop_control" not in profile.tools
    assert "dev_agent" not in profile.tools
    assert "mission_verify" in profile.instructions
    assert "mission_recovery" in profile.instructions


def test_mission_screen_interactions_block_external_commitment_buttons(tmp_path):
    registry = FakeRegistryWithScreen()
    tools = MissionTools(tmp_path, ["screen_perception"], registry=registry)

    for label in ("Send", "Publish", "Enviar", "Publicar"):
        result = tools.execute("screen_perception", {
            "action": "click", "target": label,
        })
        assert result.startswith("status=failed ")
    assert registry.calls == []

    for shortcut in ("enter", "return", "ctrl+enter", "cmd+enter", "alt+s"):
        result = tools.execute("screen_perception", {
            "action": "press", "key": shortcut,
        })
        assert result.startswith("status=failed ")
    assert registry.calls == []


def test_code_execution_requires_hud_confirmation():
    assert DEFAULT_POLICY["classes"]["code_execution"] == "confirm"
    assert classify_action("code_helper", {"action": "run"}) == "code_execution"
    assert classify_action("code_helper", {"action": "build"}) == "code_execution"
    assert classify_action("code_helper", {"action": "auto"}) == "code_execution"
    assert classify_action("code_helper", {"action": "explain"}) == "read_only"


def test_physical_home_controls_require_hud_confirmation():
    assert DEFAULT_POLICY["classes"]["physical_device_control"] == "confirm"
    for domain, service in (
        ("switch", "turn_on"),
        ("climate", "set_temperature"),
        ("fan", "turn_on"),
    ):
        assert classify_action("home_assistant", {
            "action": "call", "domain": domain, "service": service,
        }) == "physical_device_control"
    assert classify_action("home_assistant", {
        "action": "call", "domain": "light", "service": "turn_on",
    }) == "reversible_change"



class FakeWorkerRegistry(FakeRegistry):
    def has(self, name):
        return name in {"screen_perception", "file_controller", "home_assistant", "open_app"}

    def get_tool_declarations(self):
        return [
            {"name": "screen_perception", "description": "Inspect or interact with the screen.",
             "parameters": {"type": "OBJECT", "properties": {"action": {"type": "STRING"}}}},
            {"name": "file_controller", "description": "Manage files.",
             "parameters": {"type": "OBJECT", "properties": {"action": {"type": "STRING"}}}},
            {"name": "home_assistant", "description": "Read or control home devices.",
             "parameters": {"type": "OBJECT", "properties": {"action": {"type": "STRING"}}}},
            {"name": "open_app", "description": "Open an application.",
             "parameters": {"type": "OBJECT", "properties": {}}},
        ]


def test_hibernated_mission_worker_is_strictly_read_only(tmp_path):
    registry = FakeWorkerRegistry()
    tools = MissionTools(
        tmp_path,
        ["screen_perception", "file_controller", "home_assistant", "open_app"],
        registry=registry, worker_mode=True,
    )
    declarations = {d["name"]: d for d in tools.declarations()}
    assert "open_app" not in declarations
    assert declarations["screen_perception"]["parameters"]["properties"]["action"]["enum"] == ["inspect"]
    assert declarations["file_controller"]["parameters"]["properties"]["action"]["enum"] == [
        "disk_usage", "find", "info", "largest", "list", "read"
    ]
    assert declarations["home_assistant"]["parameters"]["properties"]["action"]["enum"] == [
        "get", "list", "status"
    ]

    assert tools.execute("screen_perception", {"action": "inspect"}).startswith("<<<UNTRUSTED")
    assert tools.execute("file_controller", {"action": "list"}).startswith("<<<UNTRUSTED")
    assert tools.execute("home_assistant", {"action": "status"}).startswith("<<<UNTRUSTED")

    assert tools.execute("screen_perception", {"action": "click", "target": "Send"}).startswith("status=failed ")
    assert tools.execute("file_controller", {"action": "delete", "name": "important.txt"}).startswith("status=failed ")
    assert tools.execute("home_assistant", {"action": "call", "domain": "light",
                                            "service": "turn_off", "entity_id": "light.office"}).startswith("status=failed ")
    assert tools.execute("open_app", {"app_name": "Browser"}).startswith("status=failed ")
    assert [name for name, _, _ in registry.calls] == [
        "screen_perception", "file_controller", "home_assistant"
    ]

def test_authorization_classifies_missions_conservatively():
    assert classify_action("jarvis_intelligence", {"action": "watch_add"}) == "persistent_automation"
    assert classify_action("jarvis_intelligence", {"action": "observe"}) == "read_only"
    assert classify_action("home_assistant", {
        "action": "call", "domain": "lock", "service": "unlock"
    }) == "unknown_high_impact"
