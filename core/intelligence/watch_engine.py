"""Persistent, opt-in environmental watches and proactive event routing."""
from __future__ import annotations

import json
import math
import os
import platform
import secrets
import threading
import time
from pathlib import Path


def _watch_block_reason(watch: dict | None = None, require_autonomous: bool = True) -> str:
    """Central gate for persistent watch polling and watch-triggered missions."""
    try:
        from core import desktop_access, desktop_control
        if desktop_control.is_stopped():
            return "The computer emergency stop is active."
        mode = desktop_control.current_mode()
        if require_autonomous and mode not in {"autonomous", "full_access"}:
            return "Persistent watches require Aut\u00f4nomo or Acesso completo mode."
        if require_autonomous:
            missing_mode = desktop_access.missing_scopes(
                desktop_access.scopes_for_mode(mode)
            )
            if missing_mode:
                return "The selected autonomy permission expired or is incomplete: " + ", ".join(missing_mode)
        if watch:
            required = desktop_access.required_scopes(
                "jarvis_intelligence",
                {
                    "action": "watch_add",
                    "source": watch.get("source"),
                    "required_process": watch.get("required_process"),
                },
            )
            missing = desktop_access.missing_scopes(required)
            if missing:
                return "This watch needs permission scopes: " + ", ".join(missing)
    except Exception:
        return "The desktop-autonomy permission could not be verified."
    return ""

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
    temp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _has_unresponsive_window(pid: int, window_rows: list[dict]) -> bool:
    """True when at least one visible top-level window for pid is hung."""
    try:
        wanted = int(pid)
    except (TypeError, ValueError):
        return False
    return any(
        int(row.get("pid") or 0) == wanted and bool(row.get("visible")) and bool(row.get("hung"))
        for row in window_rows if isinstance(row, dict)
    )


def _windows_process_unresponsive(pid: int) -> bool:
    """Query Windows' IsHungAppWindow for visible top-level windows of a process."""
    if platform.system() != "Windows":
        raise WatchError("unresponsive-window detection requires Windows")
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsHungAppWindow.argtypes = [wintypes.HWND]
    user32.IsHungAppWindow.restype = wintypes.BOOL

    @callback_type
    def visit(hwnd, _lparam):
        process_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
        if process_id.value == int(pid) and user32.IsWindowVisible(hwnd):
            windows.append({
                "pid": int(process_id.value),
                "visible": True,
                "hung": bool(user32.IsHungAppWindow(hwnd)),
            })
        return True

    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    if not user32.EnumWindows(visit, 0):
        error = ctypes.get_last_error()
        if error:
            raise OSError(error, "EnumWindows failed")
    return _has_unresponsive_window(pid, windows)


def _mqtt_device_info(alias: str) -> dict:
    """Validate an MQTT alias against the configured local registry."""
    from core.intelligence.mqtt_bridge import MQTTBridge, MQTTBridgeError
    try:
        bridge = MQTTBridge()
        if not bridge.configured:
            raise WatchError("MQTT is not configured with a broker and device registry.")
        return bridge.device_info(alias)
    except MQTTBridgeError as exc:
        raise WatchError(str(exc)) from None


def _read_mqtt_device_state(alias: str) -> str:
    """Read one allow-listed MQTT state value; callers treat it as external data."""
    from core.intelligence.mqtt_bridge import MQTTBridge
    return MQTTBridge().get_state(alias).get("state", "")


def _next_calendar_event(events: list[dict], now):
    """Return the nearest non-past calendar event with minutes until start."""
    upcoming = []
    for event in events or []:
        if not isinstance(event, dict):
            continue
        raw_start = str(event.get("start") or "")
        try:
            from datetime import datetime
            start_dt = datetime.fromisoformat(raw_start)
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=now.tzinfo)
            minutes = (start_dt - now).total_seconds() / 60.0
        except (TypeError, ValueError):
            continue
        if minutes >= 0:
            upcoming.append((minutes, event))
    if not upcoming:
        return None
    minutes, event = min(upcoming, key=lambda row: row[0])
    return {
        "minutes_until": round(minutes, 1),
        "summary": str(event.get("summary") or "")[:240],
        "start": str(event.get("start") or "")[:80],
    }


