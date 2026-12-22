from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.intelligence import watch_engine
from core.intelligence.watch_engine import (
    WatchEngine,
    WatchError,
    _has_unresponsive_window,
    _next_calendar_event,
)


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

def test_calendar_watch_triggers_with_event_details_and_persists(tmp_path):
    now = 10_000.0
    notifications = []
    event = {
        "minutes_until": 25.5,
        "summary": "Project review",
        "start": "2026-12-17T09:00:00-05:00",
    }
    engine = WatchEngine(
        tmp_path / "watches.json",
        notify=lambda row: notifications.append(row) or True,
        probe=lambda _watch: event,
        clock=lambda: now,
        autostart=False,
    )
    watch = engine.add(
        source="calendar", target="next_event", condition="within_minutes",
        value=30, interval_seconds=10, cooldown_seconds=300,
        name="Upcoming calendar event",
    )

    fired = engine.poll_once()

    assert len(fired) == 1
    assert fired[0]["watch_id"] == watch["id"]
    assert fired[0]["value"] == event
    assert "Project review" in fired[0]["message"]
    assert "25 minutes" in fired[0]["message"]
    assert len(notifications) == 1
    assert notifications[0]["notification_status"] == "sending"
    assert engine.recent_events()[0]["notification_status"] == "sent"
    assert WatchEngine(tmp_path / "watches.json", autostart=False).list_watches()[0]["source"] == "calendar"


def test_calendar_watch_does_not_fire_when_no_event_is_upcoming(tmp_path):
    engine = WatchEngine(
        tmp_path / "watches.json",
        probe=lambda _watch: None,
        clock=lambda: 10_000.0,
        autostart=False,
    )
    engine.add(
        source="calendar", target="next_event", condition="within_minutes",
        value=60,
    )
    assert engine.poll_once() == []


@pytest.mark.parametrize("target,condition,value", [
    ("today", "within_minutes", 30),
    ("next_event", "above", 30),
    ("next_event", "within_minutes", 0),
    ("next_event", "within_minutes", 10081),
    ("next_event", "within_minutes", "soon"),
])
def test_calendar_watch_rejects_invalid_targets_conditions_and_thresholds(
    tmp_path, target, condition, value
):
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    with pytest.raises(WatchError):
        engine.add(
            source="calendar", target=target, condition=condition, value=value,
        )


def test_next_calendar_event_selects_nearest_non_past_item_and_skips_bad_rows():
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    rows = [
        {"start": "not-a-date", "summary": "Invalid"},
        {"start": "2026-12-17T11:00:00+00:00", "summary": "Past"},
        {"start": "2026-12-17T13:30:00+00:00", "summary": "Later"},
        {"start": "2026-12-17T12:20:00+00:00", "summary": "Soonest"},
    ]
    result = _next_calendar_event(rows, now)
    assert result["summary"] == "Soonest"
    assert result["minutes_until"] == 20
    assert _next_calendar_event(rows[:2], now) is None


def test_process_unresponsive_watch_is_windows_only(tmp_path, monkeypatch):
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    monkeypatch.setattr(watch_engine.platform, "system", lambda: "Linux")
    with pytest.raises(WatchError, match="Windows only"):
        engine.add(source="process", target="notepad.exe", condition="unresponsive")

    monkeypatch.setattr(watch_engine.platform, "system", lambda: "Windows")
    watch = engine.add(source="process", target="notepad.exe", condition="unresponsive")
    assert watch["condition"] == "unresponsive"


def test_unresponsive_window_match_requires_visible_hung_window_for_target_pid():
    rows = [
        {"pid": 10, "visible": True, "hung": False},
        {"pid": 11, "visible": False, "hung": True},
        {"pid": 12, "visible": True, "hung": True},
    ]
    assert _has_unresponsive_window(12, rows)
    assert not _has_unresponsive_window(11, rows)
    assert not _has_unresponsive_window(10, rows)
    assert not _has_unresponsive_window("bad-pid", rows)


