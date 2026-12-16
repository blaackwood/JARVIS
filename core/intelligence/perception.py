"""On-demand perception snapshots shared by missions and proactive watches.

Screen and camera content are never collected continuously by this module.
A caller must explicitly request include_screen=True for a fresh accessibility
snapshot. Camera capture remains an explicit foreground action in main.py.
"""
from __future__ import annotations

import platform
from datetime import datetime
from pathlib import Path


def _system_metrics() -> dict:
    try:
        import psutil
        cpu = psutil.cpu_percent(interval=0.08)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(Path.home().anchor or "/")
        battery = psutil.sensors_battery()
        return {
            "cpu_percent": round(float(cpu), 1),
            "memory_percent": round(float(memory.percent), 1),
            "memory_used_gb": round(memory.used / (1024 ** 3), 2),
            "memory_total_gb": round(memory.total / (1024 ** 3), 2),
            "disk_percent": round(float(disk.percent), 1),
            "battery_percent": round(float(battery.percent), 1) if battery else None,
            "battery_plugged": bool(battery.power_plugged) if battery else None,
        }
    except Exception as exc:
        return {"available": False, "reason": type(exc).__name__}


def collect_snapshot(include_screen: bool = False, include_tasks: bool = True,
                     include_devices: bool = False, entity_id: str = "") -> dict:
    """Return a compact, current snapshot without persisting screen contents."""
    snapshot = {
        "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "system": _system_metrics(),
    }

    if include_screen:
        try:
            from core import screenview
            view = screenview.look()
            snapshot["screen"] = {
                "available": not bool(view.degraded),
                "source": str(view.source),
                "application": str(view.app),
                "window_title": str(view.title)[:240],
                "reason": str(view.reason or "")[:240],
                "visible_controls": [
                    {"label": str(item.label)[:120], "role": str(item.role),
                     "enabled": bool(item.interactable)}
                    for item in (view.elements or [])[:40]
                ],
            }
        except Exception as exc:
            snapshot["screen"] = {"available": False, "reason": type(exc).__name__}

    if include_tasks:
        try:
            from core.tasks import desktop as tasks
            engine = tasks.engine()
            if engine is not None:
                snapshot["missions"] = [
                    {"id": task.get("id"), "title": task.get("title"),
                     "status": task.get("status"), "agent": task.get("agent")}
                    for task in engine.list(8)
                ]
        except Exception:
            snapshot["missions"] = []

    if include_devices:
        try:
            from core.intelligence.home_assistant import HomeAssistantClient
            client = HomeAssistantClient()
            if entity_id:
                snapshot["home"] = client.get_state(entity_id)
            else:
                snapshot["home"] = client.list_states(limit=60)
        except Exception as exc:
            snapshot["home"] = {"available": False, "reason": str(exc)[:240]}

    return snapshot
