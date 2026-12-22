"""Human-confirmed, revocable autonomy modes and desktop permissions."""
from __future__ import annotations

from datetime import datetime

from core import authorization, confirm, outcome
from core import desktop_access as access
from core import desktop_control


_MODE_NAMES = {
    "observer": "Observador",
    "assisted": "Assistido",
    "autonomous": "Aut\u00f4nomo",
    "full_access": "Acesso completo",
}
_MODE_PURPOSE = {
    "observer": "read the current screen, identify windows and visible controls, and inspect system/process status. It cannot click, type, open apps or modify anything.",
    "assisted": "observe the screen and operate the mouse, keyboard, applications and browser while the user remains in control and can interrupt at any moment.",
    "autonomous": "accept a goal and execute a multi-step workflow, including applications, browser and file operations limited to the home workspace, with progress checks and recovery.",
    "full_access": "use all available local scopes: screen, input, applications, files, terminal, processes, browser, system settings and devices. OS-level protections remain in force.",
}


def _format_time(value) -> str:
    try:
        return datetime.fromtimestamp(float(value)).astimezone().isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return "unavailable"


def _status_text() -> str:
    state = access.status()
    mode = authorization.get_policy().get("mode", "observer")
    stop = desktop_control.stop_status()
    full = access.is_granted()
    lines = [
        f"Autonomy mode: {_MODE_NAMES.get(mode, mode)} ({mode}).",
        "Mode behavior: " + _MODE_PURPOSE.get(mode, ""),
        f"Full computer permission: {'GRANTED' if full else 'not granted as a complete scope set'}.",
        "Permission scopes: " + (", ".join(state.get("scopes") or []) or "none"),
        "Computer-control emergency stop: " + ("ACTIVE" if stop["stopped"] else "not active"),
    ]
    if state.get("enabled"):
        lines.append("Scopes first granted: " + _format_time(state.get("granted_at")))
        lines.append(
            "Permission expires: " + (
                _format_time(state.get("expires_at"))
                if state.get("expires_at") else "unavailable"
            )
        )
    if state.get("revoked_at"):
        lines.append("Last revoked at: " + _format_time(state.get("revoked_at")))
    if stop.get("stopped_at"):
        lines.append("Emergency stop at: " + _format_time(stop.get("stopped_at")))
    try:
        from core.platform_support import detect
        support = detect()
        if support.notes:
            lines.append("Operating-system requirements: " + " ".join(support.notes))
    except Exception:
        pass
    try:
        from core import screenview
        caps = screenview.capabilities()
        lines.append(
            "Perception capabilities: "
            f"accessibility={caps.get('accessibility_available')}, "
            f"screen_capture={caps.get('capture_available')}, "
            f"backend={caps.get('accessibility_backend')}."
        )
    except Exception:
        pass
    return "\n".join(lines)


def _request_mode(mode: str, expires_in_hours: int = 24) -> str:
    mode = str(mode or "").strip().lower()
    if mode not in _MODE_NAMES:
        return outcome.failed(
            "desktop_access",
            "mode must be observer, assisted, autonomous or full_access",
        )
    try:
        expires_in_hours = int(expires_in_hours)
    except (TypeError, ValueError):
        return outcome.failed(
            "desktop_access", "expires_in_hours must be an integer from 1 to 168"
        )
    if not 1 <= expires_in_hours <= 168:
        return outcome.failed(
            "desktop_access", "expires_in_hours must be between 1 and 168"
        )

    scopes = access.scopes_for_mode(mode)
    missing = access.missing_scopes(scopes)
    current = authorization.get_policy().get("mode", "observer")
    stopped = desktop_control.is_stopped()
    if not missing and current == mode and not stopped:
        return f"AUTONOMY_MODE_ALREADY_ACTIVE: {_MODE_NAMES[mode]}."

    if confirm.pending_title():
        return outcome.ask(
            "desktop_access",
            "Another confirmation is already pending on the JARVIS interface.",
        )

    detail = (
        f"Enable JARVIS mode: {_MODE_NAMES[mode]}. "
        f"Capabilities: {_MODE_PURPOSE[mode]} "
        f"Permission scopes requested: {', '.join(scopes)}. "
        f"This permission expires automatically after {expires_in_hours} hours. "
        "The permission is stored on this device and can also be revoked earlier. "
        "Screen frames may be sent to the currently configured AI provider only "
        "while a screen-inspection or active desktop task is running; no screen "
        "recording is saved. Password fields, UAC, macOS privacy controls and "
        "operating-system security boundaries are not bypassed. Critical deletion, "
        "payments, sending messages, publishing and other external commitments "
        "still require their own confirmation."
    )

    def _activate_after_human() -> str:
        granted = access.grant_scopes(
            scopes, reference=mode, ttl_seconds=expires_in_hours * 3600
        )
        authorization.set_mode(mode, source="human_confirmed")
        desktop_control.clear_emergency_stop("human_confirmed_mode_change")
        stop_remains = desktop_control.is_stopped()
        expiry = _format_time(granted.get("expires_at"))
        stop_notice = (
            " The emergency stop is still active; computer operations remain paused "
            "because its persistent flag could not be cleared."
            if stop_remains else ""
        )
        if mode == "full_access":
            return (
                "FULL_DESKTOP_ACCESS_GRANTED: explicit permission for all local "
                "computer scopes is saved. Full Access mode is active. Critical "
                "destructive operations and external commitments still require "
                "their own confirmation. Permission expiry: " + expiry + stop_notice
            )
        return (
            f"AUTONOMY_MODE_ACTIVATED: {_MODE_NAMES[mode]}. "
            f"Scopes available: {', '.join(granted.get('scopes') or [])}. "
            "Permission expiry: " + expiry + ". "
            + ("Emergency stop cleared after your confirmation. " if not stop_remains else
               "Emergency stop remains active; computer operations are paused. ")
            + "The holographic interface was not changed."
        )

    return confirm.request(
        key=f"desktop_mode_{mode}",
        title=("Grant JARVIS full computer access?" if mode == "full_access"
               else f"Enable JARVIS: {_MODE_NAMES[mode]}?"),
        detail=detail,
        run=_activate_after_human,
        wait_for_result=True,
    )