def test_process_unresponsive_watch_emits_one_proactive_alert(tmp_path, monkeypatch):
    monkeypatch.setattr(watch_engine.platform, "system", lambda: "Windows")
    notifications = []
    engine = WatchEngine(
        tmp_path / "watches.json",
        notify=lambda row: notifications.append(row) or True,
        probe=lambda _watch: True,
        clock=lambda: 5000,
        autostart=False,
    )
    engine.add(
        source="process", target="notepad.exe", condition="unresponsive",
        interval_seconds=10, cooldown_seconds=60,
    )
    fired = engine.poll_once()
    assert len(fired) == 1
    assert "unresponsive" in fired[0]["message"]
    assert len(notifications) == 1


def test_intelligence_tool_schema_exposes_calendar_and_hung_process_watches():
    from actions.jarvis_intelligence import TOOL

    props = TOOL["parameters"]["properties"]
    assert "calendar" in props["source"]["enum"]
    assert "unresponsive" in props["condition"]["enum"]
    assert "within_minutes" in props["condition"]["enum"]
    assert "home_assistant_health" in props["source"]["enum"]
    assert "iot_ecosystem_health" in props["source"]["enum"]
    assert "has_issues" in props["condition"]["enum"]



def test_mqtt_sensor_numeric_watch_triggers_proactive_alert(tmp_path, monkeypatch):
    notifications = []
    reads = {"office_temperature": "28.4"}
    registered = []

    monkeypatch.setattr(
        watch_engine,
        "_mqtt_device_info",
        lambda alias: registered.append(alias) or {
            "alias": alias, "kind": "sensor", "readable": True,
        },
    )
    monkeypatch.setattr(
        watch_engine, "_read_mqtt_device_state",
        lambda alias: reads[alias],
    )

    engine = WatchEngine(
        tmp_path / "watches.json",
        notify=lambda row: notifications.append(row) or True,
        clock=lambda: 5000.0,
        autostart=False,
    )
    watch = engine.add(
        source="mqtt", target="office_temperature",
        condition="above", value="26.5",
        interval_seconds=10, cooldown_seconds=60,
        name="Office temperature too high",
    )

    events = engine.poll_once()

    assert registered == ["office_temperature"]
    assert watch["value"] == 26.5
    assert len(events) == 1
    assert events[0]["source"] == "mqtt"
    assert events[0]["target"] == "office_temperature"
    assert events[0]["value"] == "28.4"
    assert "28.4" in events[0]["message"]
    assert len(notifications) == 1
    assert engine.recent_events(1)[0]["notification_status"] == "sent"


def test_mqtt_sensor_state_watch_supports_presence_equality(tmp_path, monkeypatch):
    monkeypatch.setattr(
        watch_engine, "_mqtt_device_info",
        lambda alias: {"alias": alias, "kind": "sensor", "readable": True},
    )
    monkeypatch.setattr(
        watch_engine, "_read_mqtt_device_state",
        lambda _alias: "occupied",
    )
    engine = WatchEngine(
        tmp_path / "watches.json",
        clock=lambda: 6000.0,
        autostart=False,
    )
    engine.add(
        source="mqtt", target="room_presence",
        condition="equals", value="occupied",
        interval_seconds=10,
    )
    events = engine.poll_once()
    assert len(events) == 1
    assert "room_presence" in events[0]["message"]
    assert "occupied" in events[0]["message"]


def test_mqtt_watches_reject_unknown_aliases_bad_conditions_and_non_numeric_thresholds(
    tmp_path, monkeypatch
):
    def unknown(_alias):
        raise WatchError("Unknown MQTT device alias")

    monkeypatch.setattr(watch_engine, "_mqtt_device_info", unknown)
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    with pytest.raises(WatchError, match="Unknown MQTT"):
        engine.add(
            source="mqtt", target="missing_sensor",
            condition="equals", value="on",
        )

    monkeypatch.setattr(
        watch_engine, "_mqtt_device_info",
        lambda alias: {"alias": alias, "kind": "sensor", "readable": True},
    )
    with pytest.raises(WatchError, match="numeric threshold"):
        engine.add(
            source="mqtt", target="office_temperature",
            condition="above", value="warm",
        )
    with pytest.raises(WatchError, match="MQTT watches"):
        engine.add(
            source="mqtt", target="office_temperature",
            condition="running", value="true",
        )


