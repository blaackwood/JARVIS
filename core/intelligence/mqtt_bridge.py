"""Allow-listed MQTT bridge for explicitly configured home devices.

Broker settings can come from the local IoT workspace or environment
variables. Passwords are retrieved from the OS credential vault; the bridge
never accepts arbitrary topics or payloads from the model.
"""
from __future__ import annotations

import importlib
import ipaddress
import json
import os
import re
import ssl
import threading
import time
import uuid
from dataclasses import dataclass


_ALIAS_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
_MAX_DEVICES = 50
_MAX_TOPIC_LENGTH = 200
_MAX_PAYLOAD_LENGTH = 64
_MAX_STATE_BYTES = 512


class MQTTBridgeError(RuntimeError):
    """Safe, user-displayable MQTT configuration or transport error."""


@dataclass(frozen=True)
class MQTTDevice:
    alias: str
    name: str
    state_topic: str
    kind: str = "demo"
    command_topic: str = ""
    payload_on: str = "ON"
    payload_off: str = "OFF"
    state_on: str = "ON"
    state_off: str = "OFF"

    @property
    def controllable(self) -> bool:
        return bool(self.command_topic)


def _valid_topic(value: str, *, required: bool = True) -> str:
    topic = str(value or "").strip()
    if not topic and not required:
        return ""
    if (not topic or len(topic.encode("utf-8")) > _MAX_TOPIC_LENGTH
            or any(ch in topic for ch in ("+", "#", "\x00"))
            or topic.startswith("$SYS/")):
        raise MQTTBridgeError("MQTT topics must be fixed, concrete topics without wildcards.")
    if any(part in {"", ".", ".."} for part in topic.split("/")):
        raise MQTTBridgeError("MQTT topic contains an invalid path segment.")
    return topic


def _local_host(host: str) -> bool:
    value = str(host or "").strip().strip("[]").casefold()
    if value in {"localhost", "127.0.0.1", "::1"} or value.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def _parse_devices(raw: str) -> dict[str, MQTTDevice]:
    if not raw:
        return {}
    if len(raw.encode("utf-8")) > 16_384:
        raise MQTTBridgeError("MQTT device configuration exceeds the 16 KB limit.")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        raise MQTTBridgeError("JARVIS_MQTT_DEVICES_JSON must contain valid JSON.") from None
    if not isinstance(payload, dict) or len(payload) > _MAX_DEVICES:
        raise MQTTBridgeError("MQTT device configuration must be an object with at most 50 devices.")

    devices: dict[str, MQTTDevice] = {}
    command_topics: set[str] = set()
    for alias, row in payload.items():
        if not isinstance(alias, str) or not _ALIAS_RE.fullmatch(alias):
            raise MQTTBridgeError("MQTT device aliases must start with a letter and contain only letters, numbers, _ or -.")
        if not isinstance(row, dict):
            raise MQTTBridgeError(f"MQTT device '{alias}' must be an object.")
        allowed = {
            "name", "kind", "state_topic", "command_topic",
            "payload_on", "payload_off", "state_on", "state_off",
        }
        if set(row) - allowed:
            raise MQTTBridgeError(f"MQTT device '{alias}' contains unsupported configuration fields.")
        command_topic = _valid_topic(row.get("command_topic", ""), required=False)
        raw_kind = str(row.get("kind") or "").strip().lower()
        if not raw_kind and command_topic:
            raise MQTTBridgeError("Controllable MQTT devices must declare an explicit kind.")
        kind = raw_kind or "sensor"
        if kind not in {"light", "switch", "fan", "sensor", "demo"}:
            raise MQTTBridgeError("MQTT device has an unsupported or safety-sensitive device kind.")
        state_topic = _valid_topic(row.get("state_topic"))
        if kind == "sensor" and command_topic:
            raise MQTTBridgeError("MQTT sensors must be read-only and cannot have a command topic.")
        payload_on = str(row.get("payload_on", "ON"))
        payload_off = str(row.get("payload_off", "OFF"))
        state_on = str(row.get("state_on", payload_on))
        state_off = str(row.get("state_off", payload_off))
        if command_topic:
            values = (payload_on, payload_off, state_on, state_off)
            if (any(not value or len(value.encode("utf-8")) > _MAX_PAYLOAD_LENGTH
                    or "\x00" in value for value in values)
                    or payload_on == payload_off or state_on == state_off):
                raise MQTTBridgeError(f"MQTT device '{alias}' has invalid command or expected state payloads.")
            if command_topic in command_topics:
                raise MQTTBridgeError("Each controllable MQTT device must have its own command topic.")
            command_topics.add(command_topic)
        name = " ".join(str(row.get("name") or alias).split())[:80] or alias
        devices[alias] = MQTTDevice(
            alias=alias, name=name, state_topic=state_topic, kind=kind,
            command_topic=command_topic, payload_on=payload_on,
            payload_off=payload_off, state_on=state_on, state_off=state_off,
        )
    state_topics = {device.state_topic for device in devices.values()}
    for device in devices.values():
        if device.command_topic and device.command_topic in state_topics:
            raise MQTTBridgeError(
                "A command topic must not overlap any registered device state topic."
            )
    return devices


