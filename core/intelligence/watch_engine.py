"""Persistent, opt-in environmental watches and proactive event routing."""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path


class WatchError(ValueError):
    pass


def _read_json(path: Path, default):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, type(default)) else default
    except Exception:
        return default


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


class WatchEngine:
    """Poll only user-created watches; screen and camera are not watch sources."""

    SOURCES = {"system", "process", "home_assistant"}

    def __init__(self, path, notify=None, mission_start=None, probe=None,
                 clock=time.time, tick: float = 10.0, autostart: bool = True):
        self.path = Path(path)
        self.events_path = self.path.with_name("events.json")
        self.notify = notify or (lambda _event: None)
        self.mission_start = mission_start or (lambda _task, _event: None)
        self._probe = probe or self._read_source
        self._clock = clock
        self._tick = max(2.0, min(60.0, float(tick)))
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._watches = _read_json(self.path, [])
        self._events = _read_json(self.events_path, [])
        if autostart:
            self.start()

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="jarvis-intelligence-watches")
            self._thread.start()

    def shutdown(self, wait: float = 2.0):
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(max(0.0, float(wait)))

    def list_watches(self) -> list[dict]:
        with self._lock:
            return [dict(w) for w in self._watches if w.get("enabled", True)]

    def recent_events(self, limit: int = 20) -> list[dict]:
        with self._lock:
            return [dict(e) for e in self._events[-max(1, min(100, int(limit))):]]

    def add(self, source: str, target: str, condition: str, value=None,
            name: str = "", interval_seconds: int = 30,
            cooldown_seconds: int = 300, mission: str = "") -> dict:
        source = str(source or "").strip().lower()
        target = str(target or "").strip()
        condition = str(condition or "").strip().lower()
        if source not in self.SOURCES:
            raise WatchError("source must be system, process or home_assistant")
        if not target or len(target) > 160:
            raise WatchError("target is required and must be at most 160 characters")
        if source == "system":
            if target not in {"cpu", "memory", "disk"} or condition not in {"above", "below"}:
                raise WatchError("system watches use target cpu|memory|disk and condition above|below")
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise WatchError("system threshold must be a number from 1 to 100") from None
            if not 1 <= value <= 100:
                raise WatchError("system threshold must be between 1 and 100")
        elif source == "process":
            if condition not in {"running", "stopped"}:
                raise WatchError("process watches use condition running or stopped")
            value = ""
        else:
            if "." not in target or condition not in {"equals", "not_equals"} or value is None:
                raise WatchError("home_assistant watches need an entity_id, equals|not_equals and a state value")
            if len(str(value)) > 80:
                raise WatchError("home assistant state value is too long")
            value = str(value)
        try:
            interval_seconds = max(10, min(3600, int(interval_seconds)))
            cooldown_seconds = max(60, min(86400, int(cooldown_seconds)))
        except (TypeError, ValueError):
            raise WatchError("interval and cooldown must be whole seconds") from None
        mission = str(mission or "").strip()
        if len(mission) > 4000:
            raise WatchError("automatic mission text is too long")
        now = self._clock()
        watch = {
            "id": secrets.token_hex(4),
            "name": " ".join(str(name or f"{source}: {target}").split())[:80],
            "source": source, "target": target, "condition": condition,
            "value": value, "interval_seconds": interval_seconds,
            "cooldown_seconds": cooldown_seconds, "mission": mission,
            "enabled": True, "created": now, "last_eval": 0.0,
            "last_trigger": 0.0, "last_match": False, "last_value": None,
            "last_error": "",
        }
        with self._lock:
            self._watches.append(watch)
            self._save_locked()
        return dict(watch)

    def remove(self, watch_id: str) -> bool:
        with self._lock:
            before = len(self._watches)
            self._watches = [w for w in self._watches if w.get("id") != str(watch_id)]
            changed = len(self._watches) != before
            if changed:
                self._save_locked()
            return changed

    def _save_locked(self):
        _write_json(self.path, self._watches)
        _write_json(self.events_path, self._events[-200:])

    def poll_once(self) -> list[dict]:
        now = self._clock()
        fired = []
        due = []
        with self._lock:
            for watch in self._watches:
                if not watch.get("enabled", True):
                    continue
                if now - float(watch.get("last_eval") or 0) < int(watch.get("interval_seconds") or 30):
                    continue
                watch["last_eval"] = now
                due.append(dict(watch))
        for copy in due:
            try:
                current = self._probe(copy)
                matched = self._matches(copy, current)
                with self._lock:
                    live = next((w for w in self._watches if w.get("id") == copy["id"]), None)
                    if live is None:
                        continue
                    was_match = bool(live.get("last_match"))
                    last_trigger = float(live.get("last_trigger") or 0)
                    cooldown = int(live.get("cooldown_seconds") or 300)
                    live["last_value"] = current
                    live["last_error"] = ""
                    live["last_match"] = bool(matched)
                    if matched and (not was_match or now - last_trigger >= cooldown):
                        event = {
                            "id": secrets.token_hex(6), "watch_id": live["id"],
                            "name": live["name"], "source": live["source"],
                            "target": live["target"], "value": current,
                            "condition": live["condition"], "expected": live.get("value"),
                            "created": now,
                            "message": self._message(live, current),
                        }
                        live["last_trigger"] = now
                        self._events.append(event)
                        fired.append((event, live.get("mission") or ""))
                    self._save_locked()
            except Exception as exc:
                with self._lock:
                    live = next((w for w in self._watches if w.get("id") == copy["id"]), None)
                    if live is not None:
                        live["last_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
                        self._save_locked()
        for event, mission in fired:
            try:
                self.notify(dict(event))
            except Exception:
                pass
            if mission:
                try:
                    self.mission_start(mission, dict(event))
                except Exception:
                    pass
        return [dict(event) for event, _ in fired]

    @staticmethod
    def _matches(watch: dict, current) -> bool:
        condition = watch["condition"]
        if condition == "above":
            return float(current) > float(watch["value"])
        if condition == "below":
            return float(current) < float(watch["value"])
        if condition == "running":
            return bool(current)
        if condition == "stopped":
            return not bool(current)
        if condition == "equals":
            return str(current).casefold() == str(watch["value"]).casefold()
        if condition == "not_equals":
            return str(current).casefold() != str(watch["value"]).casefold()
        return False

    @staticmethod
    def _message(watch: dict, current) -> str:
        if watch["source"] == "system":
            return f"{watch['target']} is {current}% ({watch['condition']} {watch['value']}%)."
        if watch["source"] == "process":
            state = "running" if current else "stopped"
            return f"Process {watch['target']} is now {state}."
        return f"{watch['target']} changed to {current!s} (watch: {watch['condition']} {watch['value']})."

    def _read_source(self, watch: dict):
        source, target = watch["source"], watch["target"]
        if source == "system":
            import psutil
            if target == "cpu":
                return float(psutil.cpu_percent(interval=None))
            if target == "memory":
                return float(psutil.virtual_memory().percent)
            return float(psutil.disk_usage(Path.home().anchor or "/").percent)
        if source == "process":
            import psutil
            wanted = target.casefold()
            for proc in psutil.process_iter(["name", "exe"]):
                try:
                    values = proc.info
                    names = {str(values.get("name") or "").casefold(),
                             Path(str(values.get("exe") or "")).name.casefold()}
                    if wanted in names:
                        return True
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
            return False
        from core.intelligence.home_assistant import HomeAssistantClient
        return HomeAssistantClient().get_state(target).get("state", "")

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception as exc:
                print(f"[Intelligence] watch poll failed: {type(exc).__name__}: {exc}")
            self._stop.wait(self._tick)