def test_mqtt_numeric_thresholds_require_read_only_sensors_and_finite_values(tmp_path, monkeypatch):
    monkeypatch.setattr(
        watch_engine, "_mqtt_device_info",
        lambda alias: {"alias": alias, "kind": "light", "readable": True},
    )
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    with pytest.raises(WatchError, match="read-only sensor"):
        engine.add("mqtt", "desk_lamp", "above", 1)
    monkeypatch.setattr(
        watch_engine, "_mqtt_device_info",
        lambda alias: {"alias": alias, "kind": "sensor", "readable": True},
    )
    with pytest.raises(WatchError, match="finite"):
        engine.add("mqtt", "office_temperature", "above", float("inf"))
    engine.shutdown()


def test_mqtt_sensor_watch_reads_from_the_allow_list_adapter(tmp_path, monkeypatch):
    from core.intelligence import mqtt_bridge

    class StubBridge:
        def __init__(self):
            self.configured = True

        def device_info(self, alias):
            assert alias == "office_temperature"
            return {"alias": alias, "kind": "sensor", "readable": True}

        def get_state(self, alias):
            assert alias == "office_temperature"
            return {"alias": alias, "state": "23.7"}

    monkeypatch.setattr(mqtt_bridge, "MQTTBridge", StubBridge)
    assert watch_engine._mqtt_device_info("office_temperature")["kind"] == "sensor"
    assert watch_engine._read_mqtt_device_state("office_temperature") == "23.7"


def test_intelligence_tool_schema_exposes_mqtt_sensor_watches():
    from actions.jarvis_intelligence import TOOL

    props = TOOL["parameters"]["properties"]
    assert "mqtt" in props["source"]["enum"]
    assert "above" in props["condition"]["enum"]
    assert "equals" in props["condition"]["enum"]
    assert "configured MQTT device alias" in props["target"]["description"]


def test_home_assistant_ecosystem_health_watch_alerts_for_unavailable_and_invalid_states(tmp_path):
    notifications = []
    report = {
        "connected": True,
        "status": "attention",
        "issue_count": 2,
        "summary": "4 supported entities checked; 1 unavailable; 1 invalid sensor reading.",
        "counts": {
            "unavailable": 1,
            "unknown": 0,
            "invalid_sensor": 1,
            "stale_sensor": 0,
            "timestamp_missing": 0,
        },
    }
    engine = WatchEngine(
        tmp_path / "watches.json",
        notify=lambda row: notifications.append(row) or True,
        probe=lambda _watch: dict(report),
        clock=lambda: 5000.0,
        autostart=False,
    )
    watch = engine.add(
        source="home_assistant_health",
        target="ecosystem",
        condition="has_issues",
        interval_seconds=300,
        cooldown_seconds=1800,
        name="Home Assistant ecosystem health",
    )
    events = engine.poll_once()

    assert watch["value"] is None
    assert len(events) == 1
    assert events[0]["source"] == "home_assistant_health"
    assert "1 unavailable" in events[0]["message"]
    assert "1 invalid sensor readings" in events[0]["message"]
    assert notifications[0]["notification_status"] == "sending"
    assert engine.recent_events(1)[0]["notification_status"] == "sent"


def test_home_assistant_ecosystem_health_watch_detects_connectivity_loss(tmp_path):
    engine = WatchEngine(
        tmp_path / "watches.json",
        probe=lambda _watch: {
            "connected": False,
            "status": "disconnected",
            "issue_count": 1,
            "counts": {},
        },
        clock=lambda: 5000.0,
        autostart=False,
    )
    engine.add(
        source="home_assistant_health",
        target="ecosystem",
        condition="has_issues",
        value=60,
        interval_seconds=300,
    )
    events = engine.poll_once()
    assert len(events) == 1
    assert "authenticated Home Assistant API check failed" in events[0]["message"]