class MQTTBridge:
    """Short-lived MQTT operations against a fixed device allow-list."""

    def __init__(self, *, env=None, timeout: float = 4.0, client_factory=None):
        self._env = dict(os.environ) if env is None else env
        stored = {}
        if env is None:
            try:
                from core.intelligence.mqtt_settings import load_mqtt_settings
                stored = load_mqtt_settings()
            except Exception as exc:
                raise MQTTBridgeError(str(exc)[:220]) from None

        def setting(env_key, stored_key, default):
            return self._env.get(env_key, stored.get(stored_key, default))

        self.timeout = max(1.0, min(10.0, float(timeout)))
        self.host = str(setting("JARVIS_MQTT_HOST", "host", "")).strip()
        self.username = str(setting("JARVIS_MQTT_USERNAME", "username", ""))
        if "JARVIS_MQTT_PASSWORD" in self._env:
            self.password = str(self._env.get("JARVIS_MQTT_PASSWORD") or "")
        elif env is None and self.username:
            try:
                from core.intelligence.mqtt_settings import get_mqtt_password
                self.password = get_mqtt_password()
            except Exception as exc:
                raise MQTTBridgeError(str(exc)[:220]) from None
        else:
            self.password = ""
        raw_tls_value = setting("JARVIS_MQTT_TLS", "tls", True)
        raw_tls = str(raw_tls_value).strip().lower()
        if raw_tls not in {"1", "true", "yes", "on", "0", "false", "no", "off"}:
            raise MQTTBridgeError("JARVIS_MQTT_TLS must be true or false.")
        self.use_tls = raw_tls in {"1", "true", "yes", "on"}
        try:
            self.port = int(setting("JARVIS_MQTT_PORT", "port", 8883 if self.use_tls else 1883))
        except (TypeError, ValueError):
            raise MQTTBridgeError("JARVIS_MQTT_PORT must be a number from 1 to 65535.") from None
        if not 1 <= self.port <= 65535:
            raise MQTTBridgeError("JARVIS_MQTT_PORT must be a number from 1 to 65535.")
        if len(self.host) > 253 or any(ch.isspace() for ch in self.host) or "://" in self.host:
            raise MQTTBridgeError("JARVIS_MQTT_HOST must be a hostname or IP address, not a URL.")
        if self.username and not self.password:
            raise MQTTBridgeError("Set both JARVIS_MQTT_USERNAME and JARVIS_MQTT_PASSWORD, or neither.")
        if self.password and not self.username:
            raise MQTTBridgeError("Set both JARVIS_MQTT_USERNAME and JARVIS_MQTT_PASSWORD, or neither.")
        if self.host and re.fullmatch(r"[A-Za-z0-9._:\-\[\]]+", self.host) is None:
            raise MQTTBridgeError("JARVIS_MQTT_HOST must be a plain hostname or IP address.")
        if self.host and not self.use_tls and not _local_host(self.host):
            raise MQTTBridgeError("Unencrypted MQTT is allowed only for localhost or a private/local host. Enable TLS for remote brokers.")
        self.ca_file = str(setting("JARVIS_MQTT_TLS_CA", "tls_ca", "")).strip()
        if "JARVIS_MQTT_DEVICES_JSON" in self._env:
            devices_raw = str(self._env.get("JARVIS_MQTT_DEVICES_JSON") or "")
        else:
            devices_raw = json.dumps(stored.get("devices") or {}, ensure_ascii=False)
        self.devices = _parse_devices(devices_raw)
        self._client_factory = client_factory

    @property
    def broker_configured(self) -> bool:
        return bool(self.host)

    @property
    def configured(self) -> bool:
        return bool(self.broker_configured and self.devices)

    def status(self) -> dict:
        try:
            importlib.import_module("paho.mqtt.client")
            client_available = True
        except ImportError:
            client_available = False
        return {
            "configured": self.configured,
            "broker_configured": self.broker_configured,
            "device_registry_configured": bool(self.devices),
            "broker": self.host or None,
            "port": self.port,
            "tls": self.use_tls,
            "authentication_configured": bool(self.username),
            "devices": len(self.devices),
            "mqtt_library_available": client_available,
            "message": None if self.configured else (
                "Set the MQTT broker and device registry in the JARVIS IoT workspace."
            ),
        }

    def list_devices(self) -> list[dict]:
        return [
            {
                "alias": device.alias,
                "name": device.name,
                "kind": device.kind,
                "readable": True,
                "controllable": device.controllable,
            }
            for device in self.devices.values()
        ]

    def device_info(self, alias: str) -> dict:
        """Validate an alias against the local registry without opening a broker connection."""
        device = self._device(alias)
        return {
            "alias": device.alias,
            "name": device.name,
            "kind": device.kind,
            "readable": True,
            "controllable": device.controllable,
        }

    def get_state(self, alias: str) -> dict:
        device = self._device(alias)
        result = {"received": threading.Event(), "value": "", "error": ""}

        def on_message(_client, _userdata, message):
            if message.topic != device.state_topic:
                return
            if len(message.payload) > _MAX_STATE_BYTES:
                result["error"] = "Device state exceeded the 512-byte limit."
            else:
                try:
                    result["value"] = message.payload.decode("utf-8")
                except UnicodeDecodeError:
                    result["error"] = "Device state was not valid UTF-8."
            result["received"].set()

        client, mqtt = self._connect(on_message=on_message)
        try:
            subscription = client.subscribe(device.state_topic, qos=0)
            if isinstance(subscription, tuple) and subscription and subscription[0] != getattr(mqtt, "MQTT_ERR_SUCCESS", 0):
                raise MQTTBridgeError("The MQTT broker rejected the state subscription.")
            if not result["received"].wait(self.timeout):
                raise MQTTBridgeError("No retained or live state arrived from that MQTT device before the timeout.")
            if result["error"]:
                raise MQTTBridgeError(result["error"])
            return {
                "alias": device.alias,
                "name": device.name,
                "state": result["value"],
            }
        finally:
            self._disconnect(client)

    @staticmethod
    def _subscribe_ready(client, mqtt, topic: str, qos: int = 0, timeout: float = 2.0):
        ready = threading.Event()
        failure = {"message": ""}

        def on_subscribe(_client, _userdata, _mid, reason_codes, *_extra):
            for code in reason_codes or []:
                value = getattr(code, "value", code)
                try:
                    rejected = int(value) >= 128
                except (TypeError, ValueError):
                    rejected = False
                if rejected:
                    failure["message"] = "The MQTT broker rejected a discovery/state subscription."
                    break
            ready.set()

        client.on_subscribe = on_subscribe
        result = client.subscribe(topic, qos=qos)
        if isinstance(result, tuple) and result and result[0] != getattr(mqtt, "MQTT_ERR_SUCCESS", 0):
            raise MQTTBridgeError("The MQTT broker rejected a subscription.")
        if not ready.wait(max(0.0, float(timeout))):
            raise MQTTBridgeError("The MQTT broker did not acknowledge a subscription in time.")
        if failure["message"]:
            raise MQTTBridgeError(failure["message"])

    def discover_devices(self, *, wait_seconds: float = 3.0, limit: int = 50) -> list[dict]:
        """Read retained Home Assistant MQTT discovery configs as import suggestions.

        No discovered device is added to the registry. Import remains an explicit
        user action in the workspace, and unsafe component domains are discarded.
        """
        max_items = max(1, min(_MAX_DEVICES, int(limit)))
        wait_seconds = max(0.2, min(8.0, float(wait_seconds)))
        found: dict[str, dict] = {}
        last_message = threading.Event()
        errors = {"count": 0, "bytes": 0}

        def expand_topic(raw, base):
            value = str(raw or "").strip()
            if value.startswith("~/"):
                if not base:
                    raise MQTTBridgeError("A relative discovery topic has no base topic.")
                value = str(base).rstrip("/") + value[1:]
            return _valid_topic(value)

        def unique_alias(seed):
            raw = re.sub(r"[^A-Za-z0-9_-]+", "_", str(seed or "device")).strip("_-")
            if not raw or not raw[0].isalpha():
                raw = "device_" + raw
            raw = raw[:40]
            alias = raw
            suffix = 2
            while any(row.get("alias") == alias for row in found.values()):
                tail = f"_{suffix}"
                alias = raw[:40 - len(tail)] + tail
                suffix += 1
            return alias

        def on_message(_client, _userdata, message):
            topic = str(getattr(message, "topic", "") or "")
            parts = topic.split("/")
            if len(parts) not in {4, 5} or parts[0] != "homeassistant" or parts[-1] != "config":
                return
            component = parts[1].lower()
            if component not in {"light", "switch", "fan", "sensor", "binary_sensor"}:
                return
            payload = getattr(message, "payload", b"")
            errors["bytes"] += len(payload or b"")
            if len(payload or b"") > 4096 or errors["bytes"] > 128_000 or len(found) >= max_items:
                return
            try:
                config = json.loads(payload.decode("utf-8"))
                if not isinstance(config, dict):
                    return
                base = config.get("~", "")
                state_topic = expand_topic(config.get("state_topic"), base)
                command_topic = ""
                kind = component if component in {"light", "switch", "fan"} else "sensor"
                if kind != "sensor" and config.get("command_topic"):
                    command_topic = expand_topic(config.get("command_topic"), base)
                payload_on = str(config.get("payload_on", "ON"))
                payload_off = str(config.get("payload_off", "OFF"))
                state_on = str(config.get("state_on", payload_on))
                state_off = str(config.get("state_off", payload_off))
                if command_topic:
                    values = (payload_on, payload_off, state_on, state_off)
                    if (any(not x or len(x.encode("utf-8")) > _MAX_PAYLOAD_LENGTH or "\x00" in x for x in values)
                            or payload_on == payload_off or state_on == state_off):
                        return
                unique_id = str(config.get("unique_id") or topic)[:120]
                device_meta = config.get("device") if isinstance(config.get("device"), dict) else {}
                entity_name = str(config.get("name") or component)[:80]
                device_name = str(device_meta.get("name") or "")[:80]
                name = device_name + " · " + entity_name if device_name else entity_name
                alias = unique_alias(unique_id)
                found[topic] = {
                    "alias": alias,
                    "name": name[:80],
                    "kind": kind,
                    "state_topic": state_topic,
                    "command_topic": command_topic,
                    "payload_on": payload_on if command_topic else "ON",
                    "payload_off": payload_off if command_topic else "OFF",
                    "state_on": state_on if command_topic else "ON",
                    "state_off": state_off if command_topic else "OFF",
                    "unique_id": unique_id,
                    "discovery_topic": topic,
                    "read_only": not bool(command_topic),
                }
                last_message.set()
            except (UnicodeDecodeError, json.JSONDecodeError, MQTTBridgeError, TypeError, ValueError):
                errors["count"] += 1

        client, mqtt = self._connect(on_message=on_message)
        try:
            # These are the two fixed Home Assistant MQTT discovery topic shapes.
            # Wildcards are used only for this read-only, internal discovery call.
            self._subscribe_ready(client, mqtt, "homeassistant/+/+/config", qos=0, timeout=self.timeout)
            self._subscribe_ready(client, mqtt, "homeassistant/+/+/+/config", qos=0, timeout=self.timeout)
            deadline = time.monotonic() + wait_seconds
            while time.monotonic() < deadline and len(found) < max_items:
                last_message.wait(min(0.2, max(0.0, deadline - time.monotonic())))
                last_message.clear()
            return list(found.values())[:max_items]
        finally:
            self._disconnect(client)

    def health_check(self, *, limit: int = 50) -> dict:
        """Read-only broker and device-state diagnostics using one bounded session.

        A missing state message is reported as unknown/no telemetry, never as
        proof that a physical device is offline. No command topics are published.
        """
        from datetime import datetime, timezone

        try:
            max_devices = max(1, min(_MAX_DEVICES, int(limit)))
        except (TypeError, ValueError, OverflowError):
            max_devices = _MAX_DEVICES
        inventory = list(self.devices.values())
        selected = inventory[:max_devices]
        truncated = len(inventory) > len(selected)
        checked_at = datetime.now(timezone.utc).isoformat()
        counts = {
            "state_available": 0,
            "no_state": 0,
            "subscription_failed": 0,
            "invalid_state": 0,
            "unknown_state": 0,
            "unavailable": 0,
        }
        broker = {
            "configured": self.broker_configured,
            "connected": None,
            "host": self.host or None,
            "port": self.port,
            "tls": self.use_tls,
            "authentication_configured": bool(self.username),
        }
        if not self.broker_configured:
            return {
                "checked_at": checked_at,
                "status": "not_configured",
                "connected": None,
                "broker": broker,
                "device_count": len(inventory),
                "checked_devices": 0,
                "truncated": truncated,
                "issue_count": 0,
                "affected_devices": 0,
                "counts": counts,
                "devices": [],
                "summary": "MQTT broker is not configured; no connection was attempted.",
            }

        topic_aliases: dict[str, list[MQTTDevice]] = {}
        for device in selected:
            topic_aliases.setdefault(device.state_topic, []).append(device)
        received: dict[str, dict] = {}
        invalid: dict[str, str] = {}
        changed = threading.Event()

        def on_message(_client, _userdata, message):
            topic = str(getattr(message, "topic", "") or "")
            if topic not in topic_aliases:
                return
            raw = getattr(message, "payload", b"") or b""
            if len(raw) > _MAX_STATE_BYTES:
                received.pop(topic, None)
                invalid[topic] = "oversized"
            else:
                try:
                    value = raw.decode("utf-8")
                    if not value.strip():
                        received.pop(topic, None)
                        invalid[topic] = "empty"
                    else:
                        invalid.pop(topic, None)
                        received[topic] = {
                            "state": value[:_MAX_STATE_BYTES],
                            "retained": bool(getattr(message, "retain", False)),
                        }
                except UnicodeDecodeError:
                    received.pop(topic, None)
                    invalid[topic] = "invalid_utf8"
            changed.set()

        try:
            client, mqtt = self._connect(on_message=on_message)
        except MQTTBridgeError as exc:
            broker["connected"] = False
            category = str(getattr(exc, "health_category", "client_error"))
            status_by_category = {
                "authentication_rejected": "authentication_failed",
                "authorization_rejected": "authorization_failed",
                "broker_unavailable": "disconnected",
                "broker_refused": "connection_refused",
                "connection_timeout": "connection_timeout",
                "tls_error": "tls_error",
                "transport_error": "transport_error",
            }
            summary_by_category = {
                "authentication_rejected": "MQTT broker rejected the configured username/password; device state could not be inspected.",
                "authorization_rejected": "MQTT broker refused this client's authorization; check its ACL/permissions.",
                "broker_unavailable": "MQTT broker reported that it is unavailable; device state could not be inspected.",
                "broker_refused": "MQTT broker refused the connection; device state could not be inspected.",
                "connection_timeout": "Timed out while connecting to the MQTT broker; device state could not be inspected.",
                "tls_error": "MQTT TLS negotiation or certificate validation failed; device state could not be inspected.",
                "transport_error": "A network transport error prevented the MQTT connection; device state could not be inspected.",
                "client_error": "MQTT client support could not initialize; check the local MQTT dependency and configuration.",
            }
            return {
                "checked_at": checked_at,
                "status": status_by_category.get(category, "disconnected"),
                "connected": False,
                "connection_issue": category,
                "broker": broker,
                "device_count": len(inventory),
                "checked_devices": 0,
                "truncated": truncated,
                "issue_count": 1,
                "affected_devices": 0,
                "counts": counts,
                "devices": [],
                "summary": summary_by_category.get(
                    category, "MQTT connection failed; device state could not be inspected."
                ),
            }

        device_results = []
        try:
            broker["connected"] = True
            if selected:
                # Subscribe to the fixed registry topics only. One shared deadline
                # keeps a large registry from multiplying the per-topic timeout.
                subscribe_deadline = time.monotonic() + self.timeout
                failed_topics = {}
                for topic in topic_aliases:
                    remaining = subscribe_deadline - time.monotonic()
                    if remaining <= 0:
                        failed_topics[topic] = "timeout"
                        continue
                    try:
                        self._subscribe_ready(
                            client, mqtt, topic, qos=0, timeout=remaining
                        )
                    except MQTTBridgeError as exc:
                        failed_topics[topic] = (
                            "rejected" if "reject" in str(exc).casefold() else "timeout"
                        )

                pending = {
                    topic for topic in topic_aliases
                    if topic not in failed_topics
                } - set(received) - set(invalid)
                deadline = time.monotonic() + self.timeout
                while pending and time.monotonic() < deadline:
                    changed.wait(min(0.2, max(0.0, deadline - time.monotonic())))
                    changed.clear()
                    pending -= set(received) | set(invalid)

                for topic, devices in topic_aliases.items():
                    for device in devices:
                        row = {
                            "alias": device.alias,
                            "name": device.name,
                            "kind": device.kind,
                        }
                        if topic in failed_topics:
                            row["status"] = "subscription_failed"
                            row["subscription_result"] = failed_topics[topic]
                        elif topic in invalid:
                            row["status"] = "invalid_state"
                            row["state_error"] = invalid[topic]
                        elif topic not in received:
                            row["status"] = "no_state"
                        else:
                            observation = received[topic]
                            state = observation["state"]
                            folded = state.strip().casefold()
                            row["state"] = state
                            row["retained"] = observation["retained"]
                            row["state_delivery"] = "retained" if observation["retained"] else "live"
                            if folded in {"unavailable", "offline", "disconnected"}:
                                row["status"] = "unavailable"
                            elif folded in {"", "unknown"}:
                                row["status"] = "unknown_state"
                            else:
                                # A retained state is the broker's last known value,
                                # not proof that the physical device is online now.
                                row["status"] = "state_available"
                        counts[row["status"]] += 1
                        device_results.append(row)
        finally:
            self._disconnect(client)

        issue_count = sum(
            count for key, count in counts.items() if key != "state_available"
        )
        affected = issue_count
        status = "attention" if issue_count or truncated else (
            "no_devices" if not selected else "healthy"
        )
        retained_count = sum(
            1 for row in device_results if row.get("state_delivery") == "retained"
        )
        live_count = sum(
            1 for row in device_results if row.get("state_delivery") == "live"
        )
        summary = (
            f"MQTT broker reachable; {counts['state_available']} device(s) returned a usable state "
            f"({retained_count} retained snapshot(s), {live_count} live update(s)); "
            f"{counts['no_state']} had no state message; "
            f"{counts['subscription_failed']} subscription(s) failed; "
            f"{counts['invalid_state']} invalid state payload(s); "
            f"{counts['unknown_state']} unknown state(s); "
            f"{counts['unavailable']} reported unavailable."
        )
        if truncated:
            summary += " The device inventory was truncated by the diagnostic limit."
        return {
            "checked_at": checked_at,
            "status": status,
            "connected": True,
            "broker": broker,
            "device_count": len(inventory),
            "checked_devices": len(selected),
            "truncated": truncated,
            "issue_count": issue_count + int(truncated),
            "affected_devices": affected,
            "counts": counts,
            "devices": device_results,
            "summary": summary,
        }

    def test_connection(self) -> dict:
        """Open a short-lived broker session without publishing or subscribing."""
        client, _mqtt = self._connect()
        try:
            return {
                "connected": True,
                "broker": self.host,
                "port": self.port,
                "tls": self.use_tls,
                "devices": len(self.devices),
            }
        finally:
            self._disconnect(client)

    def command(self, alias: str, command: str) -> dict:
        device = self._device(alias)
        command = str(command or "").strip().lower()
        if not device.controllable:
            raise MQTTBridgeError("This MQTT device is read-only; no command topic is configured.")
        if command not in {"turn_on", "turn_off"}:
            raise MQTTBridgeError("MQTT supports only the configured turn_on and turn_off commands.")
        payload = device.payload_on if command == "turn_on" else device.payload_off
        expected = device.state_on if command == "turn_on" else device.state_off
        observations = []
        changed = threading.Event()

        def on_message(_client, _userdata, message):
            if message.topic != device.state_topic:
                return
            raw = message.payload
            if len(raw) > _MAX_STATE_BYTES:
                observations.append((
                    time.monotonic(), "", "Device state exceeded the 512-byte limit.",
                    bool(getattr(message, "retain", False)),
                ))
            else:
                try:
                    observations.append((
                        time.monotonic(), raw.decode("utf-8"), "",
                        bool(getattr(message, "retain", False)),
                    ))
                except UnicodeDecodeError:
                    observations.append((
                        time.monotonic(), "", "Device state was not valid UTF-8.",
                        bool(getattr(message, "retain", False)),
                    ))
            if len(observations) >= 32:
                observations.pop(0)
            changed.set()

        client, mqtt = self._connect(on_message=on_message)
        try:
            # Subscribe and wait for SUBACK first. Any retained state delivered
            # before the command timestamp is deliberately ignored.
            self._subscribe_ready(
                client, mqtt, device.state_topic, qos=0, timeout=self.timeout
            )
            sent_at = time.monotonic()
            info = client.publish(device.command_topic, payload=payload, qos=1, retain=False)
            if getattr(info, "rc", 0) != getattr(mqtt, "MQTT_ERR_SUCCESS", 0):
                raise MQTTBridgeError("The MQTT broker rejected the command publish.")
            info.wait_for_publish(timeout=self.timeout)
            if hasattr(info, "is_published") and not info.is_published():
                raise MQTTBridgeError("The MQTT command was not acknowledged by the client before the timeout.")

            deadline = time.monotonic() + self.timeout
            reported_state = ""
            verification_error = "No matching device state feedback arrived before the timeout."
            while True:
                for timestamp, value, error, retained in observations:
                    if retained or timestamp < sent_at:
                        continue
                    if error:
                        verification_error = error
                        continue
                    reported_state = value
                    if value.strip().casefold() == expected.strip().casefold():
                        return {
                            "accepted": True, "verified": True,
                            "alias": device.alias, "name": device.name,
                            "command": command, "reported_state": value,
                            "expected_state": expected, "qos": 1, "retained": False,
                        }
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                changed.wait(min(0.2, remaining))
                changed.clear()
            return {
                "accepted": True, "verified": False,
                "alias": device.alias, "name": device.name,
                "command": command, "reported_state": reported_state or None,
                "expected_state": expected, "verification_error": verification_error,
                "qos": 1, "retained": False,
            }
        finally:
            self._disconnect(client)

    def _device(self, alias: str) -> MQTTDevice:
        value = str(alias or "").strip()
        device = self.devices.get(value)
        if not device:
            raise MQTTBridgeError("Unknown MQTT device alias. Use mqtt_control action=list to see configured devices.")
        return device

    def _new_client(self):
        if not self.broker_configured:
            raise MQTTBridgeError("MQTT broker is not configured. Set the broker host in the JARVIS IoT workspace.")
        if self._client_factory:
            return self._client_factory()
        try:
            mqtt = importlib.import_module("paho.mqtt.client")
        except ImportError:
            raise MQTTBridgeError("MQTT support requires the paho-mqtt package. Run the JARVIS setup again.") from None
        try:
            version = mqtt.CallbackAPIVersion.VERSION2
            client = mqtt.Client(
                callback_api_version=version,
                client_id="jarvis-" + uuid.uuid4().hex[:12],
                protocol=mqtt.MQTTv311,
            )
        except AttributeError:
            client = mqtt.Client(
                client_id="jarvis-" + uuid.uuid4().hex[:12],
                clean_session=True,
                protocol=getattr(mqtt, "MQTTv311", 4),
            )
        try:
            client.connect_timeout = self.timeout
        except Exception:
            pass
        if self.username:
            client.username_pw_set(self.username, self.password)
        if self.use_tls:
            try:
                client.tls_set(
                    ca_certs=self.ca_file or None,
                    cert_reqs=ssl.CERT_REQUIRED,
                    tls_version=ssl.PROTOCOL_TLS_CLIENT,
                )
            except (OSError, ValueError, TypeError):
                error = MQTTBridgeError("Could not configure MQTT TLS. Check the configured CA certificate path.")
                error.health_category = "tls_error"
                raise error from None
        return client, mqtt

    def _connect(self, on_message=None):
        client, mqtt = self._new_client()
        connected = threading.Event()
        connect_error = {"message": "", "category": ""}

        def on_connect(_client, _userdata, _flags, reason_code, *_extra):
            code = getattr(reason_code, "value", reason_code)
            try:
                accepted = int(code) == 0
            except (TypeError, ValueError):
                accepted = False
            if accepted:
                connected.set()
            else:
                try:
                    reason = int(code)
                except (TypeError, ValueError, OverflowError):
                    reason = -1
                if reason == 4:
                    connect_error["category"] = "authentication_rejected"
                    connect_error["message"] = "MQTT broker rejected the configured username/password."
                elif reason == 5:
                    connect_error["category"] = "authorization_rejected"
                    connect_error["message"] = "MQTT broker refused this client's authorization."
                elif reason == 3:
                    connect_error["category"] = "broker_unavailable"
                    connect_error["message"] = "MQTT broker reported that it is unavailable."
                else:
                    connect_error["category"] = "broker_refused"
                    connect_error["message"] = "MQTT broker refused the connection."
                connected.set()

        client.on_connect = on_connect
        if on_message is not None:
            client.on_message = on_message
        try:
            client.connect(self.host, self.port, keepalive=20)
            client.loop_start()
            if not connected.wait(self.timeout):
                error = MQTTBridgeError("Timed out while connecting to the MQTT broker.")
                error.health_category = "connection_timeout"
                raise error
            if connect_error["message"]:
                error = MQTTBridgeError(connect_error["message"])
                error.health_category = connect_error.get("category") or "broker_unavailable"
                raise error
            return client, mqtt
        except MQTTBridgeError:
            self._disconnect(client)
            raise
        except (OSError, ValueError, TimeoutError) as exc:
            self._disconnect(client)
            if "SSL" in type(exc).__name__.upper() or "CERTIFICATE" in str(exc).upper():
                category = "tls_error"
                message = "MQTT TLS negotiation or certificate validation failed."
            elif isinstance(exc, TimeoutError):
                category = "connection_timeout"
                message = "Timed out while connecting to the MQTT broker."
            else:
                category = "transport_error"
                message = f"Could not connect to the MQTT broker ({type(exc).__name__})."
            error = MQTTBridgeError(message)
            error.health_category = category
            raise error from None

    @staticmethod
    def _disconnect(client) -> None:
        try:
            client.disconnect()
        except Exception:
            pass
        try:
            client.loop_stop()
        except Exception:
            pass
