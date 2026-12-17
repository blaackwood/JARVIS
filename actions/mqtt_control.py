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
        if action == "get":
            result = bridge.get_state(str(args.get("device") or ""))
            return outcome.untrusted("mqtt-device-state", json.dumps(result, ensure_ascii=False))
        if action == "command":
            result = bridge.command(
                str(args.get("device") or ""),
                str(args.get("command") or ""),
            )
            return outcome.done("mqtt_control", **result)
        return outcome.failed("mqtt_control", "action must be status, list, get or command")
    except (MQTTBridgeError, TypeError, ValueError) as exc:
        return outcome.failed("mqtt_control", str(exc))
    except Exception as exc:
        return outcome.failed("mqtt_control", f"MQTT operation failed ({type(exc).__name__}).")


TOOL = {
    "name": "mqtt_control",
    "description": (
        "Access only devices explicitly listed in JARVIS_MQTT_DEVICES_JSON. "
        "Use status to inspect broker configuration, list to see configured device aliases, "
        "and get to read a device state topic. Controllable entries must declare an allowed kind "
        "(light, switch, fan or demo); sensors are read-only and safety-sensitive kinds are rejected. "
        "command supports only turn_on or turn_off "
        "for a configured controllable alias; the broker and topics are never supplied by the model. "
        "Every physical command requires a JARVIS HUD confirmation. MQTT credentials are read from "
        "the process environment and never returned. Remote brokers must use TLS; plaintext is "
        "permitted only for localhost or private/local hosts."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "list", "get", "command"]},
            "device": {"type": "STRING", "description": "Exact device alias from action=list."},
            "command": {"type": "STRING", "enum": ["turn_on", "turn_off"]},
        },
        "required": ["action"],
    },
    "handler": mqtt_control,
    "tier": "core",
    "brief": "Read configured MQTT sensors and control explicitly allow-listed devices with confirmation.",
}
