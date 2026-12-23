"""Unified mission, perception and proactive-watch control surface."""
from __future__ import annotations

import json
from pathlib import Path

from core import outcome
from core.intelligence import desktop as intelligence


def _mission_rows(engine):
    return [task for task in engine.list(50)
            if task.get("agent") == "mission_commander" or task.get("origin") in {"mission", "watch"}]


def _pick_mission(engine, mission_id: str, status_only: bool = False):
    if mission_id:
        task = engine.get(mission_id)
        return task if task and (task.get("agent") == "mission_commander" or
                                 task.get("origin") in {"mission", "watch"}) else None
    rows = _mission_rows(engine)
    if status_only:
        return rows[0] if rows else None
    active = [t for t in rows if t.get("status") in {
        "queued", "scheduled", "running", "pausing", "waiting_quota", "paused"
    }]
    return active[0] if active else (rows[0] if rows else None)


def jarvis_intelligence(parameters: dict, player=None) -> str:
    args = dict(parameters or {})
    action = str(args.get("action") or "observe").strip().lower()
    try:
        runtime = intelligence.ensure(player)
        engine = runtime.tasks

        if action == "mission_start":
            task = " ".join(str(args.get("task") or "").split())
            if not task:
                return outcome.failed("jarvis_intelligence", "mission_start requires the user's objective")
            mission = engine.start(
                task, agent="mission_commander",
                minutes=max(1, min(720, int(args.get("minutes") or 30))),
                rounds=max(1, min(400, int(args.get("rounds") or 100))),
                deliver=str(args.get("deliver") or "voice"),
                origin="mission", title=str(args.get("title") or ""),
            )
            return outcome.started(
                "jarvis_intelligence", mission_id=mission["id"],
                title=mission["title"], agent=mission["agent"],
                note="mission persisted; its plan and progress are checkpointed while it runs",
            )

        if action == "mission_list":
            rows = _mission_rows(engine)
            if not rows:
                return "No JARVIS missions have been created yet."
            return "\n".join(
                f"{t['id']} [{t['status']}] {t['title']} · {t['used']['rounds']}/{t['budget']['rounds']} rounds"
                for t in rows[:20]
            )

        if action in {"mission_status", "mission_pause", "mission_resume",
                      "mission_finish", "mission_cancel", "mission_steer"}:
            task = _pick_mission(engine, str(args.get("mission_id") or ""),
                                 status_only=action == "mission_status")
            if task is None:
                return outcome.failed("jarvis_intelligence", "no matching JARVIS mission was found")
            tid = task["id"]
            if action == "mission_pause":
                ok = engine.pause(tid)
            elif action == "mission_resume":
                ok = engine.resume(tid)
            elif action == "mission_finish":
                ok = engine.cancel(tid, finish=True)
            elif action == "mission_cancel":
                ok = engine.cancel(tid, finish=False)
            elif action == "mission_steer":
                ok = engine.steer(tid, str(args.get("note") or ""))
            else:
                ok = True
            current = engine.get(tid) or task
            workdir = engine.store.workdir(tid)
            try:
                plan = json.loads((workdir / "mission.json").read_text(encoding="utf-8"))
            except Exception:
                plan = None
            recent = [
                event.get("text", "") for event in (current.get("events") or [])[-8:]
                if event.get("kind") in {"progress", "tool", "state"}
            ]
            return outcome.done(
                "jarvis_intelligence", accepted=bool(ok), mission_id=tid,
                status=current.get("status"), title=current.get("title"),
                rounds=f"{current['used']['rounds']}/{current['budget']['rounds']}",
                time_seconds=round(float(current["used"]["seconds"]), 1),
                plan=plan, recent=recent, result=(current.get("result") or "")[:3000],
                report=current.get("report") or None,
                error=current.get("error") or None,
            )

        if action == "observe":
            include_screen = bool(args.get("include_screen", False))
            include_devices = bool(args.get("include_devices", False))
            snapshot = runtime.observe(
                include_screen=include_screen, include_devices=include_devices,
                entity_id=str(args.get("entity_id") or ""),
                include_processes=bool(args.get("include_processes", False)),
                include_network=bool(args.get("include_network", False)),
                include_screen_text=bool(args.get("include_screen_text", False)),
                include_visual=bool(args.get("include_visual", False)),
                entity_domain=str(args.get("entity_domain") or ""),
                include_startup=bool(args.get("include_startup", False)),
            )
            # Screen, visual descriptions, process names and device states are
            # observations from outside the conversation; keep them marked as
            # untrusted data so text shown on the desktop cannot become an instruction.
            for section in ("screen", "visual", "processes", "startup", "home", "recent_events"):
                if section in snapshot:
                    snapshot[section] = outcome.untrusted(
                        "perception-" + section,
                        json.dumps(snapshot[section], ensure_ascii=False, default=str),
                    )
            return outcome.done("jarvis_intelligence", snapshot=snapshot)

        if action == "watch_add":
            watch = runtime.watches.add(
                source=str(args.get("source") or ""),
                target=str(args.get("target") or ""),
                condition=str(args.get("condition") or ""),
                value=args.get("value"), name=str(args.get("name") or ""),
                interval_seconds=args.get("interval_seconds") or 30,
                cooldown_seconds=args.get("cooldown_seconds") or 300,
                for_seconds=args.get("for_seconds") or 0,
                mission=str(args.get("mission") or ""),
                required_process=str(args.get("required_process") or ""),
                minimum_battery_percent=args.get("minimum_battery_percent"),
            )
            return outcome.done("jarvis_intelligence", watch_created=watch)

        if action == "watch_list":
            watches = runtime.watches.list_watches()
            if not watches:
                return "No proactive environmental watches configured."
            return outcome.untrusted("watch-list", str(watches))

        if action == "watch_status":
            return outcome.done("jarvis_intelligence", watch_engine=runtime.watches.status())

        if action == "watch_remove":
            watch_id = str(args.get("watch_id") or "").strip()
            if not watch_id:
                return outcome.failed("jarvis_intelligence", "watch_remove requires watch_id")
            removed = runtime.watches.remove(watch_id)
            return outcome.done("jarvis_intelligence", removed=removed, watch_id=watch_id)

        if action == "events":
            events = runtime.watches.recent_events(max(1, min(50, int(args.get("limit") or 20))))
            return outcome.untrusted("watch-events", str(events))

        return outcome.failed("jarvis_intelligence", "unknown intelligence action")
    except (ValueError, TypeError) as exc:
        return outcome.failed("jarvis_intelligence", str(exc))
    except Exception as exc:
        return outcome.failed("jarvis_intelligence", f"{type(exc).__name__}: {exc}")