def _process_is_running(executable_name: str) -> bool:
    """Check an exact executable name without reading command lines or arguments."""
    import psutil

    wanted = str(executable_name or "").strip().casefold()
    if not wanted:
        return False
    for process in psutil.process_iter(["name"]):
        try:
            actual = str(process.info.get("name") or "").strip().casefold()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
        if actual == wanted:
            return True
    return False


def _calendar_readiness_snapshot(watch: dict, now=None) -> dict | None:
    """Combine a chosen calendar lead time with explicitly selected readiness checks."""
    from datetime import datetime, timedelta
    from core.intelligence.caldav_calendar import CalDAVCalendarClient

    current_time = now or datetime.now().astimezone()
    events = CalDAVCalendarClient().list_events(
        current_time.isoformat(), (current_time + timedelta(days=7)).isoformat(), limit=100
    )
    event = _next_calendar_event(events, current_time)
    if event is None:
        return None

    minutes_until = float(event["minutes_until"])
    lead_minutes = int(watch.get("value") or 0)
    within_lead = minutes_until <= lead_minutes
    issues = []
    battery_percent = None
    process_running = None

    if within_lead and watch.get("required_process"):
        process_name = str(watch["required_process"])
        try:
            process_running = _process_is_running(process_name)
        except Exception as exc:
            issues.append(f"Could not verify {process_name} ({type(exc).__name__})")
        else:
            if not process_running:
                issues.append(f"{process_name} is not running")

    if within_lead and watch.get("minimum_battery_percent") is not None:
        try:
            import psutil
            battery = psutil.sensors_battery()
            if battery is None or battery.percent is None:
                issues.append("Battery level is unavailable")
            else:
                raw_battery_percent = float(battery.percent)
                if not math.isfinite(raw_battery_percent) or not 0 <= raw_battery_percent <= 100:
                    issues.append("Battery level is invalid")
                else:
                    battery_percent = round(raw_battery_percent, 1)
                    minimum = float(watch["minimum_battery_percent"])
                    if battery_percent < minimum:
                        issues.append(
                            f"Battery is at {battery_percent:g}%, below the configured {minimum:g}% minimum"
                        )
        except Exception as exc:
            issues.append(f"Could not verify battery level ({type(exc).__name__})")

    start = str(event.get("start") or "")[:80]
    summary = str(event.get("summary") or "")[:240]
    return {
        "event_key": f"{start}|{summary}"[:330],
        "summary": summary,
        "start": start,
        "minutes_until": round(minutes_until, 1),
        "within_lead": within_lead,
        "required_process": str(watch.get("required_process") or ""),
        "process_running": process_running,
        "battery_percent": battery_percent,
        "minimum_battery_percent": watch.get("minimum_battery_percent"),
        "issues": issues,
    }


