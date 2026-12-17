#!/usr/bin/env python3
"""Hardware-free integration lab for JARVIS Home Assistant and MQTT clients.

Run from the repository root:
    python tools/iot_simulation_lab.py
    python tools/iot_simulation_lab.py --json

All traffic is handled in memory. This module never opens a socket, reads
credentials from the environment, or contacts a real Home Assistant/MQTT host.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import urllib.error
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any


# Allow direct execution as: python tools/iot_simulation_lab.py from any cwd.
_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))


from core.intelligence.home_assistant import HomeAssistantClient, HomeAssistantError
from core.intelligence.mqtt_bridge import MQTTBridge, MQTTBridgeError


@dataclass
class _SimulationResponse:
    """Small urllib-compatible response object."""

    payload: bytes

    def __enter__(self) -> "_SimulationResponse":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def read(self, amount: int = -1) -> bytes:
        return self.payload if amount is None or amount < 0 else self.payload[:amount]


class SimulatedHomeAssistant:
    """In-memory subset of the Home Assistant REST API used by JARVIS."""

    def __init__(self) -> None:
        self.states: dict[str, dict[str, Any]] = {
            "light.study_lamp": {
                "entity_id": "light.study_lamp",
                "state": "off",
                "attributes": {"friendly_name": "Study lamp", "brightness": 0},
            },
            "climate.bedroom_ac": {
                "entity_id": "climate.bedroom_ac",
                "state": "cool",
                "attributes": {
                    "friendly_name": "Bedroom air conditioner",
                    "temperature": 24.0,
                    "current_temperature": 27.0,
                    "min_temp": 16.0,
                    "max_temp": 30.0,
                    "hvac_modes": ["off", "cool", "heat", "fan_only"],
                    "fan_modes": ["auto", "low", "medium", "high"],
                    "swing_modes": ["off", "vertical", "horizontal"],
                    "preset_modes": ["none", "eco", "sleep"],
                    "fan_mode": "auto",
                    "swing_mode": "off",
                    "preset_mode": "none",
                },
            },
            "notify.alexa_bedroom_speak": {
                "entity_id": "notify.alexa_bedroom_speak",
                "state": "idle",
                "attributes": {"friendly_name": "Bedroom Alexa Speak"},
            },
            "lock.front_door": {
                "entity_id": "lock.front_door",
                "state": "locked",
                "attributes": {"friendly_name": "Front door lock"},
            },
        }
        self.service_calls: list[dict[str, Any]] = []
        self.announcements: list[dict[str, str]] = []
        self.apply_service_effects = True

    def opener(self, request: Any, timeout: float = 6.0) -> _SimulationResponse:
        """Handle an urllib Request without making a network connection."""
        del timeout
        headers = {key.casefold(): value for key, value in request.header_items()}
        if headers.get("authorization") != "Bearer simulation-token":
            raise urllib.error.HTTPError(
                request.full_url, 401, "Unauthorized", hdrs=None, fp=None
            )

        path = urllib.parse.urlsplit(request.full_url).path
        method = request.get_method().upper()
        result: Any

        if method == "GET" and path == "/api/":
            result = {"message": "JARVIS simulated Home Assistant"}
        elif method == "GET" and path == "/api/states":
            result = list(copy.deepcopy(self.states).values())
        elif method == "GET" and path.startswith("/api/states/"):
            entity_id = urllib.parse.unquote(path.removeprefix("/api/states/"))
            if entity_id not in self.states:
                raise urllib.error.HTTPError(
                    request.full_url, 404, "Entity not found", hdrs=None, fp=None
                )
            result = copy.deepcopy(self.states[entity_id])
        elif method == "POST" and path.startswith("/api/services/"):
            pieces = path.removeprefix("/api/services/").split("/")
            if len(pieces) != 2:
                raise urllib.error.HTTPError(
                    request.full_url, 404, "Unknown service", hdrs=None, fp=None
                )
            domain, service = pieces
            raw_data = request.data or b"{}"
            try:
                payload = json.loads(raw_data.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise urllib.error.HTTPError(
                    request.full_url, 400, "Invalid JSON", hdrs=None, fp=None
                ) from None
            if not isinstance(payload, dict):
                raise urllib.error.HTTPError(
                    request.full_url, 400, "Invalid service payload", hdrs=None, fp=None
                )
            self.service_calls.append({
                "domain": domain,
                "service": service,
                "payload": copy.deepcopy(payload),
            })
            if domain == "notify" and service == "send_message":
                self.announcements.append({
                    "entity_id": str(payload.get("entity_id") or ""),
                    "message": str(payload.get("message") or ""),
                })
            elif self.apply_service_effects:
                self._apply_service(domain, service, payload)
            result = {"accepted": True}
        else:
            raise urllib.error.HTTPError(
                request.full_url, 404, "Endpoint not implemented in simulation",
                hdrs=None, fp=None,
            )

        return _SimulationResponse(
            json.dumps(result, ensure_ascii=False).encode("utf-8")
        )

    def _apply_service(
        self, domain: str, service: str, payload: dict[str, Any]
    ) -> None:
        entity_id = str(payload.get("entity_id") or "")
        state = self.states.get(entity_id)
        if state is None:
            return
        attrs = state.setdefault("attributes", {})

        if domain in {"light", "switch", "fan"}:
            if service == "turn_on":
                state["state"] = "on"
            elif service == "turn_off":
                state["state"] = "off"
            elif service == "toggle":
                state["state"] = "off" if state.get("state") == "on" else "on"
            elif service == "set_percentage":
                attrs["percentage"] = float(payload["percentage"])
        elif domain == "climate":
            if service == "set_temperature":
                for key in ("temperature", "target_temp_high", "target_temp_low"):
                    if key in payload:
                        attrs[key] = float(payload[key])
                if payload.get("hvac_mode"):
                    state["state"] = str(payload["hvac_mode"])
            elif service == "set_hvac_mode":
                state["state"] = str(payload["hvac_mode"])
            elif service == "set_fan_mode":
                attrs["fan_mode"] = str(payload["fan_mode"])
            elif service == "set_swing_mode":
                attrs["swing_mode"] = str(payload["swing_mode"])
            elif service == "set_preset_mode":
                attrs["preset_mode"] = str(payload["preset_mode"])
            elif service == "turn_off":
                state["state"] = "off"
            elif service == "turn_on" and state.get("state") == "off":
                state["state"] = "cool"


class _SimulatedPublishInfo:
    rc = 0

    def wait_for_publish(self, timeout: float | None = None) -> None:
        del timeout

    def is_published(self) -> bool:
        return True


class _SimulatedMQTTModule:
    MQTT_ERR_SUCCESS = 0


class SimulatedMQTTBroker:
    """Small in-memory MQTT broker/device model for the JARVIS bridge contract."""

    def __init__(self) -> None:
        self.states = {
            "jarvis/desk/lamp/state": "OFF",
            "jarvis/office/temperature": "22.4",
        }
        self.command_routes = {
            "jarvis/desk/lamp/set": (
                "jarvis/desk/lamp/state", "ON", "OFF"
            ),
        }
        self.command_effects_enabled = True
        self.feedback_enabled = True
        self.connection_available = True
        self.published: list[dict[str, Any]] = []
        self.subscriptions: list[dict[str, Any]] = []

    def client_factory(self) -> tuple["_SimulatedMQTTClient", _SimulatedMQTTModule]:
        return _SimulatedMQTTClient(self), _SimulatedMQTTModule()


class _SimulatedMQTTClient:
    def __init__(self, broker: SimulatedMQTTBroker) -> None:
        self.broker = broker
        self.on_connect = None
        self.on_message = None
        self.on_subscribe = None
        self.subscribed_topics: set[str] = set()
        self.loop_running = False
        self.disconnected = False

    def connect(self, host: str, port: int, keepalive: int = 60) -> None:
        del host, port, keepalive
        reason = 0 if self.broker.connection_available else 3
        if self.on_connect:
            self.on_connect(self, None, {}, reason, None)

    def loop_start(self) -> None:
        self.loop_running = True

    def loop_stop(self) -> None:
        self.loop_running = False

    def disconnect(self) -> None:
        self.disconnected = True

    def subscribe(self, topic: str, qos: int = 0) -> tuple[int, int]:
        self.subscribed_topics.add(topic)
        self.broker.subscriptions.append({"topic": topic, "qos": qos})
        if self.on_subscribe:
            self.on_subscribe(self, None, 1, [0], None)
        if topic in self.broker.states and self.on_message:
            self.on_message(
                self, None,
                _SimulatedMessage(
                    topic, self.broker.states[topic].encode("utf-8"), retain=True
                ),
            )
        return (0, 1)

    def publish(
        self, topic: str, payload: Any, qos: int = 0, retain: bool = False
    ) -> _SimulatedPublishInfo:
        raw_payload = (
            payload if isinstance(payload, bytes) else str(payload).encode("utf-8")
        )
        self.broker.published.append({
            "topic": topic, "payload": raw_payload.decode("utf-8", errors="replace"),
            "qos": qos, "retain": retain,
        })
        route = self.broker.command_routes.get(topic)
        if route:
            state_topic, on_payload, off_payload = route
            if self.broker.command_effects_enabled:
                if raw_payload == on_payload.encode("utf-8"):
                    next_state = on_payload
                elif raw_payload == off_payload.encode("utf-8"):
                    next_state = off_payload
                else:
                    next_state = self.broker.states.get(state_topic, "")
                self.broker.states[state_topic] = next_state
                if self.broker.feedback_enabled and state_topic in self.subscribed_topics:
                    if self.on_message:
                        self.on_message(
                            self, None,
                            _SimulatedMessage(
                                state_topic, next_state.encode("utf-8"), retain=False
                            ),
                        )
        return _SimulatedPublishInfo()


@dataclass
class _SimulatedMessage:
    topic: str
    payload: bytes
    retain: bool = False


def _record(checks: list[dict[str, str]], name: str, detail: str) -> None:
    checks.append({"name": name, "status": "passed", "detail": detail})


def run_simulation_lab() -> dict[str, Any]:
    """Run deterministic integration scenarios against the production clients."""
    checks: list[dict[str, str]] = []

    # Home Assistant API paths use the real client and an in-memory urllib opener.
    simulated_ha = SimulatedHomeAssistant()
    ha = HomeAssistantClient(
        base_url="http://127.0.0.1:8123",
        token="simulation-token",
        timeout=1,
        opener=simulated_ha.opener,
    )
    connection = ha.status()
    assert connection.get("connected") is True
    _record(checks, "home_assistant_connection", "Authenticated REST session succeeded in memory.")

    light_result = ha.call_service_verified(
        "light", "turn_on", "light.study_lamp", {"brightness_pct": 65},
        verify_timeout=0.6, poll_interval=0.1,
    )
    assert light_result.get("accepted") is True and light_result.get("verified") is True
    assert light_result.get("state") == "on"
    _record(checks, "home_assistant_light_control", "Light command was accepted and the simulated state confirmed ON.")

    climate_result = ha.call_service_verified(
        "climate", "set_temperature", "climate.bedroom_ac",
        {"temperature": 22, "hvac_mode": "cool"},
        verify_timeout=0.6, poll_interval=0.1,
    )
    assert climate_result.get("verified") is True
    assert abs(float(climate_result["attributes"]["temperature"]) - 22.0) < 0.01
    _record(checks, "home_assistant_climate_control", "Air-conditioner setpoint was applied and confirmed at 22°C.")

    # The service endpoint accepts the command, but the simulated device fails
    # to reflect it. JARVIS must not claim that the action was verified.
    simulated_ha.apply_service_effects = False
    no_feedback = ha.call_service_verified(
        "light", "turn_off", "light.study_lamp", {},
        verify_timeout=0.5, poll_interval=0.1,
    )
    assert no_feedback.get("accepted") is True and no_feedback.get("verified") is False
    assert no_feedback.get("state") == "on"
    _record(checks, "home_assistant_unverified_result", "Accepted command without matching state remained explicitly unverified.")

    announce = ha.announce_alexa(
        "notify.alexa_bedroom_speak", "JARVIS simulation announcement."
    )
    assert announce.get("accepted") is True and announce.get("verified") is False
    assert len(simulated_ha.announcements) == 1
    _record(checks, "alexa_announcement_boundary", "Announcement acceptance was recorded without claiming that audio played or was heard.")

    service_count_before_unsafe_call = len(simulated_ha.service_calls)
    try:
        ha.call_service("lock", "unlock", "lock.front_door", {})
    except HomeAssistantError:
        pass
    else:
        raise AssertionError("The Home Assistant allow-list did not block a lock command.")
    assert len(simulated_ha.service_calls) == service_count_before_unsafe_call
    _record(checks, "home_assistant_safety_block", "Unsafe lock control was rejected before reaching the simulated service endpoint.")

    # MQTT uses the real bridge and an in-memory fake broker.
    broker = SimulatedMQTTBroker()
    devices = {
        "desk_lamp": {
            "name": "Desk lamp (simulated)",
            "kind": "light",
            "state_topic": "jarvis/desk/lamp/state",
            "command_topic": "jarvis/desk/lamp/set",
            "payload_on": "ON",
            "payload_off": "OFF",
            "state_on": "ON",
            "state_off": "OFF",
        },
        "office_temperature": {
            "name": "Office temperature (simulated)",
            "kind": "sensor",
            "state_topic": "jarvis/office/temperature",
        },
    }
    mqtt_env = {
        "JARVIS_MQTT_HOST": "127.0.0.1",
        "JARVIS_MQTT_PORT": "1883",
        "JARVIS_MQTT_TLS": "false",
        "JARVIS_MQTT_DEVICES_JSON": json.dumps(devices),
    }
    bridge = MQTTBridge(
        env=mqtt_env,
        timeout=1,
        client_factory=broker.client_factory,
    )

    broker_status = bridge.test_connection()
    assert broker_status.get("connected") is True
    _record(checks, "mqtt_broker_connection", "Broker handshake completed using the in-memory MQTT model.")

    mqtt_command = bridge.command("desk_lamp", "turn_on")
    assert mqtt_command.get("accepted") is True and mqtt_command.get("verified") is True
    assert mqtt_command.get("reported_state") == "ON"
    last_publish = broker.published[-1]
    assert last_publish["qos"] == 1 and last_publish["retain"] is False
    _record(checks, "mqtt_device_control", "Lamp reached ON with fresh state feedback; command used QoS 1 and retain=false.")

    sensor_state = bridge.get_state("office_temperature")
    assert sensor_state.get("state") == "22.4"
    _record(checks, "mqtt_sensor_read", "Read-only temperature sensor returned its retained 22.4°C snapshot.")

    # Simulate a device whose command is accepted and changes its retained state,
    # but which fails to publish the fresh state feedback required by JARVIS.
    broker.feedback_enabled = False
    mqtt_unverified = bridge.command("desk_lamp", "turn_off")
    assert mqtt_unverified.get("accepted") is True
    assert mqtt_unverified.get("verified") is False
    assert broker.states["jarvis/desk/lamp/state"] == "OFF"
    _record(checks, "mqtt_missing_feedback", "Command was accepted and the device state changed, but missing fresh feedback prevented a success claim.")

    publishes_before_sensor_command = len(broker.published)
    try:
        bridge.command("office_temperature", "turn_on")
    except MQTTBridgeError:
        pass
    else:
        raise AssertionError("The MQTT bridge allowed a command to a read-only sensor.")
    assert len(broker.published) == publishes_before_sensor_command
    _record(checks, "mqtt_sensor_safety_block", "Read-only sensor rejected control before any MQTT publish.")

    return {
        "ok": True,
        "mode": "in_memory_only",
        "network_access": False,
        "physical_hardware_required": False,
        "passed": len(checks),
        "failed": 0,
        "checks": checks,
        "notes": [
            "All scenarios used the production HomeAssistantClient and MQTTBridge.",
            "No network sockets, real credentials, external services or physical devices were used.",
            "A verified simulated state proves application logic only; it does not prove real hardware actuation.",
            "Alexa announcement acceptance is deliberately not reported as proof of audible playback.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true",
        help="Print the complete machine-readable report as JSON.",
    )
    args = parser.parse_args(argv)

    try:
        report = run_simulation_lab()
    except Exception as exc:
        failure = {
            "ok": False,
            "mode": "in_memory_only",
            "network_access": False,
            "error": f"{type(exc).__name__}: {exc}",
        }
        if args.json:
            print(json.dumps(failure, ensure_ascii=False, indent=2))
        else:
            print("JARVIS IOT SIMULATION LAB — FAILED")
            print(f"[FAIL] {failure['error']}")
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("JARVIS IOT SIMULATION LAB")
    print("=" * 42)
    for item in report["checks"]:
        print(f"[PASS] {item['name']}: {item['detail']}")
    print("-" * 42)
    print(
        f"RESULT: {report['passed']}/{report['passed'] + report['failed']} checks passed"
    )
    print("Mode: in-memory only | Network: disabled | Hardware: not required")
    print("Note: this validates software behavior, not physical device actuation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
