"""A deliberately narrow Home Assistant REST adapter.

The token is read from the OS credential vault or process environment, never from project files or logs.
Only reversible, allow-listed home services are exposed. Locks, alarms, covers,
garage doors, arbitrary services and credential entities are not controllable.
"""
from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import ssl
import time
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request


_ENTITY_RE = re.compile(r"^[a-z_]+\.[a-zA-Z0-9_]+$")
_AREA_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_AREA_CONTROL_DOMAINS = frozenset({"light", "switch", "climate", "fan", "media_player"})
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
                 timeout: float = 6.0, opener=None, websocket_factory=None):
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
        self._websocket_factory = websocket_factory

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

    def health_check(self, *, stale_after_minutes: int | None = None,
                     limit: int = 500, now: datetime | None = None) -> dict:
        """Read supported HA entities and report unavailable or unhealthy states.

        Freshness checks are opt-in: event-driven sensors often update only
        when their value changes, so the default does not call an old reading
        stale. This method never invokes a Home Assistant service.
        """
        threshold = None
        if stale_after_minutes not in (None, "", 0, "0"):
            if isinstance(stale_after_minutes, bool) or (
                isinstance(stale_after_minutes, float)
                and (not math.isfinite(stale_after_minutes) or not stale_after_minutes.is_integer())
            ) or (
                isinstance(stale_after_minutes, str)
                and not stale_after_minutes.strip().isdigit()
            ):
                raise HomeAssistantError("stale_after_minutes must be a whole number from 5 to 10080.")
            try:
                threshold = int(stale_after_minutes)
            except (TypeError, ValueError, OverflowError):
                raise HomeAssistantError("stale_after_minutes must be a whole number from 5 to 10080.") from None
            if not 5 <= threshold <= 10080:
                raise HomeAssistantError("stale_after_minutes must be between 5 and 10080.")

        checked_at = now or datetime.now(timezone.utc)
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=timezone.utc)
        checked_at = checked_at.astimezone(timezone.utc)

        empty_counts = {
            "total": 0,
            "healthy": 0,
            "unavailable": 0,
            "unknown": 0,
            "invalid_sensor": 0,
            "stale_sensor": 0,
            "timestamp_missing": 0,
            "affected_entities": 0,
            "inventory_truncated": 0,
        }
        try:
            raw_rows = self._request("/api/states")
        except HomeAssistantError:
            return {
                "connected": False,
                "status": "disconnected",
                "checked_at": checked_at.isoformat(),
                "stale_after_minutes": threshold,
                "issue_count": 1,
                "summary": "Home Assistant could not complete the authenticated health-check request.",
                "counts": dict(empty_counts),
                "by_domain": {},
                "issues": [{
                    "category": "connection",
                    "severity": "critical",
                    "name": "Home Assistant connection",
                    "message": "Home Assistant could not complete the authenticated state request.",
                }],
                "truncated": False,
            }
        if not isinstance(raw_rows, list):
            raise HomeAssistantError("Home Assistant returned an unexpected state list.")

        maximum = max(1, min(1000, int(limit)))
        supported = []
        truncated = False
        for row in raw_rows:
            if not isinstance(row, dict):
                continue
            entity_id = str(row.get("entity_id") or "")
            domain = entity_id.partition(".")[0]
            if domain not in SUPPORTED_ENTITY_DOMAINS or not _ENTITY_RE.fullmatch(entity_id):
                continue
            if len(supported) >= maximum:
                truncated = True
                break
            supported.append(row)

        counts = dict(empty_counts)
        counts["total"] = len(supported)
        counts["inventory_truncated"] = int(truncated)
        per_domain = {}
        issues = []
        affected = set()
        for row in supported:
            entity_id = str(row.get("entity_id") or "")
            domain = entity_id.partition(".")[0]
            state = str(row.get("state") or "").strip()
            normalized_state = state.casefold()
            attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
            name = " ".join(str(attrs.get("friendly_name") or entity_id).split())[:120]
            device_class = str(attrs.get("device_class") or "")[:64]
            unit = str(attrs.get("unit_of_measurement") or "")[:32]
            domain_counts = per_domain.setdefault(domain, {
                "total": 0, "healthy": 0, "unavailable": 0, "unknown": 0,
                "invalid_sensor": 0, "stale_sensor": 0, "timestamp_missing": 0,
            })
            domain_counts["total"] += 1
            entity_categories = []

            if normalized_state == "unavailable":
                entity_categories.append((
                    "unavailable", "critical",
                    "Home Assistant currently reports this entity as unavailable.",
                ))
            elif normalized_state in {"", "unknown"}:
                entity_categories.append((
                    "unknown", "warning",
                    "Home Assistant has no known state for this entity.",
                ))
            else:
                state_class = str(attrs.get("state_class") or "").casefold()
                if domain == "sensor" and state_class in {"measurement", "total", "total_increasing"}:
                    try:
                        numeric_state = float(state)
                        if not math.isfinite(numeric_state):
                            raise ValueError("non-finite")
                    except (TypeError, ValueError, OverflowError):
                        entity_categories.append((
                            "invalid_sensor", "warning",
                            "This numeric sensor does not currently expose a finite numeric reading.",
                        ))

                if threshold is not None and domain in {"sensor", "binary_sensor"}:
                    raw_updated = str(row.get("last_updated") or "").strip()
                    try:
                        updated = datetime.fromisoformat(raw_updated.replace("Z", "+00:00"))
                        if updated.tzinfo is None:
                            updated = updated.replace(tzinfo=timezone.utc)
                        age_minutes = max(
                            0.0, (checked_at - updated.astimezone(timezone.utc)).total_seconds() / 60.0
                        )
                    except (TypeError, ValueError, OverflowError):
                        age_minutes = None
                    if age_minutes is None:
                        entity_categories.append((
                            "timestamp_missing", "warning",
                            "The sensor has no usable last-updated timestamp, so freshness cannot be verified.",
                        ))
                    elif age_minutes >= threshold:
                        entity_categories.append((
                            "stale_sensor", "warning",
                            f"The latest sensor state is {int(age_minutes)} minutes old (threshold: {threshold} minutes).",
                        ))

            if entity_categories:
                affected.add(entity_id)
            else:
                counts["healthy"] += 1
                domain_counts["healthy"] += 1

            for category, severity, message in entity_categories:
                counts[category] += 1
                domain_counts[category] += 1
                issues.append({
                    "entity_id": entity_id,
                    "name": name,
                    "domain": domain,
                    "state": state[:120],
                    "category": category,
                    "severity": severity,
                    "message": message[:220],
                    "device_class": device_class,
                    "unit": unit,
                    "last_updated": str(row.get("last_updated") or "")[:40],
                })

        counts["affected_entities"] = len(affected)
        if truncated:
            issues.append({
                "category": "inventory_truncated",
                "severity": "info",
                "name": "Health-check inventory limit",
                "message": f"Only the first {maximum} supported entities were checked. Increase the limit to inspect the full inventory.",
            })

        issue_count = sum(counts[key] for key in (
            "unavailable", "unknown", "invalid_sensor", "stale_sensor", "timestamp_missing",
        )) + int(truncated)
        if not supported:
            status = "no_devices"
            summary = "Home Assistant is connected, but no supported device entities were found."
        elif issue_count:
            status = "attention"
            parts = [f"{len(supported)} supported entities checked"]
            for key, label in (
                ("unavailable", "unavailable"),
                ("unknown", "unknown"),
                ("invalid_sensor", "invalid sensor readings"),
                ("stale_sensor", "stale sensors"),
                ("timestamp_missing", "sensors with unknown freshness"),
            ):
                if counts[key]:
                    parts.append(f"{counts[key]} {label}")
            if truncated:
                parts.append("inventory truncated")
            summary = "; ".join(parts) + "."
        else:
            status = "healthy"
            summary = f"All {len(supported)} supported Home Assistant entities passed the selected checks."

        severity_order = {"critical": 0, "warning": 1, "info": 2}
        issues.sort(key=lambda item: (
            severity_order.get(item.get("severity"), 3),
            str(item.get("domain") or ""),
            str(item.get("entity_id") or item.get("name") or ""),
        ))
        return {
            "connected": True,
            "status": status,
            "checked_at": checked_at.isoformat(),
            "stale_after_minutes": threshold,
            "issue_count": issue_count,
            "summary": summary,
            "counts": counts,
            "by_domain": per_domain,
            "issues": issues[:100],
            "truncated": truncated,
        }

    def _websocket_command(self, command: dict):
        """Run one authenticated Home Assistant WebSocket command and close cleanly."""
        if not self.configured:
            raise HomeAssistantError("Home Assistant is not configured.")
        parsed = urllib.parse.urlsplit(self.base_url)
        scheme = "wss" if parsed.scheme == "https" else "ws"
        path = parsed.path.rstrip("/") + "/api/websocket"
        ws_url = urllib.parse.urlunsplit((scheme, parsed.netloc, path, "", ""))
        connection = None
        try:
            factory = self._websocket_factory
            if factory is None:
                try:
                    import websocket
                except ImportError:
                    raise HomeAssistantError(
                        "Home Assistant room discovery needs the websocket-client dependency. Reinstall JARVIS dependencies."
                    ) from None
                factory = websocket.create_connection
            kwargs = {"timeout": self.timeout}
            if scheme == "wss":
                kwargs["sslopt"] = {"context": ssl.create_default_context()}
            connection = factory(ws_url, **kwargs)

            required = json.loads(connection.recv())
            if required.get("type") != "auth_required":
                raise HomeAssistantError("Home Assistant WebSocket did not request authentication.")
            connection.send(json.dumps({
                "type": "auth", "access_token": self.token,
            }))
            auth = json.loads(connection.recv())
            if auth.get("type") != "auth_ok":
                raise HomeAssistantError("Home Assistant rejected WebSocket authentication.")

            message = dict(command)
            message["id"] = 1
            connection.send(json.dumps(message))
            response = json.loads(connection.recv())
            if response.get("id") != 1 or response.get("type") != "result":
                raise HomeAssistantError("Home Assistant returned an unexpected WebSocket response.")
            if response.get("success") is not True:
                error = response.get("error") if isinstance(response.get("error"), dict) else {}
                detail = str(error.get("message") or error.get("code") or "request rejected")
                raise HomeAssistantError("Home Assistant WebSocket request failed: " + detail[:180])
            return response.get("result")
        except HomeAssistantError:
            raise
        except Exception as exc:
            raise HomeAssistantError(
                f"Home Assistant WebSocket request failed: {type(exc).__name__}: {str(exc)[:150]}"
            ) from None
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

    def list_areas(self, limit: int = 100) -> list[dict]:
        """Read Home Assistant areas without changing its registry."""
        rows = self._websocket_command({"type": "config/area_registry/list"})
        if not isinstance(rows, list):
            raise HomeAssistantError("Home Assistant returned an unexpected area registry.")
        out = []
        seen = set()
        max_items = max(1, min(200, int(limit)))
        for row in rows:
            if not isinstance(row, dict):
                continue
            area_id = str(row.get("area_id") or row.get("id") or "").strip()
            name = " ".join(str(row.get("name") or "").split())
            if not _AREA_ID_RE.fullmatch(area_id) or not name or area_id in seen:
                continue
            if len(out) >= max_items:
                raise HomeAssistantError(
                    f"Home Assistant has more than {max_items} rooms; narrow the discovery request."
                )
            seen.add(area_id)
            out.append({
                "area_id": area_id,
                "name": name[:100],
                "floor_id": str(row.get("floor_id") or "")[:64],
            })
        return out

    def list_floors(self, limit: int = 100) -> list[dict]:
        """Read Home Assistant floors without changing its registry."""
        rows = self._websocket_command({"type": "config/floor_registry/list"})
        if not isinstance(rows, list):
            raise HomeAssistantError("Home Assistant returned an unexpected floor registry.")
        out = []
        seen = set()
        max_items = max(1, min(100, int(limit)))
        for row in rows:
            if not isinstance(row, dict):
                continue
            floor_id = str(row.get("floor_id") or row.get("id") or "").strip()
            name = " ".join(str(row.get("name") or "").split())
            if not _AREA_ID_RE.fullmatch(floor_id) or not name or floor_id in seen:
                continue
            if len(out) >= max_items:
                raise HomeAssistantError(
                    f"Home Assistant has more than {max_items} floors; narrow the discovery request."
                )
            seen.add(floor_id)
            level = row.get("level")
            out.append({
                "floor_id": floor_id,
                "name": name[:100],
                "level": level if isinstance(level, int) else None,
            })
        return out

    def list_area_entities(self, area_id: str, limit: int = 100) -> list[dict]:
        """Resolve an area to live, supported entities; never changes devices."""
        area_id = str(area_id or "").strip()
        areas = self.list_areas(limit=200)
        area = next((row for row in areas if row["area_id"] == area_id), None)
        if area is None:
            raise HomeAssistantError("Choose a room discovered from the configured Home Assistant instance.")
        expanded = self._websocket_command({
            "type": "extract_from_target",
            "target": {"area_id": [area_id]},
            "expand_group": True,
        })
        if not isinstance(expanded, dict):
            raise HomeAssistantError("Home Assistant returned an unexpected room expansion.")
        if area_id in (expanded.get("missing_areas") or []):
            raise HomeAssistantError("The selected Home Assistant room no longer exists.")
        ids = expanded.get("referenced_entities")
        if not isinstance(ids, list):
            raise HomeAssistantError("Home Assistant did not return the room's entity list.")
        selected = {str(item) for item in ids if isinstance(item, str) and _ENTITY_RE.fullmatch(item)}
        if not selected:
            return []
        states = self._request("/api/states")
        if not isinstance(states, list):
            raise HomeAssistantError("Home Assistant returned an unexpected state list.")
        out = []
        max_items = max(1, min(200, int(limit)))
        for row in states:
            if not isinstance(row, dict):
                continue
            entity_id = str(row.get("entity_id") or "")
            domain = entity_id.partition(".")[0]
            if entity_id not in selected or domain not in SUPPORTED_ENTITY_DOMAINS:
                continue
            if len(out) >= max_items:
                raise HomeAssistantError(
                    f"This room has more than {max_items} supported entities; narrow the room before continuing."
                )
            attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
            out.append({
                "entity_id": entity_id,
                "domain": domain,
                "name": str(attrs.get("friendly_name") or entity_id)[:120],
                "state": str(row.get("state") or "unknown")[:120],
                "area_name": area["name"],
                "controllable": domain in _AREA_CONTROL_DOMAINS,
            })
        return out

    def list_floor_entities(self, floor_id: str, limit: int = 100) -> list[dict]:
        """Resolve a floor to live, supported entities; never changes devices."""
        floor_id = str(floor_id or "").strip()
        floors = self.list_floors(limit=100)
        floor = next((row for row in floors if row["floor_id"] == floor_id), None)
        if floor is None:
            raise HomeAssistantError("Choose a floor discovered from the configured Home Assistant instance.")
        expanded = self._websocket_command({
            "type": "extract_from_target",
            "target": {"floor_id": [floor_id]},
            "expand_group": True,
        })
        if not isinstance(expanded, dict):
            raise HomeAssistantError("Home Assistant returned an unexpected floor expansion.")
        if floor_id in (expanded.get("missing_floors") or []):
            raise HomeAssistantError("The selected Home Assistant floor no longer exists.")
        ids = expanded.get("referenced_entities")
        if not isinstance(ids, list):
            raise HomeAssistantError("Home Assistant did not return the floor's entity list.")
        selected = {str(item) for item in ids if isinstance(item, str) and _ENTITY_RE.fullmatch(item)}
        if not selected:
            return []
        states = self._request("/api/states")
        if not isinstance(states, list):
            raise HomeAssistantError("Home Assistant returned an unexpected state list.")
        out = []
        max_items = max(1, min(200, int(limit)))
        for row in states:
            if not isinstance(row, dict):
                continue
            entity_id = str(row.get("entity_id") or "")
            domain = entity_id.partition(".")[0]
            if entity_id not in selected or domain not in SUPPORTED_ENTITY_DOMAINS:
                continue
            if len(out) >= max_items:
                raise HomeAssistantError(
                    f"This floor has more than {max_items} supported entities; narrow the floor before continuing."
                )
            attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
            out.append({
                "entity_id": entity_id,
                "domain": domain,
                "name": str(attrs.get("friendly_name") or entity_id)[:120],
                "state": str(row.get("state") or "unknown")[:120],
                "floor_name": floor["name"],
                "controllable": domain in _AREA_CONTROL_DOMAINS,
            })
        return out

    def _control_scope(self, scope_type: str, scope_id: str, domain: str,
                       service: str, data: dict | None = None, *,
                       max_entities: int = 30,
                       expected_entities: list[str] | None = None) -> dict:
        """Apply one allow-listed service to a domain in a room or floor."""
        scope_type = str(scope_type or "").strip().lower()
        if scope_type not in {"area", "floor"}:
            raise HomeAssistantError("Unsupported Home Assistant group scope.")
        scope_id = str(scope_id or "").strip()
        domain = str(domain or "").strip().lower()
        service = str(service or "").strip().lower()
        scope_label = "room" if scope_type == "area" else "floor"
        id_key = "area_id" if scope_type == "area" else "floor_id"
        name_key = "area_name" if scope_type == "area" else "floor_name"
        list_entities = self.list_area_entities if scope_type == "area" else self.list_floor_entities
        if domain not in _AREA_CONTROL_DOMAINS:
            raise HomeAssistantError("JARVIS group control is limited to lights, switches, climate, fans and media players.")
        if service not in _SERVICES.get(domain, {}):
            raise HomeAssistantError("That service is not enabled for group control.")
        validated = _validate_service(
            domain, service, f"{domain}.jarvis_group_preflight",
            data if isinstance(data, dict) else {},
        )
        clean_data = {key: value for key, value in validated.items() if key != "entity_id"}
        rows = list_entities(scope_id, limit=200)
        targets = [
            row["entity_id"] for row in rows
            if row.get("controllable") and row.get("domain") == domain
        ]
        if not targets:
            raise HomeAssistantError(f"No controllable {domain} entities were found on that {scope_label}.")
        if expected_entities is not None:
            expected = sorted({
                str(item) for item in expected_entities
                if isinstance(item, str) and _ENTITY_RE.fullmatch(item)
            })
            if sorted(targets) != expected:
                raise HomeAssistantError(
                    f"The {scope_label}'s device list changed after confirmation was requested. Nothing was executed; review the {scope_label} again."
                )
        cap = max(1, min(30, int(max_entities)))
        if len(targets) > cap:
            raise HomeAssistantError(
                f"This {scope_label} contains {len(targets)} matching devices, above the {cap}-device safety limit. Narrow the request."
            )

        # Validate climate capabilities for every target before the first
        # physical command. A group request must not change only the devices
        # that happen to support a mode while silently skipping the rest.
        if domain == "climate":
            option_fields = {
                "hvac_mode": "hvac_modes",
                "fan_mode": "fan_modes",
                "swing_mode": "swing_modes",
                "preset_mode": "preset_modes",
            }
            for entity_id in targets:
                state = self.get_state(entity_id)
                attrs = state.get("attributes") or {}
                for requested_field, supported_field in option_fields.items():
                    requested = clean_data.get(requested_field)
                    if requested is None:
                        continue
                    supported = attrs.get(supported_field)
                    if not isinstance(supported, (list, tuple)) or not any(
                        str(value).casefold() == str(requested).casefold()
                        for value in supported
                    ):
                        choices = ", ".join(str(value) for value in supported[:12]) if isinstance(supported, (list, tuple)) else "not reported"
                        raise HomeAssistantError(
                            f"{entity_id} does not support {requested_field} '{requested}'. Supported values: {choices}."
                        )
                for key in ("temperature", "target_temp_high", "target_temp_low"):
                    if key not in clean_data:
                        continue
                    value = float(clean_data[key])
                    minimum = attrs.get("min_temp")
                    maximum = attrs.get("max_temp")
                    if minimum is not None and value < float(minimum):
                        raise HomeAssistantError(f"{entity_id} has a minimum of {minimum}; {key} is too low.")
                    if maximum is not None and value > float(maximum):
                        raise HomeAssistantError(f"{entity_id} has a maximum of {maximum}; {key} is too high.")

        results = []
        for entity_id in targets:
            try:
                result = self.call_service_verified(
                    domain, service, entity_id, clean_data,
                )
                results.append({
                    "entity_id": entity_id,
                    "accepted": bool(result.get("accepted")),
                    "verified": bool(result.get("verified")),
                    "state": result.get("state"),
                    "expected": result.get("expected") or {},
                    "error": str(result.get("verification_error") or "")[:180],
                })
            except (HomeAssistantError, TypeError, ValueError) as exc:
                results.append({
                    "entity_id": entity_id,
                    "accepted": False,
                    "verified": False,
                    "state": None,
                    "expected": {},
                    "error": str(exc)[:180],
                })
        accepted = any(row["accepted"] for row in results)
        verified = bool(results) and all(row["verified"] for row in results)
        return {
            "accepted": accepted,
            "verified": verified,
            id_key: scope_id,
            name_key: rows[0].get(name_key) if rows else scope_id,
            "domain": domain,
            "service": service,
            "target_count": len(targets),
            "results": results,
            "verification_error": "" if verified else
                f"The request was not confirmed for every device on the {scope_label}; inspect the per-device results.",
        }

    def control_area(self, area_id: str, domain: str, service: str,
                     data: dict | None = None, *, max_entities: int = 30,
                     expected_entities: list[str] | None = None) -> dict:
        """Apply one allow-listed service to one domain in a discovered room."""
        return self._control_scope(
            "area", area_id, domain, service, data,
            max_entities=max_entities, expected_entities=expected_entities,
        )

    def control_floor(self, floor_id: str, domain: str, service: str,
                      data: dict | None = None, *, max_entities: int = 30,
                      expected_entities: list[str] | None = None) -> dict:
        """Apply one allow-listed service to one domain on a discovered floor."""
        return self._control_scope(
            "floor", floor_id, domain, service, data,
            max_entities=max_entities, expected_entities=expected_entities,
        )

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
