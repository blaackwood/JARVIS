from __future__ import annotations

import json

import pytest

from core.authorization import DEFAULT_POLICY, classify_action
from core.intelligence.home_assistant import (
    HomeAssistantClient,
    HomeAssistantError,
    _normalise_url,
    _validate_service,
)
from core.intelligence.mission_tools import MissionTools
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
    tools.execute("mission_plan", {
        "action": "update", "step_id": "s01", "status": "done",
        "result": "Project files and tests located.",
    })
    updated = tools.execute("mission_plan", {"action": "read"})
    plan = json.loads((tmp_path / "mission.json").read_text(encoding="utf-8"))
    assert plan["steps"][0]["status"] == "done"
    assert "Inspect project" in updated


def test_mission_commander_is_available_without_external_profile_file(tmp_path):
    profiles = agents.load([tmp_path])
    assert "mission_commander" in profiles
    profile = profiles["mission_commander"]
    assert profile.minutes == 30
    assert "computer_settings" not in profile.tools
    assert "desktop_control" not in profile.tools
    assert "dev_agent" not in profile.tools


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