def test_home_assistant_ecosystem_health_watch_can_clear_and_trigger_again(tmp_path):
    now = [5000.0]
    report = [{
        "connected": True, "issue_count": 1,
        "counts": {"unavailable": 1},
    }]
    engine = WatchEngine(
        tmp_path / "watches.json",
        probe=lambda _watch: dict(report[0]),
        clock=lambda: now[0],
        autostart=False,
    )
    engine.add(
        source="home_assistant_health",
        target="ecosystem",
        condition="has_issues",
        interval_seconds=10,
        cooldown_seconds=60,
    )
    assert len(engine.poll_once()) == 1
    now[0] += 10
    report[0] = {"connected": True, "issue_count": 0, "counts": {}}
    assert engine.poll_once() == []
    now[0] += 10
    report[0] = {"connected": True, "issue_count": 2, "counts": {"unknown": 2}}
    assert len(engine.poll_once()) == 1


@pytest.mark.parametrize("target,condition,value", [
    ("sensor.office", "has_issues", None),
    ("ecosystem", "equals", "unavailable"),
    ("ecosystem", "has_issues", 4),
    ("ecosystem", "has_issues", 10081),
    ("ecosystem", "has_issues", 60.5),
    ("ecosystem", "has_issues", "later"),
])
def test_home_assistant_ecosystem_health_watch_rejects_invalid_scope_or_thresholds(
    tmp_path, target, condition, value
):
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    with pytest.raises(WatchError):
        engine.add(
            source="home_assistant_health",
            target=target,
            condition=condition,
            value=value,
        )


def test_home_assistant_ecosystem_health_watch_reads_health_report_from_configured_client(
    tmp_path, monkeypatch
):
    class FakeClient:
        def health_check(self, stale_after_minutes=None):
            assert stale_after_minutes == 360
            return {"connected": True, "issue_count": 0, "status": "healthy"}

    monkeypatch.setattr(
        "core.intelligence.home_assistant.HomeAssistantClient",
        FakeClient,
    )
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    result = engine.add(
        source="home_assistant_health",
        target="ecosystem",
        condition="has_issues",
        value=360,
    )
    assert engine._read_source(result)["status"] == "healthy"


def test_home_assistant_ecosystem_health_watch_treats_missing_configuration_as_connectivity_issue(
    tmp_path, monkeypatch
):
    from core.intelligence.home_assistant import HomeAssistantError

    class MissingClient:
        def __init__(self):
            raise HomeAssistantError("not configured")

    monkeypatch.setattr(
        "core.intelligence.home_assistant.HomeAssistantClient",
        MissingClient,
    )
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    watch = engine.add(
        source="home_assistant_health",
        target="ecosystem",
        condition="has_issues",
    )
    report = engine._read_source(watch)
    assert report["connected"] is False
    assert report["issue_count"] == 1
    assert "not configured" in report["summary"]
    assert "credential vault is unavailable" in report["summary"]


def test_unified_iot_health_watch_alerts_for_mqtt_or_home_assistant_failures_and_recovers(tmp_path):
    now = [5000.0]
    report = [{
        "status": "attention",
        "issue_count": 1,
        "summary": "MQTT broker reachable; one sensor has no state message.",
        "components": {
            "mqtt": {"status": "attention"},
            "home_assistant": {"status": "healthy"},
        },
    }]
    notifications = []
    engine = WatchEngine(
        tmp_path / "watches.json",
        probe=lambda _watch: dict(report[0]),
        notify=lambda row: notifications.append(row) or True,
        clock=lambda: now[0],
        autostart=False,
    )
    watch = engine.add(
        source="iot_ecosystem_health",
        target="ecosystem",
        condition="has_issues",
        interval_seconds=10,
        cooldown_seconds=60,
        name="Unified IoT infrastructure health",
    )
    first = engine.poll_once()
    assert len(first) == 1
    assert first[0]["watch_id"] == watch["id"]
    assert "MQTT broker reachable" in first[0]["message"]
    assert len(notifications) == 1

    now[0] += 10
    report[0] = {
        "status": "healthy",
        "issue_count": 0,
        "summary": "MQTT and Home Assistant are healthy.",
        "components": {},
    }
    assert engine.poll_once() == []

    now[0] += 10
    report[0] = {
        "status": "disconnected",
        "issue_count": 2,
        "summary": "Both configured integrations are unreachable.",
        "components": {},
    }
    second = engine.poll_once()
    assert len(second) == 1
    assert "Both configured integrations are unreachable" in second[0]["message"]


