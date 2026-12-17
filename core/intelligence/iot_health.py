"""Read-only diagnostics across the configured Home Assistant and MQTT layers."""
from __future__ import annotations

from datetime import datetime, timezone


def _not_configured(component: str, message: str) -> dict:
    return {
        "status": "not_configured",
        "connected": None,
        "issue_count": 0,
        "summary": message,
        "component": component,
    }


def check_iot_ecosystem_health(
    *,
    stale_after_minutes: int | None = None,
    mqtt_limit: int = 50,
    home_assistant_limit: int = 500,
    mqtt_bridge=None,
    home_assistant_client=None,
) -> dict:
    """Check broker reachability, registered MQTT state topics and HA entity health.

    Each integration is assessed independently. A missing integration is shown
    as not configured, not as a connectivity failure. This function never calls
    a Home Assistant service or publishes an MQTT message.
    """
    from core.intelligence.mqtt_bridge import MQTTBridge, MQTTBridgeError

    checked_at = datetime.now(timezone.utc).isoformat()
    try:
        mqtt = mqtt_bridge if mqtt_bridge is not None else MQTTBridge()
        if not mqtt.broker_configured:
            mqtt_report = _not_configured(
                "mqtt", "MQTT broker is not configured; no connection was attempted."
            )
        else:
            mqtt_report = mqtt.health_check(limit=mqtt_limit)
    except MQTTBridgeError:
        mqtt_report = {
            "status": "configuration_error",
            "connected": None,
            "issue_count": 1,
            "summary": "MQTT configuration or credentials could not be loaded.",
            "component": "mqtt",
        }
    except (TypeError, ValueError, OverflowError):
        mqtt_report = {
            "status": "configuration_error",
            "connected": None,
            "issue_count": 1,
            "summary": "MQTT diagnostic settings are invalid.",
            "component": "mqtt",
        }
    except Exception:
        mqtt_report = {
            "status": "configuration_error",
            "connected": None,
            "issue_count": 1,
            "summary": "MQTT diagnostic failed unexpectedly; sensitive configuration details were withheld.",
            "component": "mqtt",
        }

    from core.intelligence.home_assistant import HomeAssistantClient, HomeAssistantError

    try:
        home_assistant = (
            home_assistant_client
            if home_assistant_client is not None else HomeAssistantClient()
        )
        if not home_assistant.configured:
            ha_report = _not_configured(
                "home_assistant",
                "Home Assistant URL or token is not configured; no API request was attempted.",
            )
        else:
            ha_report = home_assistant.health_check(
                stale_after_minutes=stale_after_minutes,
                limit=home_assistant_limit,
            )
    except HomeAssistantError:
        ha_report = {
            "status": "configuration_error",
            "connected": None,
            "issue_count": 1,
            "summary": "Home Assistant configuration or credentials could not be loaded.",
            "component": "home_assistant",
        }
    except (TypeError, ValueError, OverflowError):
        ha_report = {
            "status": "configuration_error",
            "connected": None,
            "issue_count": 1,
            "summary": "Home Assistant diagnostic settings are invalid.",
            "component": "home_assistant",
        }
    except Exception:
        ha_report = {
            "status": "configuration_error",
            "connected": None,
            "issue_count": 1,
            "summary": "Home Assistant diagnostic failed unexpectedly; sensitive configuration details were withheld.",
            "component": "home_assistant",
        }

    components = {
        "mqtt": mqtt_report,
        "home_assistant": ha_report,
    }
    active = [
        row for row in components.values()
        if row.get("status") != "not_configured"
    ]
    failures = [
        row for row in active
        if row.get("status") in {"attention", "disconnected", "configuration_error"}
        or (row.get("connected") is False)
        or int(row.get("issue_count") or 0) > 0
    ]
    if failures:
        disconnected = [
            row for row in failures
            if row.get("status") == "disconnected" or row.get("connected") is False
        ]
        status = "disconnected" if len(disconnected) == len(active) and active else "attention"
    elif active:
        status = "healthy"
    else:
        status = "not_configured"

    issue_count = sum(int(row.get("issue_count") or 0) for row in components.values())
    configured_components = sum(
        row.get("status") != "not_configured" for row in components.values()
    )
    failed_components = len(failures)
    summary = (
        f"IoT ecosystem: {configured_components}/2 integration(s) configured; "
        f"{failed_components} integration(s) need attention; {issue_count} reported issue(s). "
        f"MQTT: {mqtt_report.get('summary', 'diagnostic unavailable')} "
        f"Home Assistant: {ha_report.get('summary', 'diagnostic unavailable')}"
    )
    return {
        "checked_at": checked_at,
        "status": status,
        "issue_count": issue_count,
        "configured_components": configured_components,
        "failed_components": failed_components,
        "stale_after_minutes": stale_after_minutes,
        "components": components,
        "summary": summary,
        "read_only": True,
    }
