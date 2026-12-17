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
        return "Invalid action. Use status, discover, list, get or call."
    except (HomeAssistantError, TypeError, ValueError) as exc:
        return f"Home Assistant action failed: {exc}"


TOOL = {
    "name": "home_assistant",
    "description": (
        "Connect to the user's configured Home Assistant instance using the IoT workspace settings or legacy environment overrides. "
        "action=status checks setup; discover lists supported device entities read-only for the assistant to identify; "
        "use a discovered entity_id with get to read its current state or call to request an allow-listed service; "
        "list shows entities, optionally filtered by domain; "
        "call controls only allow-listed reversible services on lights, switches, climate, "
        "media players and fans. Switch, climate and fan service calls require a per-action "
        "JARVIS HUD confirmation. After a call, JARVIS polls the entity state and reports done only when the expected state is observed; services without a reliable state field are reported unverified. Locks, alarms, covers, garage doors and arbitrary services "
        "are not exposed. Credentials may come from the JARVIS IoT workspace or legacy environment overrides."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "discover", "list", "get", "call"]},
            "domain": {"type": "STRING"},
            "entity_id": {"type": "STRING"},
            "service": {"type": "STRING"},
            "limit": {"type": "INTEGER"},
            "data": {"type": "OBJECT", "properties": {
                "brightness_pct": {"type": "NUMBER"},
                "color_temp_kelvin": {"type": "INTEGER"},
                "transition": {"type": "NUMBER"},
                "temperature": {"type": "NUMBER"},
                "hvac_mode": {"type": "STRING"},
                "volume_level": {"type": "NUMBER"},
                "percentage": {"type": "INTEGER"},
            }},
        },
        "required": ["action"],
    },
    "handler": home_assistant,
    "tier": "core",
    "brief": "Read Home Assistant state and control only allow-listed lights, switches, climate, media and fan services.",
}