def test_unified_iot_health_watch_ignores_integrations_that_are_not_configured(tmp_path):
    engine = WatchEngine(
        tmp_path / "watches.json",
        probe=lambda _watch: {
            "status": "not_configured",
            "issue_count": 0,
            "summary": "No integrations configured.",
        },
        clock=lambda: 5000.0,
        autostart=False,
    )
    engine.add(
        source="iot_ecosystem_health",
        target="ecosystem",
        condition="has_issues",
    )
    assert engine.poll_once() == []


@pytest.mark.parametrize("target,condition,value", [
    ("mqtt", "has_issues", None),
    ("ecosystem", "equals", "attention"),
    ("ecosystem", "has_issues", 4),
    ("ecosystem", "has_issues", 10081),
    ("ecosystem", "has_issues", 30.5),
    ("ecosystem", "has_issues", "later"),
    ("ecosystem", "has_issues", True),
])
def test_unified_iot_health_watch_rejects_invalid_scope_and_thresholds(
    tmp_path, target, condition, value
):
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    with pytest.raises(WatchError):
        engine.add(
            source="iot_ecosystem_health",
            target=target,
            condition=condition,
            value=value,
        )


def test_unified_iot_health_watch_reads_the_cross_layer_diagnostic(tmp_path, monkeypatch):
    from core.intelligence import iot_health

    calls = []
    monkeypatch.setattr(
        iot_health,
        "check_iot_ecosystem_health",
        lambda stale_after_minutes=None: calls.append(stale_after_minutes) or {
            "status": "healthy", "issue_count": 0,
        },
    )
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    watch = engine.add(
        source="iot_ecosystem_health",
        target="ecosystem",
        condition="has_issues",
        value=360,
    )
    result = engine._read_source(watch)
    assert result["status"] == "healthy"
    assert calls == [360]