class WatchEngine:
    """Poll only user-created watches; screen and camera are not watch sources."""

    SOURCES = {"system", "process", "home_assistant", "home_assistant_health", "iot_ecosystem_health", "calendar", "mqtt", "anticipation"}
    MAX_EVENTS = 200
    MAX_NOTIFICATION_ATTEMPTS = 5
    INITIAL_RETRY_SECONDS = 15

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
        self._watches = [row for row in _read_json(self.path, []) if isinstance(row, dict)]
        self._events = [row for row in _read_json(self.events_path, []) if isinstance(row, dict)]
        migrated = False
        for watch in self._watches:
            if "for_seconds" not in watch:
                watch["for_seconds"] = 0
                migrated = True
            if "last_match_triggered" not in watch:
                watch["last_match_triggered"] = bool(watch.get("last_match"))
                migrated = True
            if "last_match_since" not in watch:
                watch["last_match_since"] = (
                    watch.get("last_trigger") if watch.get("last_match") else None
                )
                migrated = True
        self._last_poll_at = 0.0
        self._loop_errors = 0
        self._last_loop_error = ""

        # A notification interrupted mid-callback is retried after restart.
        # This is intentionally at-least-once: a crash after delivery but before
        # the success checkpoint can result in one duplicate notification.
        recovered = False
        for event in self._events:
            if event.get("notification_status") == "sending":
                event["notification_status"] = (
                    "failed" if int(event.get("notification_attempts") or 0)
                    >= self.MAX_NOTIFICATION_ATTEMPTS else "pending"
                )
                event["notification_next_attempt"] = 0.0
                event["notification_error"] = "Previous notification was interrupted; retrying."
                recovered = True
            if event.get("mission_status") == "attempting":
                # Starting a mission is not retried automatically because the
                # task may have been created just before the process crashed.
                event["mission_status"] = "unknown"
                event["mission_error"] = "Interrupted during dispatch; not retried to avoid duplicate missions."
                recovered = True
        if recovered:
            _write_json(self.events_path, self._events[-self.MAX_EVENTS:])
        if migrated:
            _write_json(self.path, self._watches)

        if autostart:
            self.start()

    def start(self) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop, daemon=True, name="jarvis-intelligence-watches"
            )
            self._thread.start()
            return True

    def shutdown(self, wait: float = 2.0) -> bool:
        self._stop.set()
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        thread.join(max(0.0, float(wait)))
        stopped = not thread.is_alive()
        if stopped:
            with self._lock:
                if self._thread is thread:
                    self._thread = None
        return stopped

    def list_watches(self) -> list[dict]:
        now = self._clock()
        with self._lock:
            rows = []
            for watch in self._watches:
                if not watch.get("enabled", True):
                    continue
                row = dict(watch)
                if row.get("last_error"):
                    row["health"] = "error"
                elif row.get("last_match"):
                    row["health"] = "matching"
                else:
                    row["health"] = "watching"
                since = row.get("last_match_since")
                row["match_duration_seconds"] = (
                    max(0, int(now - float(since))) if since is not None else 0
                )
                rows.append(row)
            return rows

    def recent_events(self, limit: int = 20) -> list[dict]:
        with self._lock:
            count = max(1, min(100, int(limit)))
            return [dict(event) for event in self._events[-count:]]

    def status(self) -> dict:
        with self._lock:
            pending = sum(
                event.get("notification_status") in {"pending", "sending"}
                for event in self._events
            )
            failed = sum(
                event.get("notification_status") == "failed"
                for event in self._events
            )
            enabled = sum(watch.get("enabled", True) for watch in self._watches)
            return {
                "running": bool(self._thread and self._thread.is_alive()),
                "enabled_watches": enabled,
                "stored_events": len(self._events),
                "pending_notifications": pending,
                "failed_notifications": failed,
                "last_poll_at": self._last_poll_at or None,
                "scheduler_errors": self._loop_errors,
                "last_scheduler_error": self._last_loop_error or None,
                "notification_retry_policy": {
                    "max_attempts": self.MAX_NOTIFICATION_ATTEMPTS,
                    "initial_delay_seconds": self.INITIAL_RETRY_SECONDS,
                    "backoff": "exponential",
                },
            }

    def add(self, source: str, target: str, condition: str, value=None,
            name: str = "", interval_seconds: int = 30,
            cooldown_seconds: int = 300, mission: str = "",
            for_seconds: int = 0, required_process: str = "",
            minimum_battery_percent=None) -> dict:
        source = str(source or "").strip().lower()
        target = str(target or "").strip()
        condition = str(condition or "").strip().lower()
        blocked = _watch_block_reason({"source": source})
        if blocked:
            raise WatchError("WATCH_AUTONOMY_BLOCKED: " + blocked)
        if source not in self.SOURCES:
            raise WatchError("source must be system, process, home_assistant, home_assistant_health, iot_ecosystem_health, calendar, mqtt or anticipation")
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
            if condition not in {"running", "stopped", "unresponsive"}:
                raise WatchError("process watches use condition running, stopped or unresponsive")
            if condition == "unresponsive" and platform.system() != "Windows":
                raise WatchError("unresponsive-window detection is currently supported on Windows only")
            value = ""
        elif source == "home_assistant_health":
            if target != "ecosystem" or condition != "has_issues":
                raise WatchError("Home Assistant health watches use target ecosystem and condition has_issues")
            if value in (None, ""):
                value = None
            else:
                if isinstance(value, bool) or (
                    isinstance(value, float) and (not math.isfinite(value) or not value.is_integer())
                ) or (isinstance(value, str) and not value.strip().isdigit()):
                    raise WatchError("health stale threshold must be 0 (disabled) or whole minutes from 5 to 10080")
                try:
                    value = int(value)
                except (TypeError, ValueError, OverflowError):
                    raise WatchError("health stale threshold must be 0 (disabled) or whole minutes from 5 to 10080") from None
                if value == 0:
                    value = None
                elif not 5 <= value <= 10080:
                    raise WatchError("health stale threshold must be 0 (disabled) or between 5 and 10080 minutes")
        elif source == "iot_ecosystem_health":
            if target != "ecosystem" or condition != "has_issues":
                raise WatchError("IoT ecosystem health watches use target ecosystem and condition has_issues")
            if value in (None, ""):
                value = None
            else:
                if isinstance(value, bool) or (
                    isinstance(value, float) and (not math.isfinite(value) or not value.is_integer())
                ) or (isinstance(value, str) and not value.strip().isdigit()):
                    raise WatchError("IoT health stale threshold must be 0 (disabled) or whole minutes from 5 to 10080")
                try:
                    value = int(value)
                except (TypeError, ValueError, OverflowError):
                    raise WatchError("IoT health stale threshold must be 0 (disabled) or whole minutes from 5 to 10080") from None
                if value == 0:
                    value = None
                elif not 5 <= value <= 10080:
                    raise WatchError("IoT health stale threshold must be 0 (disabled) or between 5 and 10080 minutes")
        elif source == "calendar":
            if target != "next_event" or condition != "within_minutes":
                raise WatchError("calendar watches use target next_event and condition within_minutes")
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise WatchError("calendar threshold must be whole minutes from 1 to 10080") from None
            if not 1 <= value <= 10080:
                raise WatchError("calendar threshold must be between 1 and 10080 minutes")
        elif source == "anticipation":
            if target != "calendar_readiness" or condition != "needs_preparation":
                raise WatchError("anticipation watches use target calendar_readiness and condition needs_preparation")
            if isinstance(value, bool):
                raise WatchError("anticipation lead time must be whole minutes from 1 to 10080")
            try:
                lead_minutes = float(value)
            except (TypeError, ValueError):
                raise WatchError("anticipation lead time must be whole minutes from 1 to 10080") from None
            if not math.isfinite(lead_minutes) or not lead_minutes.is_integer() or not 1 <= lead_minutes <= 10080:
                raise WatchError("anticipation lead time must be whole minutes from 1 to 10080")
            value = int(lead_minutes)
            required_process = " ".join(str(required_process or "").split())
            if len(required_process) > 120 or chr(92) in required_process or "/" in required_process:
                raise WatchError("required_process must be an executable name, not a path, and at most 120 characters")
            if minimum_battery_percent is not None:
                if isinstance(minimum_battery_percent, bool):
                    raise WatchError("minimum battery threshold must be a number from 1 to 100")
                try:
                    minimum_battery_percent = float(minimum_battery_percent)
                except (TypeError, ValueError):
                    raise WatchError("minimum battery threshold must be a number from 1 to 100") from None
                if not math.isfinite(minimum_battery_percent) or not 1 <= minimum_battery_percent <= 100:
                    raise WatchError("minimum battery threshold must be between 1 and 100")
            if not required_process and minimum_battery_percent is None:
                raise WatchError("anticipation requires at least one preparation check: required_process or minimum_battery_percent")
        elif source == "mqtt":
            if condition not in {"above", "below", "equals", "not_equals"} or value is None:
                raise WatchError("MQTT watches use above|below for numeric values or equals|not_equals for state text, with an expected value")
            if len(str(value)) > 80:
                raise WatchError("MQTT expected value is too long")
            device_info = _mqtt_device_info(target)
            if condition in {"above", "below"}:
                if str(device_info.get("kind") or "") != "sensor":
                    raise WatchError("MQTT numeric thresholds are supported for read-only sensor devices only")
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    raise WatchError("MQTT above/below watches require a numeric threshold") from None
                if not math.isfinite(value):
                    raise WatchError("MQTT sensor threshold must be finite")
            else:
                value = str(value)
        else:
            from core.intelligence.home_assistant import (
                SUPPORTED_ENTITY_DOMAINS, _ENTITY_RE,
            )
            if not _ENTITY_RE.fullmatch(target):
                raise WatchError("home_assistant watches need a valid entity_id")
            domain = target.partition(".")[0]
            if domain not in SUPPORTED_ENTITY_DOMAINS:
                raise WatchError("this Home Assistant domain is not supported for proactive watches")
            if condition in {"above", "below"}:
                if domain != "sensor":
                    raise WatchError("numeric Home Assistant watches are supported for sensor entities only")
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    raise WatchError("Home Assistant above/below watches require a numeric sensor threshold") from None
                if not math.isfinite(value):
                    raise WatchError("Home Assistant sensor threshold must be finite")
            elif condition in {"equals", "not_equals"} and value is not None:
                if len(str(value)) > 80:
                    raise WatchError("home assistant state value is too long")
                value = str(value)
            else:
                raise WatchError(
                    "Home Assistant watches use equals|not_equals for states, or above|below for numeric sensors"
                )
        try:
            interval_seconds = max(10, min(3600, int(interval_seconds)))
            cooldown_seconds = max(60, min(86400, int(cooldown_seconds)))
            for_seconds = int(for_seconds)
        except (TypeError, ValueError):
            raise WatchError("interval, cooldown and for_seconds must be whole seconds") from None
        if not 0 <= for_seconds <= 3600:
            raise WatchError("for_seconds must be between 0 and 3600")
        mission = str(mission or "").strip()
        if len(mission) > 4000:
            raise WatchError("automatic mission text is too long")
        now = self._clock()
        watch = {
            "id": secrets.token_hex(4),
            "name": " ".join(str(name or f"{source}: {target}").split())[:80],
            "source": source, "target": target, "condition": condition,
            "value": value, "interval_seconds": interval_seconds,
            "cooldown_seconds": cooldown_seconds, "for_seconds": for_seconds,
            "required_process": required_process if source == "anticipation" else "",
            "minimum_battery_percent": minimum_battery_percent if source == "anticipation" else None,
            "last_context_event_key": "",
            "mission": mission, "enabled": True, "created": now,
            "last_eval": 0.0, "last_success": 0.0, "last_trigger": 0.0,
            "last_match": False, "last_match_since": None,
            "last_match_triggered": False, "last_value": None,
            "consecutive_errors": 0, "last_error_at": 0.0, "last_error": "",
        }
        with self._lock:
            self._watches.append(watch)
            self._save_locked()
        return dict(watch)

    def remove(self, watch_id: str) -> bool:
        with self._lock:
            before = len(self._watches)
            self._watches = [watch for watch in self._watches if watch.get("id") != str(watch_id)]
            changed = len(self._watches) != before
            if changed:
                self._save_locked()
            return changed

    def _trim_events_locked(self):
        if len(self._events) <= self.MAX_EVENTS:
            return
        pending = [
            event for event in self._events
            if event.get("notification_status") in {"pending", "sending"}
        ]
        completed = [
            event for event in self._events
            if event.get("notification_status") not in {"pending", "sending"}
        ]
        room = max(0, self.MAX_EVENTS - len(pending))
        self._events = completed[-room:] + pending if room else pending

    def _save_locked(self):
        self._trim_events_locked()
        # Save events first: a crash can cause a repeated trigger, but not a
        # lost event whose watch checkpoint was already advanced.
        _write_json(self.events_path, self._events)
        _write_json(self.path, self._watches)

    def poll_once(self) -> list[dict]:
        # Watch schedulers are persistent automation, not ordinary observation.
        if _watch_block_reason():
            return []
        now = self._clock()
        fired = []
        due = []
        with self._lock:
            self._last_poll_at = now
            for watch in self._watches:
                if not watch.get("enabled", True):
                    continue
                interval = int(watch.get("interval_seconds") or 30)
                if now - float(watch.get("last_eval") or 0) < interval:
                    continue
                watch["last_eval"] = now
                due.append(dict(watch))
        for copy in due:
            if _watch_block_reason(copy):
                continue
            try:
                current = self._probe(copy)
                matched = self._matches(copy, current)
                with self._lock:
                    live = next(
                        (watch for watch in self._watches if watch.get("id") == copy["id"]),
                        None,
                    )
                    if live is None:
                        continue
                    if live.get("source") == "anticipation" and isinstance(current, dict):
                        event_key = str(current.get("event_key") or "")
                        if event_key and event_key != str(live.get("last_context_event_key") or ""):
                            live["last_context_event_key"] = event_key
                            live["last_match"] = False
                            live["last_match_since"] = None
                            live["last_match_triggered"] = False
                    live["last_value"] = current
                    live["last_success"] = now
                    live["last_error"] = ""
                    live["consecutive_errors"] = 0
                    if matched:
                        if not live.get("last_match"):
                            live["last_match_since"] = now
                            live["last_match_triggered"] = False
                        live["last_match"] = True
                        since_value = live.get("last_match_since")
                        since = float(since_value if since_value is not None else now)
                        sustained = now - since >= int(live.get("for_seconds") or 0)
                        last_trigger = float(live.get("last_trigger") or 0)
                        cooldown = int(live.get("cooldown_seconds") or 300)
                        can_trigger = (
                            sustained
                            and (
                                not live.get("last_match_triggered")
                                or now - last_trigger >= cooldown
                            )
                        )
                        if can_trigger:
                            event = {
                                "id": secrets.token_hex(6),
                                "watch_id": live["id"], "name": live["name"],
                                "source": live["source"], "target": live["target"],
                                "value": current, "condition": live["condition"],
                                "expected": live.get("value"), "created": now,
                                "message": self._message(live, current),
                                "match_duration_seconds": max(0, int(now - since)),
                                "notification_status": "pending",
                                "notification_attempts": 0,
                                "notification_next_attempt": 0.0,
                                "notification_error": "",
                                "mission_status": "pending" if live.get("mission") else "not_requested",
                                "mission_error": "",
                            }
                            live["last_trigger"] = now
                            live["last_match_triggered"] = True
                            self._events.append(event)
                            fired.append((dict(event), live.get("mission") or ""))
                    else:
                        live["last_match"] = False
                        live["last_match_since"] = None
                        live["last_match_triggered"] = False
                    self._save_locked()
            except Exception as exc:
                with self._lock:
                    live = next(
                        (watch for watch in self._watches if watch.get("id") == copy["id"]),
                        None,
                    )
                    if live is not None:
                        live["last_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
                        live["last_error_at"] = now
                        live["consecutive_errors"] = int(live.get("consecutive_errors") or 0) + 1
                        self._save_locked()

        for event, mission in fired:
            if mission:
                self._dispatch_mission(event["id"], mission, event)
        self._dispatch_pending_notifications(now)
        return [dict(event) for event, _ in fired]

    def _dispatch_mission(self, event_id: str, mission: str, event: dict) -> None:
        blocked = _watch_block_reason({"source": event.get("source")})
        with self._lock:
            live = next((row for row in self._events if row.get("id") == event_id), None)
            if live is None or live.get("mission_status") != "pending":
                return
            if blocked:
                live["mission_status"] = "blocked"
                live["mission_error"] = blocked
                self._save_locked()
                return
            live["mission_status"] = "attempting"
            self._save_locked()
        try:
            self.mission_start(mission, dict(event))
        except Exception as exc:
            status = "failed"
            error = f"{type(exc).__name__}: {str(exc)[:160]}"
        else:
            status = "started"
            error = ""
        with self._lock:
            live = next((row for row in self._events if row.get("id") == event_id), None)
            if live is not None:
                live["mission_status"] = status
                live["mission_error"] = error
                self._save_locked()

    def _dispatch_pending_notifications(self, now: float) -> None:
        with self._lock:
            due_ids = [
                event.get("id") for event in self._events
                if event.get("notification_status") == "pending"
                and float(event.get("notification_next_attempt") or 0) <= now
            ]
        for event_id in due_ids:
            with self._lock:
                live = next((row for row in self._events if row.get("id") == event_id), None)
                if live is None or live.get("notification_status") != "pending":
                    continue
                live["notification_status"] = "sending"
                live["notification_attempts"] = int(live.get("notification_attempts") or 0) + 1
                live["notification_last_attempt"] = now
                event = dict(live)
                self._save_locked()
            try:
                result = self.notify(event)
                if result is False:
                    raise RuntimeError("notification callback returned false")
            except Exception as exc:
                attempts = int(event.get("notification_attempts") or 1)
                exhausted = attempts >= self.MAX_NOTIFICATION_ATTEMPTS
                delay = min(3600, self.INITIAL_RETRY_SECONDS * (2 ** max(0, attempts - 1)))
                with self._lock:
                    live = next((row for row in self._events if row.get("id") == event_id), None)
                    if live is not None:
                        live["notification_status"] = "failed" if exhausted else "pending"
                        live["notification_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
                        live["notification_next_attempt"] = now + delay
                        live["notification_failed_at"] = now if exhausted else None
                        self._save_locked()
            else:
                with self._lock:
                    live = next((row for row in self._events if row.get("id") == event_id), None)
                    if live is not None:
                        live["notification_status"] = "sent"
                        live["notification_sent_at"] = now
                        live["notification_error"] = ""
                        live["notification_next_attempt"] = 0.0
                        self._save_locked()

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
        if condition == "unresponsive":
            return bool(current)
        if condition == "within_minutes":
            return bool(current and current.get("start") and
                        float(current.get("minutes_until", 10081)) <= float(watch["value"]))
        if condition == "needs_preparation":
            return bool(
                watch.get("source") == "anticipation"
                and isinstance(current, dict)
                and current.get("within_lead") is True
                and current.get("issues")
            )
        if condition == "has_issues":
            if watch.get("source") == "iot_ecosystem_health":
                return bool(
                    isinstance(current, dict)
                    and current.get("status") in {"attention", "disconnected", "configuration_error"}
                )
            return bool(
                isinstance(current, dict)
                and (not current.get("connected") or int(current.get("issue_count") or 0) > 0)
            )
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
            state = "unresponsive" if watch["condition"] == "unresponsive" and current else (
                "running" if current else "stopped"
            )
            return f"Process {watch['target']} is now {state}."
        if watch["source"] == "calendar":
            title = str((current or {}).get("summary") or "Upcoming calendar event")[:160]
            minutes = max(0, int(float((current or {}).get("minutes_until") or 0)))
            start = str((current or {}).get("start") or "")[:40]
            return f"Calendar event '{title}' starts in about {minutes} minutes ({start})."
        if watch["source"] == "anticipation":
            title = str((current or {}).get("summary") or "Upcoming calendar event")[:160]
            minutes = max(0, int(float((current or {}).get("minutes_until") or 0)))
            issues = (current or {}).get("issues") or []
            details = "; ".join(str(item)[:180] for item in issues[:3])
            start = str((current or {}).get("start") or "")[:40]
            return (
                f"Preparation check for '{title}': it starts in about {minutes} minutes ({start}). "
                f"Attention needed: {details}."
            )
        if watch["source"] == "home_assistant":
            return (
                f"Home Assistant entity {watch['target']} is {current!s} "
                f"(watch: {watch['condition']} {watch['value']})."
            )
        if watch["source"] == "iot_ecosystem_health":
            summary = str((current or {}).get("summary") or "IoT ecosystem issues detected")
            return "IoT ecosystem health alert: " + summary[:900]
        if watch["source"] == "home_assistant_health":
            counts = current.get("counts") if isinstance(current, dict) else {}
            counts = counts if isinstance(counts, dict) else {}
            parts = []
            for key, label in (
                ("unavailable", "unavailable"),
                ("unknown", "unknown"),
                ("invalid_sensor", "invalid sensor readings"),
                ("stale_sensor", "stale sensors"),
                ("timestamp_missing", "sensors with unknown freshness"),
            ):
                if int(counts.get(key) or 0):
                    parts.append(f"{int(counts[key])} {label}")
            if not current.get("connected"):
                return "Home Assistant ecosystem health alert: the authenticated Home Assistant API check failed."
            return "Home Assistant ecosystem health alert: " + (
                ", ".join(parts) if parts else str(current.get("summary") or "issues detected")
            ) + "."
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
            matching = []
            for proc in psutil.process_iter(["pid", "name"]):
                try:
                    if str(proc.info.get("name") or "").casefold() == wanted:
                        matching.append(int(proc.info.get("pid") or 0))
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
            if watch["condition"] == "unresponsive":
                return any(_windows_process_unresponsive(pid) for pid in matching if pid > 0)
            return bool(matching)
        if source == "mqtt":
            return _read_mqtt_device_state(target)
        if source == "anticipation":
            return _calendar_readiness_snapshot(watch)
        if source == "iot_ecosystem_health":
            from core.intelligence.iot_health import check_iot_ecosystem_health
            return check_iot_ecosystem_health(stale_after_minutes=watch.get("value"))
        if source == "home_assistant_health":
            from core.intelligence.home_assistant import HomeAssistantClient, HomeAssistantError
            try:
                client = HomeAssistantClient()
            except HomeAssistantError:
                return {
                    "connected": False,
                    "status": "disconnected",
                    "issue_count": 1,
                    "summary": "Home Assistant is not configured or its credential vault is unavailable.",
                    "counts": {},
                }
            return client.health_check(stale_after_minutes=watch.get("value"))
        if source == "calendar":
            from datetime import datetime, timedelta
            from core.intelligence.caldav_calendar import CalDAVCalendarClient
            now = datetime.now().astimezone()
            end = now + timedelta(days=7)
            events = CalDAVCalendarClient().list_events(now.isoformat(), end.isoformat(), limit=100)
            return _next_calendar_event(events, now)
        from core.intelligence.home_assistant import HomeAssistantClient
        return HomeAssistantClient().get_state(target).get("state", "")

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.poll_once()
                with self._lock:
                    self._loop_errors = 0
                    self._last_loop_error = ""
            except Exception as exc:
                with self._lock:
                    self._loop_errors += 1
                    self._last_loop_error = f"{type(exc).__name__}: {str(exc)[:160]}"
            self._stop.wait(self._tick)
