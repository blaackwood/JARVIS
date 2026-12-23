"""Time-bounded, user-controlled permission for JARVIS to operate the local computer.

Mode grants survive restarts only for their selected lifetime and can be revoked. They are deliberately separate from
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
    "filesystem_workspace",
    "filesystem",
    "terminal",
    "processes",
    "browser",
    "system_settings",
    "devices",
)

MODE_SCOPES = {
    "observer": ("screen_observation", "processes"),
    "assisted": ("screen_observation", "processes", "keyboard_mouse", "applications", "browser"),
    "autonomous": ("screen_observation", "processes", "keyboard_mouse", "applications", "browser", "filesystem_workspace"),
    "full_access": FULL_DESKTOP_SCOPES,
}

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
    "home_assistant",
    "mqtt_control",
    "iot_ecosystem_health",
    "jarvis_intelligence",
})


def _default_state() -> dict:
    return {
        "version": 1,
        "enabled": False,
        "scopes": [],
        "granted_at": None,
        "revoked_at": None,
        "scope_expiries": {},
        "expires_at": None,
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
            # A previous Full Access grant included broad filesystem access.
            if "filesystem" in scopes and "filesystem_workspace" not in scopes:
                scopes = [*scopes, "filesystem_workspace"]
            now = time.time()
            expiry_raw = raw.get("scope_expiries")
            expiry_raw = expiry_raw if isinstance(expiry_raw, dict) else {}
            valid_scopes = []
            clean_expiries = {}
            for scope in FULL_DESKTOP_SCOPES:
                if scope not in scopes:
                    continue
                expiry = expiry_raw.get(scope)
                # Migrate older permanent grants to the default 24-hour term,
                # measured from their original explicit grant time.
                if expiry is None:
                    try:
                        old_grant_at = float(raw.get("granted_at") or 0)
                        expiry = old_grant_at + 86400 if old_grant_at > 0 else now
                    except (TypeError, ValueError):
                        expiry = now
                try:
                    expiry = float(expiry)
                except (TypeError, ValueError):
                    continue
                if expiry <= now:
                    continue
                clean_expiries[scope] = expiry
                valid_scopes.append(scope)
            enabled = raw.get("enabled") is True and bool(valid_scopes)
            expires_at = max(clean_expiries.values()) if clean_expiries else None
            return {
                "version": 1,
                "enabled": enabled,
                "scopes": valid_scopes if enabled else [],
                "granted_at": raw.get("granted_at"),
                "revoked_at": raw.get("revoked_at"),
                "scope_expiries": clean_expiries if enabled else {},
                "expires_at": expires_at if enabled else None,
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


def scopes_for_mode(mode: str) -> tuple[str, ...]:
    mode = str(mode or "").strip().lower()
    if mode not in MODE_SCOPES:
        raise ValueError("mode must be observer, assisted, autonomous or full_access")
    return tuple(MODE_SCOPES[mode])


def _effective_state() -> dict:
    """Intersect stored grants with the active mode so old grants cannot elevate it."""
    state = _read_state()
    try:
        from core.authorization import get_policy
        mode = str(get_policy().get("mode") or "observer")
    except Exception:
        mode = "observer"
    # Keep status output in the same deliberate order as the selected mode.
    granted = set(state.get("scopes", ()))
    scopes = [scope for scope in scopes_for_mode(mode) if scope in granted]
    expiries = {
        key: value for key, value in (state.get("scope_expiries") or {}).items()
        if key in scopes
    }
    return {
        **state,
        "enabled": bool(state.get("enabled") and scopes),
        "scopes": scopes,
        "scope_expiries": expiries,
        "expires_at": max(expiries.values()) if expiries else None,
    }


def status() -> dict:
    """Return only the permissions effective in the active autonomy mode."""
    return _effective_state()


def is_granted(scope: str | None = None) -> bool:
    """Return True for all Full Access scopes, or test one effective scope."""
    state = _effective_state()
    if not state["enabled"]:
        return False
    if scope is None:
        return (
            authorization_mode() == "full_access"
            and set(state["scopes"]) == set(FULL_DESKTOP_SCOPES)
        )
    return scope in state["scopes"]


def authorization_mode() -> str:
    try:
        from core.authorization import get_policy
        mode = str(get_policy().get("mode") or "observer")
        return mode if mode in MODE_SCOPES else "observer"
    except Exception:
        return "observer"


def has_scopes(scopes) -> bool:
    requested = {str(value) for value in (scopes or ())}
    if not requested:
        return True
    state = _effective_state()
    return state["enabled"] and requested.issubset(set(state["scopes"]))


def missing_scopes(scopes) -> list[str]:
    requested = tuple(dict.fromkeys(str(value) for value in (scopes or ())))
    state = _effective_state()
    granted = set(state["scopes"]) if state["enabled"] else set()
    return [scope for scope in requested if scope not in granted]


def required_scopes(tool_name: str, parameters: dict | None = None) -> tuple[str, ...]:
    """Map each desktop tool/action to the minimum permission scopes it needs."""
    name = str(tool_name or "").strip().lower()
    args = parameters or {}
    action = str(args.get("action") or ("observe" if name == "jarvis_intelligence" else "")).strip().lower()
    if name == "jarvis_intelligence" and action == "observe":
        required = []
        if args.get("include_screen") is True or args.get("include_screen_text") is True or args.get("include_visual") is True:
            required.append("screen_observation")
        if (args.get("include_processes") is True
                or args.get("include_network") is True
                or args.get("include_startup") is True):
            required.append("processes")
        if args.get("include_devices") is True:
            required.append("devices")
        return tuple(required)
    if name == "jarvis_intelligence" and action == "watch_add":
        source = str(args.get("source") or "").strip().lower()
        if source in {"home_assistant", "home_assistant_health", "iot_ecosystem_health", "mqtt"}:
            return ("devices",)
        if source in {"system", "process", "anticipation"}:
            return ("processes",)
        return ()
    mapping = {
        "screen_perception": ("screen_observation",) if action == "inspect"
            else ("screen_observation", "keyboard_mouse"),
        "computer_control": (
            ("screen_observation", "filesystem_workspace")
            if action == "screenshot" and args.get("path")
            else ("screen_observation",)
            if action in {"screenshot", "screen_find"}
            else ("keyboard_mouse",)
        ),
        "screen_process": ("processes",),
        "browser_control": ("browser",),
        "open_app": ("applications",),
        "computer_settings": ("system_settings",),
        "file_controller": ("filesystem_workspace",),
        "file_processor": ("filesystem",),
        "code_helper": ("filesystem", "terminal"),
        "dev_agent": ("filesystem", "terminal"),
        "opencode_agent": ("filesystem", "terminal"),
        "desktop_control": ("filesystem", "terminal"),
        "game_updater": ("applications", "filesystem"),
        "focus_mode": ("processes",),
        "highlight_screen_target": ("screen_observation",),
        "wait_for_guidance_click": ("screen_observation", "keyboard_mouse"),
        "inspect_screen_marks": ("screen_observation",),
        "show_screen_marks": ("screen_observation",),
        "edit_screen_marks": ("screen_observation", "keyboard_mouse"),
        "home_assistant": ("devices",),
        "mqtt_control": ("devices",),
        "iot_ecosystem_health": ("devices",),
    }
    return tuple(mapping.get(name, ()))


def grant_scopes(scopes, reference: str = "mode",
                 ttl_seconds: int = 86400) -> dict:
    """Persist exactly the selected mode's scopes for a bounded, revocable term."""
    requested = tuple(dict.fromkeys(str(value) for value in (scopes or ())))
    unknown = set(requested) - set(FULL_DESKTOP_SCOPES)
    if unknown:
        raise ValueError("unknown desktop permission scope")
    ttl = int(ttl_seconds)
    if ttl < 3600 or ttl > 7 * 86400:
        raise ValueError("permission duration must be between 1 hour and 7 days")
    now = time.time()
    expiries = {scope: now + ttl for scope in requested}
    state = {
        "version": 1,
        "enabled": bool(requested),
        "scopes": [scope for scope in FULL_DESKTOP_SCOPES if scope in requested],
        "granted_at": now,
        "revoked_at": None,
        "scope_expiries": expiries,
        "expires_at": now + ttl if requested else None,
        "platform": platform.system(),
    }
    with _LOCK:
        _write_state(state)
    _audit("desktop_scopes_granted", "allow",
           str(reference)[:70] + f":ttl={ttl}")
    return state


def grant(ttl_seconds: int = 86400) -> dict:
    """Persist the full, all-scopes grant for a bounded, revocable term."""
    return_state = grant_scopes(
        FULL_DESKTOP_SCOPES, reference="full_access", ttl_seconds=ttl_seconds
    )
    now = float(return_state["granted_at"])
    state = return_state
    _audit("desktop_access_granted", "allow", "full:" + ",".join(FULL_DESKTOP_SCOPES))
    try:
        from core.authorization import set_mode
        set_mode("full_access", source="human_confirmed")
    except Exception:
        pass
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
            "scope_expiries": {},
            "expires_at": None,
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
    """Code execution always requires its own HUD approval, even in Full Access.

    A desktop grant allows the tool to reach the terminal; it does not silently
    approve arbitrary scripts that could delete data or weaken system security.
    """
    return False

def access_required_message() -> str:
    return (
        "DESKTOP_ACCESS_REQUIRED: JARVIS does not have the user's persistent "
        "full-computer permission yet. Ask the user to say 'grant full computer "
        "access' or call desktop_access with action='grant'. The HUD will show "
        "one explicit consent request. Nothing was accessed or changed."
    )
