"""Read-only CalDAV calendar lookup for Mission Commander."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from core.intelligence.caldav_calendar import CalDAVCalendarClient, CalDAVCalendarError


def calendar(parameters: dict, player=None) -> str:
    args = dict(parameters or {})
    action = str(args.get("action") or "status").strip().lower()
    try:
        client = CalDAVCalendarClient()
        if action == "status":
            return json.dumps(client.status(), ensure_ascii=False)
        if action == "events":
            now = datetime.now().astimezone()
            start = str(args.get("start") or now.isoformat())
            end = str(args.get("end") or (now + timedelta(days=7)).isoformat())
            events = client.list_events(start, end, args.get("limit") or 50)
            return json.dumps({
                "provider": "CalDAV",
                "start": start,
                "end": end,
                "count": len(events),
                "events": events,
            }, ensure_ascii=False)
        return "Invalid action. Use status or events."
    except (CalDAVCalendarError, TypeError, ValueError) as exc:
        return f"Calendar lookup failed: {exc}"


TOOL = {
    "name": "calendar",
    "description": (
        "Read the user's external CalDAV calendar. status checks configuration; "
        "events lists read-only VEVENT appointments in an ISO date/datetime range, "
        "defaulting to now through the next 7 days. Each event returns summary, start, "
        "end, all-day flag, location and status. This tool never creates, edits or "
        "deletes calendar items. Configure JARVIS_CALDAV_URL (the final calendar "
        "collection URL, not an account portal), JARVIS_CALDAV_USERNAME and "
        "JARVIS_CALDAV_PASSWORD in the JARVIS process environment."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "events"]},
            "start": {"type": "STRING", "description": "ISO-8601 start date/time; default now."},
            "end": {"type": "STRING", "description": "ISO-8601 end date/time; default 7 days from now."},
            "limit": {"type": "INTEGER", "description": "Maximum number of results, 1-100; default 50."},
        },
        "required": ["action"],
    },
    "handler": calendar,
    "tier": "core",
    "brief": "Read upcoming events from a configured CalDAV calendar.",
}
