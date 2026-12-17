from __future__ import annotations

import json

from core import outcome
from core.intelligence.iot_health import check_iot_ecosystem_health


def iot_ecosystem_health(parameters: dict, player=None) -> str:
    args = dict(parameters or {})
    action = str(args.get("action") or "check").strip().lower()
    if action != "check":
        return outcome.failed("iot_ecosystem_health", "action must be check")
    try:
        stale = args.get("stale_after_minutes")
        if stale in (None, 0, "0", ""):
            stale = None
        elif isinstance(stale, bool):
            raise ValueError("stale_after_minutes must be 0 or whole minutes from 5 to 10080")
        else:
            numeric = int(stale)
            if str(stale).strip() not in {str(numeric), f"{numeric}.0"} or not 5 <= numeric <= 10080:
                raise ValueError("stale_after_minutes must be 0 or whole minutes from 5 to 10080")
            stale = numeric
        mqtt_limit = max(1, min(50, int(args.get("mqtt_limit") or 50)))
        ha_limit = max(1, min(1000, int(args.get("home_assistant_limit") or 500)))
        report = check_iot_ecosystem_health(
            stale_after_minutes=stale,
            mqtt_limit=mqtt_limit,
            home_assistant_limit=ha_limit,
        )
        return outcome.untrusted(
            "iot-ecosystem-health",
            json.dumps(report, ensure_ascii=False),
        )
    except (TypeError, ValueError, OverflowError) as exc:
        return outcome.failed("iot_ecosystem_health", str(exc))
    except Exception as exc:
        return outcome.failed(
            "iot_ecosystem_health",
            f"IoT ecosystem diagnostic failed ({type(exc).__name__}).",
        )


TOOL = {
    "name": "iot_ecosystem_health",
    "description": (
        "Run a read-only, cross-layer JARVIS smart-home diagnostic. Independently checks "
        "MQTT broker connectivity, subscriptions, registered-device state topics, Last Will and Testament (LWT) availability and timestamped-heartbeat freshness, plus Home Assistant API connectivity and supported entity health. "
        "Reports a missing state as unknown/no telemetry, not proof that a physical device is offline. "
        "Missing integrations are reported as not configured. Never publishes MQTT commands, "
        "calls Home Assistant services, repairs devices or changes configuration."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["check"]},
            "stale_after_minutes": {
                "type": "INTEGER",
                "description": "Optional Home Assistant sensor freshness threshold in whole minutes (5-10080); omit or 0 to ignore sensor age.",
            },
            "mqtt_limit": {"type": "INTEGER", "description": "Maximum MQTT devices to inspect (1-50)."},
            "home_assistant_limit": {"type": "INTEGER", "description": "Maximum Home Assistant entities to inspect (1-1000)."},
        },
        "required": ["action"],
    },
    "handler": iot_ecosystem_health,
    "tier": "core",
    "brief": "Read-only cross-layer MQTT and Home Assistant diagnostics.",
}
