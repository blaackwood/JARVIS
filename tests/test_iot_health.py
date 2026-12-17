from __future__ import annotations

from core.authorization import classify_action
from core.intelligence.iot_health import check_iot_ecosystem_health


class StubMQTT:
    def __init__(self, report=None, configured=True):
        self.report = report or {
            "status": "healthy",
            "connected": True,
            "issue_count": 0,
            "summary": "MQTT broker reachable; 2 devices returned state.",
            "counts": {"state_available": 2, "no_state": 0},
            "devices": [],
        }
        self.broker_configured = configured

    def health_check(self, limit):
        assert limit == 50
        return dict(self.report)


class StubHomeAssistant:
    def __init__(self, report=None, configured=True):
        self.report = report or {
            "status": "healthy",
            "connected": True,
            "issue_count": 0,
            "summary": "4 supported entities checked; no issues.",
            "counts": {"total": 4, "healthy": 4},
        }
        self.configured = configured

    def health_check(self, stale_after_minutes, limit):
        assert stale_after_minutes in {None, 360}
        assert limit == 500
        return dict(self.report)


def test_unified_iot_health_reports_both_integrations_without_side_effects():
    mqtt = StubMQTT()
    ha = StubHomeAssistant()
    report = check_iot_ecosystem_health(
        stale_after_minutes=360,
        mqtt_bridge=mqtt,
        home_assistant_client=ha,
    )
    assert report["status"] == "healthy"
    assert report["configured_components"] == 2
    assert report["failed_components"] == 0
    assert report["issue_count"] == 0
    assert report["read_only"] is True
    assert report["components"]["mqtt"]["counts"]["state_available"] == 2
    assert report["components"]["home_assistant"]["counts"]["total"] == 4


def test_unified_iot_health_does_not_treat_missing_integrations_as_failures():
    report = check_iot_ecosystem_health(
        mqtt_bridge=StubMQTT(configured=False),
        home_assistant_client=StubHomeAssistant(configured=False),
    )
    assert report["status"] == "not_configured"
    assert report["configured_components"] == 0
    assert report["failed_components"] == 0
    assert report["issue_count"] == 0
    assert report["components"]["mqtt"]["status"] == "not_configured"
    assert report["components"]["home_assistant"]["status"] == "not_configured"


def test_unified_iot_health_flags_one_layer_while_preserving_the_other_layer_status():
    mqtt = StubMQTT({
        "status": "attention",
        "connected": True,
        "issue_count": 1,
        "summary": "Broker reachable; one registered device has no state message.",
        "counts": {"healthy": 1, "no_state": 1},
        "devices": [{"alias": "office_sensor", "status": "no_state"}],
    })
    report = check_iot_ecosystem_health(
        mqtt_bridge=mqtt,
        home_assistant_client=StubHomeAssistant(),
    )
    assert report["status"] == "attention"
    assert report["failed_components"] == 1
    assert report["issue_count"] == 1
    assert report["components"]["home_assistant"]["status"] == "healthy"
    assert "no state message" in report["components"]["mqtt"]["summary"]


def test_unified_iot_health_distinguishes_total_connectivity_loss():
    report = check_iot_ecosystem_health(
        mqtt_bridge=StubMQTT({
            "status": "disconnected",
            "connected": False,
            "issue_count": 1,
            "summary": "MQTT broker connection failed.",
        }),
        home_assistant_client=StubHomeAssistant({
            "status": "disconnected",
            "connected": False,
            "issue_count": 1,
            "summary": "Home Assistant API request failed.",
        }),
    )
    assert report["status"] == "disconnected"
    assert report["failed_components"] == 2
    assert report["issue_count"] == 2


def test_iot_health_action_is_read_only_and_returns_untrusted_data(monkeypatch):
    import actions.iot_ecosystem_health as action

    calls = []

    def fake_check(**kwargs):
        calls.append(kwargs)
        return {"status": "healthy", "components": {"mqtt": {}, "home_assistant": {}}}

    monkeypatch.setattr(action, "check_iot_ecosystem_health", fake_check)
    result = action.iot_ecosystem_health({
        "action": "check",
        "stale_after_minutes": 360,
        "mqtt_limit": 8,
        "home_assistant_limit": 200,
    })
    assert result.startswith("<<<UNTRUSTED")
    assert calls == [{
        "stale_after_minutes": 360,
        "mqtt_limit": 8,
        "home_assistant_limit": 200,
    }]
    assert classify_action("iot_ecosystem_health", {"action": "check"}) == "read_only"
    assert classify_action("iot_ecosystem_health", {"action": "repair"}) == "unknown_high_impact"


def test_iot_health_action_rejects_invalid_staleness_thresholds():
    import actions.iot_ecosystem_health as action

    for value in (True, 1, 4, 10081, 60.5, "later", float("inf")):
        result = action.iot_ecosystem_health({
            "action": "check", "stale_after_minutes": value,
        })
        assert result.startswith("status=failed ")


def test_iot_health_action_schema_exposes_only_a_read_only_check():
    from actions.iot_ecosystem_health import TOOL

    properties = TOOL["parameters"]["properties"]
    assert properties["action"]["enum"] == ["check"]
    assert "repair" not in properties["action"]["enum"]
    assert "publish" not in properties["action"]["enum"]