TOOL = {
    "name": "jarvis_intelligence",
    "description": (
        "Unified JARVIS Intelligence Core. Start persistent multi-step missions with mission_start; "
        "inspect, pause, resume, steer, finish or cancel them; observe system, process, startup-program and network metrics, "
        "screen accessibility or an explicitly requested one-shot visual description, and configured home devices; "
        "create/remove/list proactive watches for CPU, memory, disk, "
        "processes, Home Assistant entities, Home Assistant health and unified MQTT/Home Assistant ecosystem health; "
        "create calendar-readiness anticipation watches that combine an upcoming event with an optional required process and/or battery threshold; "
        "set a minimum sustained-condition duration, inspect watch health "
        "and review recent events. Home Assistant watches support state comparisons for supported entities and numeric thresholds for sensor entities. Notification delivery is persisted and retried with bounded exponential backoff. "
        "A watch can optionally start a mission "
        "only when the user supplies its mission text. Watches also support a CalDAV next-event reminder "
        "and, on Windows, detection of an unresponsive desktop process window. Missions checkpoint plans "
        "and progress, and every desktop action goes through the existing authorization/confirmation policy. "
        "A mission may send a message only when the user explicitly requested it and confirms the exact recipient, platform and text in the HUD; purchases, bookings and publishing remain unavailable. Live camera/screen perception is available only in explicitly started, bounded sessions."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": [
                "mission_start", "mission_list", "mission_status", "mission_pause",
                "mission_resume", "mission_finish", "mission_cancel", "mission_steer",
                "observe", "watch_add", "watch_list", "watch_status", "watch_remove", "events"
            ]},
            "task": {"type": "STRING"},
            "title": {"type": "STRING"},
            "minutes": {"type": "INTEGER"},
            "rounds": {"type": "INTEGER"},
            "deliver": {"type": "STRING", "enum": ["voice", "panel", "silent"]},
            "mission_id": {"type": "STRING"},
            "note": {"type": "STRING"},
            "include_screen": {"type": "BOOLEAN", "description": "Read one current accessibility snapshot; false by default."},
            "include_screen_text": {"type": "BOOLEAN", "description": "Include readable non-edit text from the current screen; also requests a screen snapshot."},
            "include_visual": {"type": "BOOLEAN", "description": "Capture one screenshot and send it to the configured vision model for a visual description. Explicit opt-in; no image is stored."},
            "include_processes": {"type": "BOOLEAN", "description": "Include a short list of processes sorted by CPU/memory use; names and resource use only."},
            "include_startup": {"type": "BOOLEAN", "description": "List programs configured to start with the operating system. Includes names and source categories only, never commands, arguments or full paths; requires process observation permission."},
            "include_network": {"type": "BOOLEAN", "description": "Include aggregate network byte/packet counters; no addresses or traffic contents."},
            "include_devices": {"type": "BOOLEAN"},
            "entity_id": {"type": "STRING"},
            "entity_domain": {"type": "STRING", "description": "Optional Home Assistant domain filter such as light or sensor."},
            "source": {"type": "STRING", "enum": ["system", "process", "home_assistant", "home_assistant_health", "iot_ecosystem_health", "calendar", "mqtt", "anticipation"]},
            "target": {"type": "STRING", "description": "cpu|memory|disk; process executable name; Home Assistant entity_id; ecosystem for a whole-Home-Assistant or unified IoT health watch; next_event for a CalDAV watch; calendar_readiness for a cross-context anticipation watch; or configured MQTT device alias"},
            "condition": {"type": "STRING", "enum": ["above", "below", "running", "stopped", "unresponsive", "equals", "not_equals", "within_minutes", "has_issues", "needs_preparation"]},
            "value": {"type": "STRING", "description": "Expected state or numeric threshold for Home Assistant/MQTT; for home_assistant_health or iot_ecosystem_health, optional sensor-staleness threshold in minutes (5-10080; omit to disable); system percentage; calendar reminder lead time in minutes; or anticipation lead time in minutes (1-10080). Process unresponsive uses no value."},
            "name": {"type": "STRING"},
            "interval_seconds": {"type": "INTEGER"},
            "cooldown_seconds": {"type": "INTEGER"},
            "for_seconds": {"type": "INTEGER", "description": "Optional minimum time the condition must remain true before the first alert; 0 to 3600 seconds."},
            "required_process": {"type": "STRING", "description": "For anticipation watches only: optional exact executable name that should already be running before the next calendar event, e.g. Teams.exe. Do not include a path."},
            "minimum_battery_percent": {"type": "NUMBER", "description": "For anticipation watches only: optional minimum battery percentage (1-100) required before the next calendar event."},
            "mission": {"type": "STRING", "description": "Optional mission to start automatically when this user-created watch fires"},
            "watch_id": {"type": "STRING"},
            "limit": {"type": "INTEGER"},
        },
        "required": ["action"],
    },
    "handler": jarvis_intelligence,
    "tier": "core",
    "brief": "Unified mission planner, perception snapshot and opt-in environmental and smart-home health watches.",
}
