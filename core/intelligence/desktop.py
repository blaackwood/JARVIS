"""Desktop composition root for the unified intelligence runtime."""
from __future__ import annotations

import threading
from pathlib import Path

from core.app_paths import app_data_dir

_lock = threading.RLock()
_runtime = None
_player = None
_notify = None


class IntelligenceRuntime:
    def __init__(self, player=None, notify=None):
        self.player = player
        self.notify = notify or self._default_notify
        from core.tasks import desktop as tasks
        self.tasks = tasks.ensure(player)
        watch_path = app_data_dir() / "memory" / "intelligence" / "watches.json"
        from core.intelligence.watch_engine import WatchEngine
        self.watches = WatchEngine(
            watch_path, notify=self._on_event, mission_start=self._start_mission
        )

    def _default_notify(self, instruction: str):
        callback = getattr(self.player, "request_say", None)
        if callable(callback):
            callback(instruction)

    def _on_event(self, event: dict):
        message = str(event.get("message") or "An environmental watch was triggered.")
        from core import outcome
        safe_message = outcome.untrusted("watch-event", message)
        try:
            if self.player is not None:
                log = getattr(self.player, "write_log", None)
                if callable(log):
                    log("SYS: JARVIS detected — " + message[:180])
        except Exception:
            pass
        self.notify(
            "[JARVIS INTELLIGENCE EVENT — triggered by a watch the user configured]\n"
            + safe_message + "\n"
            "Inform the user briefly and accurately. Do not claim an action was taken. "
            "Do not call tools unless the user asks."
        )

    def _start_mission(self, task: str, event: dict):
        from core import outcome
        safe_event_message = outcome.untrusted(
            "watch-event", str(event.get("message") or "")
        )
        objective = (
            "The user explicitly configured this watch to start the following mission when its "
            "condition is met:\n" + str(task).strip() + "\n\n"
            "The watch event was: " + safe_event_message +
            "\nCarry out only that mission, using the normal mission safety and approval rules."
        )
        return self.tasks.start(
            objective, agent="mission_commander", minutes=20, rounds=80,
            deliver="voice", origin="watch", title=str(event.get("name") or "Proactive mission"),
        )

    def observe(self, include_screen=False, include_devices=False, entity_id="",
                include_processes=False, include_network=False, include_screen_text=False,
                include_visual=False, entity_domain="", include_startup=False):
        from core.intelligence.perception import collect_snapshot
        snapshot = collect_snapshot(
            include_screen=include_screen, include_tasks=True,
            include_devices=include_devices, entity_id=entity_id,
            include_processes=include_processes, include_network=include_network,
            include_screen_text=include_screen_text, include_visual=include_visual,
            entity_domain=entity_domain, include_startup=include_startup,
        )
        snapshot["watches"] = self.watches.list_watches()
        snapshot["recent_events"] = self.watches.recent_events(5)
        return snapshot

    def shutdown(self):
        self.watches.shutdown()


def attach(player=None, action_registry=None, notify=None):
    """Attach the existing task engine and start the opt-in watch scheduler."""
    global _runtime, _player, _notify
    with _lock:
        if player is not None:
            _player = player
        if notify is not None:
            _notify = notify
        from core.tasks import desktop as tasks
        tasks.attach(_player, action_registry=action_registry)
        if _runtime is None:
            _runtime = IntelligenceRuntime(_player, _notify)
        else:
            _runtime.player = _player
            if _notify is not None:
                _runtime.notify = _notify
        return _runtime


def ensure(player=None):
    return attach(player)


def runtime():
    return _runtime


def shutdown():
    global _runtime
    with _lock:
        current = _runtime
        _runtime = None
    if current is not None:
        current.shutdown()
