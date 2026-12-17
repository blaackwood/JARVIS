"""Home Assistant device read/control action with a narrow service allow-list."""
from __future__ import annotations

import json

from core import outcome
from core.intelligence.home_assistant import HomeAssistantClient, HomeAssistantError


def home_assistant(parameters: dict, player=None) -> str:
    args = dict(parameters or {})
    action = str(args.get("action") or "status").strip().lower()
    try:
        client = HomeAssistantClient()
        if action == "status":
            return str(client.status())
        if action == "discover":
            rows = client.list_supported_entities(
                limit=max(1, min(500, int(args.get("limit") or 100))),
            )
            return outcome.untrusted("home-assistant-discovery", json.dumps(rows, ensure_ascii=False))
        if action == "list":
            rows = client.list_states(
                domain=str(args.get("domain") or ""),
                limit=max(1, min(100, int(args.get("limit") or 50))),
            )
            return outcome.untrusted("home-assistant-entities", json.dumps(rows, ensure_ascii=False))
        if action == "areas":
            rows = client.list_areas(limit=max(1, min(200, int(args.get("limit") or 100))))
            return outcome.untrusted("home-assistant-areas", json.dumps(rows, ensure_ascii=False))
        if action == "area_entities":
            rows = client.list_area_entities(
                area_id=str(args.get("area_id") or ""),
                limit=max(1, min(200, int(args.get("limit") or 100))),
            )
            return outcome.untrusted("home-assistant-area-entities", json.dumps(rows, ensure_ascii=False))
        if action == "floors":
            rows = client.list_floors(limit=max(1, min(100, int(args.get("limit") or 50))))
            return outcome.untrusted("home-assistant-floors", json.dumps(rows, ensure_ascii=False))
        if action == "health":
            report = client.health_check(
                stale_after_minutes=args.get("stale_after_minutes"),
                limit=max(1, min(1000, int(args.get("limit") or 500))),
            )
            return outcome.untrusted(
                "home-assistant-ecosystem-health",
                json.dumps(report, ensure_ascii=False),
            )
        if action == "floor_entities":
            rows = client.list_floor_entities(
                floor_id=str(args.get("floor_id") or ""),
                limit=max(1, min(200, int(args.get("limit") or 100))),
            )
            return outcome.untrusted("home-assistant-floor-entities", json.dumps(rows, ensure_ascii=False))
        if action in {"area_control", "floor_control"}:
            is_floor = action == "floor_control"
            scope_type = "floor" if is_floor else "area"
            scope_id = str((args.get("floor_id") if is_floor else args.get("area_id")) or "")
            expected_key = "_jarvis_floor_expected_entities" if is_floor else "_jarvis_area_expected_entities"
            control = client.control_floor if is_floor else client.control_area
            result = control(
                scope_id,
                domain=str(args.get("domain") or ""),
                service=str(args.get("service") or ""),
                data=args.get("data") if isinstance(args.get("data"), dict) else {},
                expected_entities=(
                    args.get(expected_key) if isinstance(args.get(expected_key), list) else None
                ),
            )
            observation = outcome.untrusted(
                f"home-assistant-{scope_type}-control-results",
                json.dumps(result.get("results") or [], ensure_ascii=False),
            )
            facts = {
                "accepted": bool(result.get("accepted")),
                "verified": bool(result.get("verified")),
                f"{scope_type}_id": result.get(f"{scope_type}_id"),
                f"{scope_type}_name": result.get(f"{scope_type}_name"),
                "domain": result.get("domain"),
                "service": result.get("service"),
                "target_count": result.get("target_count"),
                "device_results": observation,
            }
            action_name = "home_assistant_floor" if is_floor else "home_assistant_area"
            if result.get("verified"):
                return outcome.done(action_name, **facts)
            label = "floor" if is_floor else "room"
            return outcome.unverified(
                action_name,
                str(result.get("verification_error") or f"The {label} command was not confirmed for every device."),
                **facts,
            )
        if action == "alexa_targets":
            rows = client.list_alexa_targets(
                limit=max(1, min(100, int(args.get("limit") or 50))),
            )
            return outcome.untrusted("alexa-speak-targets", json.dumps(rows, ensure_ascii=False))
        if action == "announce":
            result = client.announce_alexa(
                entity_id=str(args.get("entity_id") or ""),
                message=str(args.get("message") or ""),
            )
            facts = {
                "accepted": bool(result.get("accepted")),
                "verified": False,
                "entity_id": result.get("entity_id"),
                "message": outcome.untrusted("alexa-announcement-text", str(result.get("message") or "")),
            }
            return outcome.unverified(
                "alexa_announcement",
                str(result.get("verification_error") or "Home Assistant accepted the announcement; playback is not confirmed."),
                **facts,
            )
        if action == "get":
            row = client.get_state(str(args.get("entity_id") or ""))
            return outcome.untrusted("home-assistant-entity-state", json.dumps(row, ensure_ascii=False))
        if action == "call":
            result = client.call_service_verified(
                domain=str(args.get("domain") or ""),
                service=str(args.get("service") or ""),
                entity_id=str(args.get("entity_id") or ""),
                data=args.get("data") if isinstance(args.get("data"), dict) else {},
            )
            observation = outcome.untrusted(
                "home-assistant-device-state",
                json.dumps({
                    "name": result.get("name"),
                    "state": result.get("state"),
                    "attributes": result.get("attributes") or {},
                }, ensure_ascii=False),
            )
            facts = {
                "accepted": bool(result.get("accepted")),
                "verified": bool(result.get("verified")),
                "entity_id": result.get("entity_id"),
                "service": result.get("service"),
                "expected": result.get("expected"),
                "observed_state": observation,
            }
            if result.get("verified"):
                return outcome.done("home_assistant", **facts)
            return outcome.unverified(
                "home_assistant",
                str(result.get("verification_error") or "Home Assistant accepted the service, but the device state could not be confirmed."),
                **facts,
            )
        return "Invalid action. Use status, discover, list, get, call, areas, area_entities, area_control, floors, floor_entities, floor_control, health, alexa_targets or announce."
    except (HomeAssistantError, TypeError, ValueError) as exc:
        return f"Home Assistant action failed: {exc}"


