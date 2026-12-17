"""Safe, per-device MQTT access for explicitly configured home equipment."""
from __future__ import annotations

import json

from core import outcome
from core.intelligence.mqtt_bridge import MQTTBridge, MQTTBridgeError


def mqtt_control(parameters: dict, player=None) -> str:
    args = dict(parameters or {})
    action = str(args.get("action") or "status").strip().lower()
    try:
        bridge = MQTTBridge()
        if action == "status":
            return outcome.done("mqtt_control", broker=bridge.status())
        if action == "list":
            return outcome.done("mqtt_control", devices=bridge.list_devices())
        if action == "health":
            report = bridge.health_check(
                limit=max(1, min(50, int(args.get("limit") or 50)))
            )
            return outcome.untrusted(
                "mqtt-ecosystem-health", json.dumps(report, ensure_ascii=False)
            )
        if action == "discover":
            rows = bridge.discover_devices(
                wait_seconds=max(0.2, min(8.0, float(args.get("wait_seconds") or 3.0))),
                limit=max(1, min(50, int(args.get("limit") or 50))),
            )
            return outcome.untrusted("mqtt-discovery", json.dumps(rows, ensure_ascii=False))
        if action == "get":
            result = bridge.get_state(str(args.get("device") or ""))
            return outcome.untrusted("mqtt-device-state", json.dumps(result, ensure_ascii=False))
        if action == "command":
            result = bridge.command(
                str(args.get("device") or ""),
                str(args.get("command") or ""),
            )
            reported_state = result.pop("reported_state", None)
            device_name = result.pop("name", None)
            result["reported_state"] = (
                outcome.untrusted("mqtt-device-state", str(reported_state))
                if reported_state is not None else None
            )
            result["device_name"] = (
                outcome.untrusted("mqtt-device-name", str(device_name))
                if device_name is not None else None
            )
            if result.get("verified"):
                return outcome.done("mqtt_control", **result)
            return outcome.unverified(
                "mqtt_control",
                str(result.get("verification_error") or "The broker accepted the command, but device state feedback did not confirm it."),
                **result,
            )
        return outcome.failed("mqtt_control", "action must be status, health, discover, list, get or command")
    except (MQTTBridgeError, TypeError, ValueError) as exc:
        return outcome.failed("mqtt_control", str(exc))
    except Exception as exc:
        return outcome.failed("mqtt_control", f"MQTT operation failed ({type(exc).__name__}).")


TOOL = {
    "name": "mqtt_control",
    "description": (
        "Access only devices explicitly imported into the local JARVIS IoT registry (or explicitly configured through JARVIS_MQTT_DEVICES_JSON). "
        "Use status to inspect broker configuration, health for a read-only diagnostic of broker connectivity, authentication/ACL, subscriptions, device state, MQTT LWT availability and timestamped-heartbeat freshness, discover to read Home Assistant MQTT discovery config topics as safe import suggestions, "
        "list to see configured device aliases, and get to read a device state topic. Discovery never imports devices automatically. "
        "Controllable entries must declare an allowed kind "
        "(light, switch, fan or demo); sensors are read-only and safety-sensitive kinds are rejected. "
        "command supports only turn_on or turn_off "
        "for a configured controllable alias; the broker and topics are never supplied by the model. "
        "Every physical command requires a JARVIS HUD confirmation and waits for matching state-topic feedback; missing feedback is reported as unverified, not success. MQTT credentials are read from "
        "the operating-system credential vault or explicit environment overrides and are never returned. Remote brokers must use TLS; plaintext is "
        "permitted only for localhost or private/local hosts."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "health", "discover", "list", "get", "command"]},
            "device": {"type": "STRING", "description": "Exact device alias from action=list."},
            "limit": {"type": "INTEGER", "description": "Maximum devices to inspect for action=health or action=discover (1-50)."},
            "command": {"type": "STRING", "enum": ["turn_on", "turn_off"]},
            "wait_seconds": {"type": "NUMBER"},
        },
        "required": ["action"],
    },
    "handler": mqtt_control,
    "tier": "core",
    "brief": "Diagnose MQTT broker/device state and read sensors; control allow-listed devices only with confirmation.",
}
