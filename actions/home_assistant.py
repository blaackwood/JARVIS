"""Home Assistant device read/control action with a narrow service allow-list."""
from __future__ import annotations

from core.intelligence.home_assistant import HomeAssistantClient, HomeAssistantError


def home_assistant(parameters: dict, player=None) -> str:
    args = dict(parameters or {})
    action = str(args.get("action") or "status").strip().lower()
    client = HomeAssistantClient()
    try:
        if action == "status":
            return str(client.status())
        if action == "list":
            rows = client.list_states(
                domain=str(args.get("domain") or ""),
                limit=max(1, min(100, int(args.get("limit") or 50))),
            )
            return str(rows) if rows else "No Home Assistant entities matched."
        if action == "get":
            return str(client.get_state(str(args.get("entity_id") or "")))
        if action == "call":
            result = client.call_service(
                domain=str(args.get("domain") or ""),
                service=str(args.get("service") or ""),
                entity_id=str(args.get("entity_id") or ""),
                data=args.get("data") if isinstance(args.get("data"), dict) else {},
            )
            return f"Home Assistant accepted the service request. Result: {str(result)[:1200]}"
        return "Invalid action. Use status, list, get or call."
    except (HomeAssistantError, TypeError, ValueError) as exc:
        return f"Home Assistant action failed: {exc}"


TOOL = {
    "name": "home_assistant",
    "description": (
        "Connect to the user's configured Home Assistant instance. action=status checks setup; "
        "list shows entities, optionally filtered by domain; get reads one entity state; "
        "call controls only allow-listed reversible services on lights, switches, climate, "
        "media players and fans. Switch, climate and fan service calls require a per-action "
        "JARVIS HUD confirmation. Locks, alarms, covers, garage doors and arbitrary services "
        "are not exposed. Requires JARVIS_HOME_ASSISTANT_URL and JARVIS_HOME_ASSISTANT_TOKEN."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "list", "get", "call"]},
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