TOOL = {
    "name": "home_assistant",
    "description": (
        "Connect to the user's configured Home Assistant instance using the IoT workspace settings or legacy environment overrides. "
        "action=status checks setup; discover lists supported device entities; list shows states; get reads one entity. "
        "action=areas and action=floors list Home Assistant locations read-only; action=area_entities and action=floor_entities list supported live entities assigned to a room or floor. action=health reads entity states and reports unavailable, unknown, invalid numeric and optionally stale sensor readings without sending commands. "
        "action=area_control and action=floor_control apply one allow-listed service to one domain in a discovered room or floor, with a 30-device limit and per-device verification. "
        "Group controls are limited to lights, switches, climate devices, fans and media players; locks, alarms, covers, garage doors and other "
        "safety-sensitive domains are excluded. For climate devices, JARVIS supports target temperature, HVAC mode, fan mode, swing mode, presets, "
        "and on/off where the entity reports those capabilities; it validates requested modes against that device's own supported options and "
        "temperature limits. Physical-device and room/floor actions require per-action HUD confirmation and report done only after state feedback matches. "
        "action=alexa_targets lists discovered Alexa Speak/Announce notification entities. action=announce sends sanitized plain text to one of those "
        "targets after confirmation; delivery is reported unverified because audio playback cannot be confirmed. "
        "Alexa Devices must first be configured in Home Assistant. Credentials may come from the JARVIS IoT workspace or legacy environment overrides."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "discover", "list", "get", "call", "areas", "area_entities", "area_control", "floors", "floor_entities", "floor_control", "health", "alexa_targets", "announce"]},
            "domain": {"type": "STRING"},
            "area_id": {"type": "STRING"},
            "area_name": {"type": "STRING"},
            "floor_id": {"type": "STRING"},
            "floor_name": {"type": "STRING"},
            "entity_id": {"type": "STRING"},
            "service": {"type": "STRING"},
            "limit": {"type": "INTEGER"},
            "stale_after_minutes": {"type": "INTEGER", "description": "Optional sensor freshness threshold for action=health; 5 to 10080 minutes. Omit to avoid assuming that event-driven sensors are stale."},
            "message": {"type": "STRING"},
            "data": {"type": "OBJECT", "properties": {
                "brightness_pct": {"type": "NUMBER"},
                "color_temp_kelvin": {"type": "INTEGER"},
                "transition": {"type": "NUMBER"},
                "temperature": {"type": "NUMBER"},
                "target_temp_high": {"type": "NUMBER"},
                "target_temp_low": {"type": "NUMBER"},
                "hvac_mode": {"type": "STRING"},
                "fan_mode": {"type": "STRING"},
                "swing_mode": {"type": "STRING"},
                "preset_mode": {"type": "STRING"},
                "volume_level": {"type": "NUMBER"},
                "percentage": {"type": "INTEGER"},
            }},
        },
        "required": ["action"],
    },
    "handler": home_assistant,
    "tier": "core",
    "brief": "Read Home Assistant devices, rooms, floors and ecosystem health; control allow-listed devices individually or by room/floor after exact-target confirmation; announce through discovered Alexa speakers.",
}