def desktop_access(parameters: dict, player=None) -> str:
    args = dict(parameters or {})
    action = str(args.get("action") or "status").strip().lower()
    expires = args.get("expires_in_hours", 24)

    if action == "status":
        return _status_text()
    if action == "grant":
        return _request_mode("full_access", expires)
    if action == "set_mode":
        return _request_mode(str(args.get("mode") or ""), expires)

    if action == "resume":
        if not desktop_control.is_stopped():
            return "DESKTOP_CONTROL_NOT_STOPPED: no emergency stop is active."
        mode = authorization.get_policy().get("mode", "observer")
        missing = access.missing_scopes(access.scopes_for_mode(mode))
        if missing:
            return (
                "DESKTOP_RESUME_BLOCKED: the selected mode no longer has all its "
                f"required permissions ({', '.join(missing)}). Re-enable the mode "
                "through set_mode first."
            )
        if confirm.pending_title():
            return outcome.ask(
                "desktop_access",
                "Another confirmation is already pending on the JARVIS interface.",
            )

        def _resume_after_human() -> str:
            desktop_control.clear_emergency_stop("human_confirmed_resume")
            if desktop_control.is_stopped():
                return (
                    "DESKTOP_RESUME_FAILED: the persistent emergency-stop flag could "
                    "not be cleared. Computer control remains paused; check local "
                    "permissions and storage before trying again."
                )
            return f"DESKTOP_CONTROL_RESUMED: {_MODE_NAMES.get(mode, mode)} mode is active."

        return confirm.request(
            key="desktop_control_resume",
            title="Resume JARVIS computer control?",
            detail=(
                f"Resume computer control in the currently selected "
                f"{_MODE_NAMES.get(mode, mode)} mode. The permissions and safety "
                "rules for that mode remain unchanged."
            ),
            run=_resume_after_human,
            wait_for_result=True,
        )

    if action == "revoke":
        was_enabled = access.status().get("enabled", False)
        access.revoke()
        authorization.set_mode("observer", source="human_revoked")
        stopped = desktop_control.emergency_stop("desktop_permission_revoked")
        if was_enabled:
            return (
                "DESKTOP_ACCESS_REVOKED: all local desktop permission scopes were "
                "removed, autonomy was returned to Observador, and computer control "
                f"was stopped. Active missions paused: {stopped.get('missions_paused', 0)}."
            )
        return "DESKTOP_ACCESS_ALREADY_DISABLED: no desktop permission scopes were active."

    return outcome.failed(
        "desktop_access",
        "action must be status, grant, set_mode, resume or revoke",
    )


TOOL = {
    "name": "desktop_access",
    "description": (
        "Manage JARVIS's four revocable computer-autonomy modes. Use action=status "
        "to inspect the active mode and scopes. Use action=set_mode with observer, "
        "assisted, autonomous or full_access only when the user explicitly selects "
        "that tier. action=grant is the legacy explicit full_access request; "
        "action=resume clears an emergency stop only after a HUD confirmation; "
        "action=revoke removes all desktop scopes immediately. Each mode requires "
        "an explicit HUD confirmation and expires after the selected 1-168 hours "
        "(24 by default). Observer is read-only; Assisted allows supervised controls; "
        "Autonomous supports multi-step workflows with files limited to the home "
        "workspace; Full Access includes unrestricted filesystem, terminal, "
        "system settings and device integrations. No mode bypasses UAC, OS privacy "
        "prompts, protected password fields, security controls, or separate "
        "confirmations for destructive and external actions. Screen frames are sent "
        "to the configured AI provider only during active screen tasks and are not "
        "saved as recordings."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["status", "grant", "set_mode", "resume", "revoke"],
            },
            "mode": {
                "type": "STRING",
                "enum": ["observer", "assisted", "autonomous", "full_access"],
            },
            "expires_in_hours": {
                "type": "INTEGER",
                "description": "Permission lifetime, from 1 to 168 hours; defaults to 24 hours.",
            },
        },
        "required": ["action"],
    },
    "handler": desktop_access,
    "tier": "core",
    "brief": "Check or explicitly select one of four JARVIS autonomy modes; resume or revoke desktop control.",
}
