"""A deliberately narrow Home Assistant REST adapter.

The token is read from the OS credential vault or process environment, never from project files or logs.
Only reversible, allow-listed home services are exposed. Locks, alarms, covers,
garage doors, arbitrary services and credential entities are not controllable.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request


_ENTITY_RE = re.compile(r"^[a-z_]+\.[a-zA-Z0-9_]+$")
SUPPORTED_ENTITY_DOMAINS = frozenset({
    "binary_sensor", "climate", "fan", "light", "media_player", "sensor", "switch",
})
_SERVICES = {
    "light": {
        "turn_on": {"brightness_pct", "color_temp_kelvin", "transition"},
        "turn_off": {"transition"},
        "toggle": {"transition"},
    },
    "switch": {"turn_on": set(), "turn_off": set(), "toggle": set()},
    "climate": {
        "set_temperature": {"temperature", "target_temp_high", "target_temp_low", "hvac_mode"},
        "set_hvac_mode": {"hvac_mode"},
        "set_fan_mode": {"fan_mode"},
        "set_swing_mode": {"swing_mode"},
        "set_preset_mode": {"preset_mode"},
        "turn_on": set(), "turn_off": set(),
    },
    "media_player": {
        "media_play": set(), "media_pause": set(), "media_next_track": set(),
        "media_previous_track": set(), "volume_set": {"volume_level"},
    },
    "fan": {
        "turn_on": set(), "turn_off": set(), "toggle": set(),
        "set_percentage": {"percentage"},
    },
}
_SERVICE_REQUIRED = {
    ("climate", "set_hvac_mode"): {"hvac_mode"},
    ("climate", "set_fan_mode"): {"fan_mode"},
    ("climate", "set_swing_mode"): {"swing_mode"},
    ("climate", "set_preset_mode"): {"preset_mode"},
    ("media_player", "volume_set"): {"volume_level"},
    ("fan", "set_percentage"): {"percentage"},
}


class HomeAssistantError(RuntimeError):
    pass


def _normalise_url(raw: str) -> str:
    raw = str(raw or "").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HomeAssistantError("Home Assistant URL must be an http(s) address.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise HomeAssistantError("Home Assistant URL must not contain credentials, query or fragment.")
    if parsed.scheme == "http":
        host = parsed.hostname.casefold()
        local = host == "localhost" or host.endswith(".local")
        try:
            address = ipaddress.ip_address(host)
            local = local or address.is_private or address.is_loopback or address.is_link_local
        except ValueError:
            pass
        if not local:
            raise HomeAssistantError("Plain HTTP is allowed only for a local Home Assistant host; use HTTPS remotely.")
    return raw


def _validate_service(domain: str, service: str, entity_id: str, data: dict | None = None) -> dict:
    domain = str(domain or "").strip().lower()
    service = str(service or "").strip().lower()
    entity_id = str(entity_id or "").strip()
    if not _ENTITY_RE.fullmatch(entity_id):
        raise HomeAssistantError("Provide one valid entity_id, such as light.living_room.")
    if entity_id.split(".", 1)[0] != domain:
        raise HomeAssistantError("The entity domain must match the requested service domain.")
    allowed = _SERVICES.get(domain, {}).get(service)
    if allowed is None:
        raise HomeAssistantError("That Home Assistant service is not enabled by JARVIS.")
    payload = dict(data or {})
    unexpected = set(payload) - allowed
    if unexpected:
        raise HomeAssistantError("Unsupported service fields: " + ", ".join(sorted(unexpected)))
    required = _SERVICE_REQUIRED.get((domain, service), set())
    if not required.issubset(payload):
        raise HomeAssistantError("Missing required service data: " + ", ".join(sorted(required - set(payload))))
    if domain == "climate" and service == "set_temperature":
        has_single = "temperature" in payload
        has_range = {"target_temp_high", "target_temp_low"}.issubset(payload)
        if not (has_single or has_range):
            raise HomeAssistantError("Climate set_temperature requires temperature or both target_temp_high and target_temp_low.")
    if domain == "climate" and {"target_temp_high", "target_temp_low"}.issubset(payload):
        if float(payload["target_temp_high"]) <= float(payload["target_temp_low"]):
            raise HomeAssistantError("target_temp_high must be greater than target_temp_low.")
    numeric_ranges = {
        "brightness_pct": (0, 100), "color_temp_kelvin": (1000, 20000),
        "transition": (0, 600), "temperature": (5, 35),
        "target_temp_high": (5, 35), "target_temp_low": (5, 35),
        "volume_level": (0, 1), "percentage": (0, 100),
    }
    for key, (low, high) in numeric_ranges.items():
        if key in payload:
            try:
                value = float(payload[key])
            except (TypeError, ValueError):
                raise HomeAssistantError(f"{key} must be a number.") from None
            if not low <= value <= high:
                raise HomeAssistantError(f"{key} must be between {low} and {high}.")
            payload[key] = value
    for key in ("hvac_mode", "fan_mode", "swing_mode", "preset_mode"):
        if key in payload:
            value = str(payload[key]).strip()
            if not value or len(value) > 40 or any(ord(ch) < 32 for ch in value):
                raise HomeAssistantError(f"{key} must be a short, plain-text value.")
            payload[key] = value
    payload["entity_id"] = entity_id
    return payload


class HomeAssistantClient:
    def __init__(self, base_url: str | None = None, token: str | None = None,
                 timeout: float = 6.0, opener=None):
        if base_url is not None:
            raw_url = base_url
        elif "JARVIS_HOME_ASSISTANT_URL" in os.environ:
            raw_url = os.environ.get("JARVIS_HOME_ASSISTANT_URL", "")
        else:
            try:
                from core.intelligence.mqtt_settings import load_mqtt_settings
                raw_url = load_mqtt_settings().get("home_assistant_url", "")
            except Exception as exc:
                raise HomeAssistantError(str(exc)[:220]) from None
        self.base_url = _normalise_url(raw_url) if raw_url else ""

        if token is not None:
            self.token = token
        elif "JARVIS_HOME_ASSISTANT_TOKEN" in os.environ:
            self.token = os.environ.get("JARVIS_HOME_ASSISTANT_TOKEN", "")
        elif self.base_url:
            try:
                from core.intelligence.mqtt_settings import get_home_assistant_token
                self.token = get_home_assistant_token()
            except Exception as exc:
                raise HomeAssistantError(str(exc)[:220]) from None
        else:
            self.token = ""
        self.timeout = max(1.0, min(20.0, float(timeout)))
        self._opener = opener or urllib.request.urlopen

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.token)

    def status(self) -> dict:
        if not self.configured:
            return {
                "configured": False,
                "message": "Configure the Home Assistant URL and long-lived token in the JARVIS IoT workspace, or use the legacy JARVIS_HOME_ASSISTANT_URL and JARVIS_HOME_ASSISTANT_TOKEN environment variables.",
            }
        try:
            self._request("/api/")
            return {"configured": True, "connected": True, "base_url": self.base_url}
        except HomeAssistantError as exc:
            return {"configured": True, "connected": False, "base_url": self.base_url,
                    "error": str(exc)}

    def _request(self, path: str, method: str = "GET", payload: dict | None = None):
        if not self.configured:
            raise HomeAssistantError("Home Assistant is not configured in the JARVIS IoT workspace or process environment.")
        url = self.base_url + path
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            url, data=body, method=method,
            headers={"Authorization": "Bearer " + self.token,
                     "Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with self._opener(request, timeout=self.timeout) as response:
                raw = response.read(2_000_000)
            return json.loads(raw.decode("utf-8")) if raw else {}
        except urllib.error.HTTPError as exc:
            raise HomeAssistantError(f"Home Assistant returned HTTP {exc.code}.") from None
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", "connection failed")
            raise HomeAssistantError(f"Could not reach Home Assistant: {reason}.") from None
        except (TimeoutError, OSError) as exc:
            raise HomeAssistantError(f"Could not reach Home Assistant: {type(exc).__name__}.") from None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HomeAssistantError("Home Assistant returned an invalid JSON response.") from None

    def list_states(self, domain: str = "", limit: int = 100) -> list[dict]:
        rows = self._request("/api/states")
        if not isinstance(rows, list):
            raise HomeAssistantError("Home Assistant returned an unexpected state list.")
        domain = str(domain or "").strip().lower()
        out = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            entity_id = str(row.get("entity_id") or "")
            if domain and entity_id.split(".", 1)[0] != domain:
                continue
            attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
            out.append({
                "entity_id": entity_id,
                "state": str(row.get("state") or ""),
                "name": str(attrs.get("friendly_name") or entity_id),
                "last_changed": str(row.get("last_changed") or ""),
            })
            if len(out) >= max(1, min(500, int(limit))):
                break
        return out

    def list_supported_entities(self, limit: int = 500) -> list[dict]:
        """Discover readable device entities without exposing unsafe control domains."""
        rows = self._request("/api/states")
        if not isinstance(rows, list):
            raise HomeAssistantError("Home Assistant returned an unexpected state list.")
        max_items = max(1, min(500, int(limit)))
        out = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            entity_id = str(row.get("entity_id") or "")
            domain = entity_id.partition(".")[0]
            if domain not in SUPPORTED_ENTITY_DOMAINS or not _ENTITY_RE.fullmatch(entity_id):
                continue
            attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
            out.append({
                "entity_id": entity_id,
                "domain": domain,
                "state": str(row.get("state") or ""),
                "name": str(attrs.get("friendly_name") or entity_id),
                "last_changed": str(row.get("last_changed") or ""),
            })
            if len(out) >= max_items:
                break
        return out

    def list_alexa_targets(self, limit: int = 50) -> list[dict]:
        """List only Alexa Devices Speak/Announce notify entities."""
        rows = self._request("/api/states")
        if not isinstance(rows, list):
            raise HomeAssistantError("Home Assistant returned an unexpected state list.")
        out = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            entity_id = str(row.get("entity_id") or "")
            if not re.fullmatch(r"notify\.[a-zA-Z0-9_]+_(?:speak|announce)", entity_id):
                continue
            attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
            out.append({
                "entity_id": entity_id,
                "name": str(attrs.get("friendly_name") or entity_id),
                "channel": "announce" if entity_id.endswith("_announce") else "speak",
                "state": str(row.get("state") or ""),
            })
            if len(out) >= max(1, min(100, int(limit))):
                break
        return out

    def announce_alexa(self, entity_id: str, message: str) -> dict:
        """Ask a registered Alexa Speak/Announce target to speak plain text."""
        entity_id = str(entity_id or "").strip()
        if not re.fullmatch(r"notify\.[a-zA-Z0-9_]+_(?:speak|announce)", entity_id):
            raise HomeAssistantError("Choose a discovered Alexa Speak or Announce entity.")
        # Confirm that this is an existing target; never allow arbitrary notify services.
        targets = {row["entity_id"] for row in self.list_alexa_targets(limit=100)}
        if entity_id not in targets:
            raise HomeAssistantError("That Alexa announcement target was not discovered in Home Assistant.")
        text = str(message or "")
        text = re.sub(r"<[^>]*>", " ", text)
        text = "".join(ch for ch in text if ch >= " " and ord(ch) != 127)
        text = " ".join(text.split())
        if not text:
            raise HomeAssistantError("Provide a non-empty announcement.")
        if len(text) > 500:
            raise HomeAssistantError("Alexa announcements are limited to 500 characters.")
        self._request(
            "/api/services/notify/send_message",
            method="POST",
            payload={"entity_id": entity_id, "message": text},
        )
        return {
            "accepted": True,
            "verified": False,
            "entity_id": entity_id,
            "message": text,
            "verification_error": "Home Assistant accepted the announcement, but Alexa does not expose a reliable confirmation that the audio was heard.",
        }

    def get_state(self, entity_id: str) -> dict:
        entity_id = str(entity_id or "").strip()
        if not _ENTITY_RE.fullmatch(entity_id):
            raise HomeAssistantError("Provide one valid entity_id.")
        row = self._request("/api/states/" + urllib.parse.quote(entity_id, safe=""))
        if not isinstance(row, dict):
            raise HomeAssistantError("Home Assistant returned an unexpected entity state.")
        attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
        return {"entity_id": entity_id, "state": str(row.get("state") or ""),
                "name": str(attrs.get("friendly_name") or entity_id),
                "attributes": {k: v for k, v in attrs.items()
                               if k in {"temperature", "current_temperature", "unit_of_measurement",
                                        "brightness", "volume_level", "percentage",
                                        "hvac_mode", "hvac_modes", "hvac_action",
                                        "fan_mode", "fan_modes", "swing_mode", "swing_modes",
                                        "preset_mode", "preset_modes", "min_temp", "max_temp",
                                        "target_temp_step", "target_temp_high", "target_temp_low",
                                        "battery_level"}},
                "last_changed": str(row.get("last_changed") or "")}

    def call_service(self, domain: str, service: str, entity_id: str,
                     data: dict | None = None):
        payload = _validate_service(domain, service, entity_id, data)
        return self._request(
            f"/api/services/{domain}/{service}", method="POST", payload=payload
        )

    def call_service_verified(self, domain: str, service: str, entity_id: str,
                              data: dict | None = None, *,
                              verify_timeout: float = 4.0,
                              poll_interval: float = 0.35) -> dict:
        """Call one allow-listed service, then verify its reported entity state.

        The service response proves only that Home Assistant accepted the call.
        This method reports verified=True only after /api/states reflects the
        expected state or attribute. Unverifiable services return an explicit
        accepted-but-unverified result.
        """
        domain = str(domain or "").strip().lower()
        service = str(service or "").strip().lower()
        payload = _validate_service(domain, service, entity_id, data)
        entity_id = payload["entity_id"]
        clean_data = {key: value for key, value in payload.items() if key != "entity_id"}
        before = None
        if domain == "climate":
            before = self.get_state(entity_id)
            attrs_before = before.get("attributes") or {}
            option_fields = {
                "hvac_mode": "hvac_modes",
                "fan_mode": "fan_modes",
                "swing_mode": "swing_modes",
                "preset_mode": "preset_modes",
            }
            for requested_field, supported_field in option_fields.items():
                requested = clean_data.get(requested_field)
                if requested is None:
                    continue
                supported = attrs_before.get(supported_field)
                if not isinstance(supported, (list, tuple)) or not supported:
                    raise HomeAssistantError(f"The climate entity did not report supported {requested_field} values; refusing to guess.")
                matched_option = next(
                    (value for value in supported if str(value).casefold() == str(requested).casefold()),
                    None,
                )
                if matched_option is None:
                    choices = ", ".join(str(value) for value in supported[:12])
                    raise HomeAssistantError(f"Unsupported {requested_field} '{requested}'. The device reports: {choices}.")
                clean_data[requested_field] = str(matched_option)
            for temperature_key in ("temperature", "target_temp_high", "target_temp_low"):
                if temperature_key in clean_data:
                    value = float(clean_data[temperature_key])
                    minimum = attrs_before.get("min_temp")
                    maximum = attrs_before.get("max_temp")
                    if minimum is not None and value < float(minimum):
                        raise HomeAssistantError(f"{temperature_key} is below this device's minimum of {minimum}.")
                    if maximum is not None and value > float(maximum):
                        raise HomeAssistantError(f"{temperature_key} is above this device's maximum of {maximum}.")
        elif service == "toggle":
            try:
                before = self.get_state(entity_id)
            except HomeAssistantError:
                before = None

        self.call_service(domain, service, entity_id, clean_data)

        expectations = []
        if service in {"turn_on", "turn_off", "toggle"} and domain in {"light", "switch", "fan"}:
            if service == "turn_on":
                expected_state = "on"
            elif service == "turn_off":
                expected_state = "off"
            elif before and str(before.get("state", "")).lower() in {"on", "off"}:
                expected_state = "off" if str(before["state"]).lower() == "on" else "on"
            else:
                expected_state = None
            if expected_state:
                expectations.append(("state", expected_state, "text"))
        elif domain == "climate":
            if service == "set_temperature":
                for key in ("temperature", "target_temp_high", "target_temp_low"):
                    if key in clean_data:
                        expectations.append((key, clean_data[key], "number"))
                if clean_data.get("hvac_mode"):
                    expectations.append(("state", clean_data["hvac_mode"], "text"))
            elif service == "set_hvac_mode":
                expectations.append(("state", clean_data["hvac_mode"], "text"))
            elif service == "set_fan_mode":
                expectations.append(("fan_mode", clean_data["fan_mode"], "text"))
            elif service == "set_swing_mode":
                expectations.append(("swing_mode", clean_data["swing_mode"], "text"))
            elif service == "set_preset_mode":
                expectations.append(("preset_mode", clean_data["preset_mode"], "text"))
            elif service == "turn_off":
                expectations.append(("state", "off", "text"))
            elif service == "turn_on":
                expectations.append(("state", "off", "not_off"))
        elif domain == "fan" and service == "set_percentage":
            expectations.append(("percentage", clean_data["percentage"], "number"))
        elif domain == "media_player" and service in {"media_play", "media_pause"}:
            expectations.append(("state", "playing" if service == "media_play" else "paused", "text"))
        elif domain == "media_player" and service == "volume_set":
            expectations.append(("volume_level", clean_data["volume_level"], "number"))

        if not expectations:
            return {
                "accepted": True, "verified": False, "entity_id": entity_id,
                "service": f"{domain}.{service}", "state": None,
                "verification_error": (
                    "Home Assistant accepted the service, but this operation has no "
                    "reliable state field for automatic verification."
                ),
            }

        deadline = time.monotonic() + max(0.5, min(10.0, float(verify_timeout)))
        interval = max(0.1, min(1.0, float(poll_interval)))
        last_state = None
        last_error = ""
        while time.monotonic() < deadline:
            try:
                last_state = self.get_state(entity_id)
                attrs = last_state.get("attributes") or {}
                matched = True
                for key, expected, kind in expectations:
                    actual = last_state.get("state") if key == "state" else attrs.get(key)
                    if actual is None:
                        matched = False
                        break
                    if kind == "number":
                        try:
                            tolerance = 0.03 if key == "volume_level" else 0.5
                            matched = abs(float(actual) - float(expected)) <= tolerance
                        except (TypeError, ValueError):
                            matched = False
                    elif kind == "not_off":
                        matched = str(actual).strip().casefold() not in {"off", "unknown", "unavailable", ""}
                    else:
                        matched = str(actual).strip().casefold() == str(expected).strip().casefold()
                    if not matched:
                        break
                if matched:
                    return {
                        "accepted": True, "verified": True, "entity_id": entity_id,
                        "name": last_state.get("name"), "service": f"{domain}.{service}",
                        "state": last_state.get("state"), "attributes": attrs,
                        "expected": {key: expected for key, expected, _kind in expectations},
                    }
            except HomeAssistantError as exc:
                last_error = str(exc)
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(interval, remaining))

        return {
            "accepted": True, "verified": False, "entity_id": entity_id,
            "name": (last_state or {}).get("name"),
            "service": f"{domain}.{service}",
            "state": (last_state or {}).get("state"),
            "attributes": (last_state or {}).get("attributes") or {},
            "expected": {key: expected for key, expected, _kind in expectations},
            "verification_error": last_error or "Home Assistant accepted the service, but the entity did not report the expected state before the verification timeout.",
        }
