"""Persistent, user-controlled permission for JARVIS to operate the local computer.

The grant is one-time and survives restarts. It is deliberately separate from
OS elevation: it never bypasses UAC, macOS privacy prompts, or platform policy.
Screen capture is task-scoped, not a background recording service.
"""
from __future__ import annotations

import json
import os
import platform
import threading
import time
from pathlib import Path

from core.app_paths import app_data_dir

_POLICY_PATH = app_data_dir() / "memory" / "authorization" / "desktop_access.json"
_LOCK = threading.RLock()

FULL_DESKTOP_SCOPES = (
    "screen_observation",
    "keyboard_mouse",
    "applications",
    "filesystem",
    "terminal",
    "processes",
    "browser",
    "system_settings",
)

# These tools can inspect or change the local machine. Web search, study tools,
# memory and ordinary conversation remain available without this grant.
DESKTOP_ACTIONS = frozenset({
    "screen_perception",
    "computer_control",
    "screen_process",
    "browser_control",
    "open_app",
    "computer_settings",
    "file_controller",
    "file_processor",
    "code_helper",
    "dev_agent",
    "opencode_agent",
    "desktop_control",
    "game_updater",
    "focus_mode",
    "highlight_screen_target",
    "wait_for_guidance_click",
    "inspect_screen_marks",
    "show_screen_marks",
    "edit_screen_marks",
})


def _default_state() -> dict:
    return {
        "version": 1,
        "enabled": False,
        "scopes": [],
        "granted_at": None,
        "revoked_at": None,
        "platform": platform.system(),
    }


def _read_state() -> dict:
    with _LOCK:
        try:
            raw = json.loads(_POLICY_PATH.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or raw.get("version") != 1:
                raise ValueError("unsupported desktop access policy")
            scopes = raw.get("scopes")
            if not isinstance(scopes, list):
                scopes = []
            valid_scopes = [s for s in FULL_DESKTOP_SCOPES if s in scopes]
            enabled = raw.get("enabled") is True and set(valid_scopes) == set(FULL_DESKTOP_SCOPES)
            return {
                "version": 1,
                "enabled": enabled,
                "scopes": valid_scopes if enabled else [],
                "granted_at": raw.get("granted_at"),
                "revoked_at": raw.get("revoked_at"),
                "platform": str(raw.get("platform") or platform.system())[:40],
            }
        except (OSError, ValueError, TypeError):
            return _default_state()


def _write_state(state: dict) -> None:
    _POLICY_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = _POLICY_PATH.with_name(_POLICY_PATH.name + ".tmp")
    temp.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temp, _POLICY_PATH)


def _audit(event: str, decision: str, reference: str = "") -> None:
    try:
        from core.authorization import record
        record(event, "desktop_access", decision, "human_confirmed", reference)
    except Exception:
        # Access control must keep working even if the optional audit sink fails.
        pass


def status() -> dict:
    """Return the persisted grant without exposing machine-specific paths."""
    return _read_state()


def is_granted(scope: str | None = None) -> bool:
    state = _read_state()
    if not state["enabled"]:
        return False
    return scope is None or scope in state["scopes"]


def grant() -> dict:
    """Persist the full, all-scopes grant after the HUD has confirmed it."""
    now = time.time()
    with _LOCK:
        state = {
            "version": 1,
            "enabled": True,
            "scopes": list(FULL_DESKTOP_SCOPES),
            "granted_at": now,
            "revoked_at": None,
            "platform": platform.system(),
        }
        _write_state(state)
    _audit("desktop_access_granted", "allow", "full:" + ",".join(FULL_DESKTOP_SCOPES))
    return state


def revoke() -> dict:
    """Immediately revoke the persistent desktop grant."""
    with _LOCK:
        previous = _read_state()
        state = {
            "version": 1,
            "enabled": False,
            "scopes": [],
            "granted_at": previous.get("granted_at"),
            "revoked_at": time.time(),
            "platform": platform.system(),
        }
        _write_state(state)
    _audit("desktop_access_revoked", "deny", "full")
    try:
        from actions.focus_mode import stop_for_desktop_revocation
        stop_for_desktop_revocation()
    except Exception:
        pass
    return state


def requires_access(tool_name: str) -> bool:
    return str(tool_name or "").strip().lower() in DESKTOP_ACTIONS


def may_run_code_without_repeat_confirmation(tool_name: str, action_class: str) -> bool:
    """The one-time grant removes routine local code-execution prompts only.

    Unknown actions, security bypasses, credential exposure and external
    commitments remain governed by the central default-deny/confirmation rules.
    """
    return (
        is_granted()
        and requires_access(tool_name)
        and str(action_class or "") == "code_execution"
    )


def access_required_message() -> str:
    return (
        "DESKTOP_ACCESS_REQUIRED: JARVIS does not have the user's persistent "
        "full-computer permission yet. Ask the user to say 'grant full computer "
        "access' or call desktop_access with action='grant'. The HUD will show "
        "one explicit consent request. Nothing was accessed or changed."
    )