def test_calendar_readiness_snapshot_combines_calendar_process_and_battery(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import psutil
    from core.intelligence import caldav_calendar

    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    event_rows = [{
        "start": "2026-12-17T12:15:00+00:00",
        "summary": "Project review",
    }]
    monkeypatch.setattr(
        caldav_calendar,
        "CalDAVCalendarClient",
        lambda: SimpleNamespace(
            list_events=lambda *_args, **_kwargs: event_rows
        ),
    )
    monkeypatch.setattr(watch_engine, "_process_is_running", lambda name: False)
    monkeypatch.setattr(
        psutil, "sensors_battery",
        lambda: SimpleNamespace(percent=22),
    )

    result = watch_engine._calendar_readiness_snapshot({
        "value": 30,
        "required_process": "Teams.exe",
        "minimum_battery_percent": 40,
    }, now=now)

    assert result["summary"] == "Project review"
    assert result["minutes_until"] == 15
    assert result["within_lead"] is True
    assert result["process_running"] is False
    assert result["battery_percent"] == 22
    assert "Teams.exe is not running" in result["issues"]
    assert any("22%" in issue for issue in result["issues"])


def test_anticipation_watch_notifies_only_when_selected_preparation_check_fails(tmp_path):
    now = [10_000.0]
    state = {
        "event_key": "2026-12-17T12:15:00+00:00|Project review",
        "summary": "Project review",
        "start": "2026-12-17T12:15:00+00:00",
        "minutes_until": 15,
        "within_lead": True,
        "issues": [],
    }
    engine = WatchEngine(
        tmp_path / "watches.json",
        probe=lambda _watch: dict(state),
        clock=lambda: now[0],
        autostart=False,
    )
    watch = engine.add(
        source="anticipation",
        target="calendar_readiness",
        condition="needs_preparation",
        value=30,
        required_process="Teams.exe",
        interval_seconds=10,
    )

    assert watch["required_process"] == "Teams.exe"
    assert engine.poll_once() == []

    state["issues"] = ["Teams.exe is not running"]
    now[0] += 15
    fired = engine.poll_once()

    assert len(fired) == 1
    assert fired[0]["source"] == "anticipation"
    assert "Project review" in fired[0]["message"]
    assert "Teams.exe is not running" in fired[0]["message"]


def test_anticipation_watch_resets_for_a_different_upcoming_event_even_during_cooldown(tmp_path):
    now = [20_000.0]
    state = {
        "event_key": "event-one",
        "summary": "First meeting",
        "start": "2026-12-17T12:15:00+00:00",
        "minutes_until": 15,
        "within_lead": True,
        "issues": ["Teams.exe is not running"],
    }
    engine = WatchEngine(
        tmp_path / "watches.json",
        probe=lambda _watch: dict(state),
        clock=lambda: now[0],
        autostart=False,
    )
    engine.add(
        source="anticipation",
        target="calendar_readiness",
        condition="needs_preparation",
        value=30,
        required_process="Teams.exe",
        cooldown_seconds=600,
    )

    assert len(engine.poll_once()) == 1
    state.update({
        "event_key": "event-two",
        "summary": "Second meeting",
        "start": "2026-12-17T13:00:00+00:00",
    })
    now[0] += 30

    second = engine.poll_once()
    assert len(second) == 1
    assert "Second meeting" in second[0]["message"]
    assert len(engine.recent_events(10)) == 2


@pytest.mark.parametrize("kwargs", [
    {},
    {"minimum_battery_percent": 0},
    {"minimum_battery_percent": 101},
    {"required_process": "C:\\Program Files\\Teams.exe"},
    {"required_process": "Teams.exe", "value": 0},
    {"required_process": "Teams.exe", "value": 10081},
])
def test_anticipation_watch_validates_readiness_inputs(tmp_path, kwargs):
    engine = WatchEngine(tmp_path / "watches.json", autostart=False)
    payload = {
        "source": "anticipation",
        "target": "calendar_readiness",
        "condition": "needs_preparation",
        "value": 30,
    }
    payload.update(kwargs)
    with pytest.raises(WatchError):
        engine.add(**payload)


def test_intelligence_tool_schema_exposes_calendar_readiness_anticipation():
    from actions.jarvis_intelligence import TOOL

    props = TOOL["parameters"]["properties"]
    assert "anticipation" in props["source"]["enum"]
    assert "needs_preparation" in props["condition"]["enum"]
    assert "calendar_readiness" in props["target"]["description"]
    assert "required_process" in props
    assert "minimum_battery_percent" in props


def test_process_readiness_check_reads_only_exact_process_names(monkeypatch):
    import psutil
    from types import SimpleNamespace

    requested = []

    def process_iter(fields):
        requested.append(fields)
        return [
            SimpleNamespace(info={"name": "teams.exe"}),
            SimpleNamespace(info={"name": "browser.exe"}),
        ]

    monkeypatch.setattr(psutil, "process_iter", process_iter)

    assert watch_engine._process_is_running("Teams.exe") is True
    assert watch_engine._process_is_running("teams.exe") is True
    assert watch_engine._process_is_running("Teams Beta.exe") is False
    assert requested == [["name"], ["name"], ["name"]]


def test_watch_add_action_passes_anticipation_options(monkeypatch):
    from actions import jarvis_intelligence as action

    captured = {}

    class FakeWatches:
        def add(self, **kwargs):
            captured.update(kwargs)
            return {"id": "anticipation-1", **kwargs}

    class FakeRuntime:
        tasks = object()
        watches = FakeWatches()

    monkeypatch.setattr(action.intelligence, "ensure", lambda _player: FakeRuntime())
    result = action.jarvis_intelligence({
        "action": "watch_add",
        "source": "anticipation",
        "target": "calendar_readiness",
        "condition": "needs_preparation",
        "value": "30",
        "required_process": "Teams.exe",
        "minimum_battery_percent": 25,
    })

    assert "status=done" in result
    assert captured["required_process"] == "Teams.exe"
    assert captured["minimum_battery_percent"] == 25
