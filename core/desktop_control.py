"""Runtime control plane for JARVIS desktop autonomy.

The module deliberately contains no UI code. It provides mode enforcement,
an interruptible operation latch, and a small activity signal used by the
existing HUD/tray integration.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter

from core.app_paths import app_data_dir

_STOP_PATH = app_data_dir() / "memory" / "authorization" / "desktop_control.json"
_STOP = threading.Event()
_LOCK = threading.RLock()
_ACTIVE: Counter[str] = Counter()
_ACTIVE_TOTAL = 0
_STOP_REASON = ""
_STOP_AT = 0.0

MODES = ("observer", "assisted", "autonomous", "full_access")
MODE_LABELS = {
    "observer": "Observador",
    "assisted": "Assistido",
    "autonomous": "Aut\u00f4nomo",
    "full_access": "Acesso completo",
}


def _write_stop_state(stopped: bool, reason: str = "", stopped_at: float = 0.0) -> bool:
    """Persist only the emergency-stop flag, reason code and timestamp."""
    try:
        _STOP_PATH.parent.mkdir(parents=True, exist_ok=True)
        if not stopped:
            _STOP_PATH.unlink(missing_ok=True)
            return True
        payload = {
            "version": 1,
            "stopped": True,
            "reason": str(reason or "user_interrupt")[:80],
            "stopped_at": float(stopped_at or time.time()),
        }
        temporary = _STOP_PATH.with_name(_STOP_PATH.name + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, _STOP_PATH)
        return True
    except Exception:
        # The in-memory latch remains authoritative for the current process.
        return False


def _load_stop_state() -> bool:
    """Restore an emergency stop after an application or system restart."""
    global _STOP_REASON, _STOP_AT
    try:
        payload = json.loads(_STOP_PATH.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("version") != 1:
            return False
        if payload.get("stopped") is not True:
            return False
        _STOP.set()
        _STOP_REASON = str(payload.get("reason") or "previous_emergency_stop")[:80]
        try:
            _STOP_AT = float(payload.get("stopped_at") or 0.0)
        except (TypeError, ValueError):
            _STOP_AT = 0.0
        return True
    except (OSError, ValueError, TypeError):
        return False


_load_stop_state()


def current_mode() -> str:
    try:
        from core.authorization import get_policy
        mode = str(get_policy().get("mode") or "observer")
        return mode if mode in MODES else "observer"
    except Exception:
        return "observer"


def mode_allows_action(tool_name: str, parameters: dict | None,
                       action_class: str) -> tuple[bool, str]:
    """Enforce the selected autonomy tier before a desktop action is dispatched."""
    name = str(tool_name or "").strip().lower()
    args = parameters or {}
    action = str(args.get("action") or "").strip().lower()
    mode = current_mode()

    safety_management = (
        name == "jarvis_intelligence"
        and action in {"mission_pause", "mission_finish", "mission_cancel", "watch_remove"}
    )
    read_only_observation = (
        str(action_class or "") == "read_only"
        and name in {
            "computer_control", "screen_perception", "screen_process",
            "jarvis_intelligence",
        }
    )
    if _STOP.is_set() and not (safety_management or read_only_observation):
        return False, "DESKTOP_EMERGENCY_STOP: computer control is paused. Resume it explicitly."

    # Persistent missions and proactive watches can act without a live user
    # directing each step, so they require an explicit autonomous tier.
    if name == "jarvis_intelligence" and action in {
        "mission_start", "mission_resume", "watch_add"
    }:
        if mode not in {"autonomous", "full_access"}:
            return False, (
                f"MISSION_REQUIRES_AUTONOMOUS_MODE: current mode is {MODE_LABELS.get(mode, mode)}. "
                "Select Aut\u00f4nomo or Acesso completo before delegating unattended work."
            )
        try:
            from core import desktop_access
            missing = desktop_access.missing_scopes(
                desktop_access.scopes_for_mode(mode)
            )
            if missing:
                return False, (
                    "MISSION_AUTONOMY_PERMISSION_REQUIRED: the selected mode's "
                    "permission has expired or is incomplete: " + ", ".join(missing)
                    + ". Reconfirm the selected mode before starting a mission."
                )
        except Exception:
            return False, "MISSION_AUTONOMY_PERMISSION_REQUIRED: the selected mode could not be verified."

    try:
        from core import desktop_access
        is_desktop = desktop_access.requires_access(name)
    except Exception:
        is_desktop = False
    if not is_desktop:
        return True, ""

    # Keep mission/watch safety controls available independently of autonomy.
    if name == "jarvis_intelligence" and action in {
        "mission_pause", "mission_finish", "mission_cancel", "watch_remove"
    }:
        return True, ""

    if mode == "observer" and action_class != "read_only":
        return False, (
            "OBSERVER_MODE: this mode can inspect the screen and system state, "
            "but cannot click, type, open apps or change anything."
        )

    if mode == "assisted" and name == "jarvis_intelligence" and action == "mission_start":
        return False, "ASSISTED_MODE: unattended missions are disabled; use Aut\u00f4nomo to delegate a sequence."

    if mode == "full_access":
        try:
            if not desktop_access.is_granted():
                return False, "FULL_ACCESS_NOT_GRANTED: request explicit full-computer permission first."
        except Exception:
            return False, "FULL_ACCESS_NOT_GRANTED: full-computer permission could not be verified."

    return True, ""


def emergency_stop(reason: str = "user_interrupt") -> dict:
    """Latch an emergency stop; every subsequent desktop action is rejected."""
    global _STOP_REASON, _STOP_AT
    with _LOCK:
        first = not _STOP.is_set()
        _STOP.set()
        _STOP_REASON = str(reason or "user_interrupt")[:80]
        _STOP_AT = time.time()
        active = dict(_ACTIVE)
        active_total = _ACTIVE_TOTAL
        _write_stop_state(True, _STOP_REASON, _STOP_AT)
    try:
        from core.authorization import record
        record("desktop_emergency_stop", "desktop_control", "stop",
               "human_interrupt", _STOP_REASON)
    except Exception:
        pass

    # Cancel in-flight browser automation without closing the visible browser.
    browser_actions_cancelled = 0
    try:
        import sys
        browser_module = sys.modules.get("actions.browser_control")
        registry = getattr(browser_module, "_registry", None) if browser_module else None
        cancel_pending = getattr(registry, "cancel_pending", None)
        if callable(cancel_pending):
            browser_actions_cancelled = int(cancel_pending() or 0)
    except Exception:
        pass

    # Pause persisted mission workers as well as blocking their next tool call.
    paused = 0
    try:
        from core.intelligence import desktop as intelligence
        runtime = intelligence.runtime()
        task_engine = runtime.tasks if runtime is not None else None
        if task_engine is None:
            from core.tasks import desktop as tasks
            task_engine = tasks.engine()
        for task in (task_engine.list(100) if task_engine is not None else []):
            if (task.get("agent") == "mission_commander"
                    and task.get("status") in {"queued", "scheduled", "running", "waiting_quota"}):
                if task_engine.pause(task["id"]):
                    paused += 1
    except Exception:
        pass
    return {
        "stopped": True,
        "new_stop": first,
        "active_operations": active,
        "active_total": active_total,
        "missions_paused": paused,
        "browser_actions_cancelled": browser_actions_cancelled,
        "reason": _STOP_REASON,
    }


def clear_emergency_stop(source: str = "human_confirmed") -> bool:
    """Clear the latch only from an explicit human-confirmed resume/mode change."""
    global _STOP_REASON, _STOP_AT
    with _LOCK:
        if not _STOP.is_set():
            return False
        if not _write_stop_state(False):
            return False
        _STOP.clear()
        previous = _STOP_REASON
        _STOP_REASON = ""
        _STOP_AT = 0.0
    try:
        from core.authorization import record
        record("desktop_emergency_stop_cleared", "desktop_control", "resume",
               source, previous)
    except Exception:
        pass
    return True


def is_stopped() -> bool:
    return _STOP.is_set()


def stop_status() -> dict:
    with _LOCK:
        return {
            "stopped": _STOP.is_set(),
            "reason": _STOP_REASON,
            "stopped_at": _STOP_AT or None,
            "active_operations": dict(_ACTIVE),
            "active_total": _ACTIVE_TOTAL,
        }


def begin_operation(name: str) -> bool:
    """Mark a desktop-control operation active, unless an emergency stop is latched."""
    global _ACTIVE_TOTAL
    if _STOP.is_set():
        return False
    key = str(name or "desktop")[:80]
    with _LOCK:
        if _STOP.is_set():
            return False
        _ACTIVE[key] += 1
        _ACTIVE_TOTAL += 1
    return True


def end_operation(name: str) -> None:
    global _ACTIVE_TOTAL
    key = str(name or "desktop")[:80]
    with _LOCK:
        if _ACTIVE.get(key, 0) > 0:
            _ACTIVE[key] -= 1
            _ACTIVE_TOTAL = max(0, _ACTIVE_TOTAL - 1)
            if _ACTIVE[key] <= 0:
                _ACTIVE.pop(key, None)


def has_active_operation() -> bool:
    with _LOCK:
        return _ACTIVE_TOTAL > 0


def has_active_mission() -> bool:
    """Detect an already-attached mission without creating a new runtime."""
    try:
        from core.intelligence import desktop as intelligence
        runtime = intelligence.runtime()
        task_engine = runtime.tasks if runtime is not None else None
        if task_engine is None:
            from core.tasks import desktop as tasks
            task_engine = tasks.engine()
        if task_engine is None:
            return False
        return any(
            task.get("agent") == "mission_commander"
            and task.get("status") in {"queued", "scheduled", "running", "waiting_quota"}
            for task in task_engine.list(100)
        )
    except Exception:
        return False
