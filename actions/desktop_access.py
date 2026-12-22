"""One-time, revocable grant for full local desktop access."""
from __future__ import annotations

from datetime import datetime

from core import confirm, outcome
from core import desktop_access as access


def _format_time(value) -> str:
    try:
        return datetime.fromtimestamp(float(value)).astimezone().isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return "unavailable"


def _status_text() -> str:
    state = access.status()
    enabled = "ENABLED" if state["enabled"] else "DISABLED"
    lines = [
        f"Full computer access: {enabled}.",
        "Permission: " + (
            "persistent until revoked by the user."
            if state["enabled"] else
            "not granted; local desktop-control tools are locked."
        ),
    ]
    if state["enabled"]:
        lines.append("Granted at: " + _format_time(state.get("granted_at")))
        lines.append("Scopes: " + ", ".join(state["scopes"]))
    if state.get("revoked_at"):
        lines.append("Last revoked at: " + _format_time(state["revoked_at"]))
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


def desktop_access(parameters: dict, player=None) -> str:
    args = dict(parameters or {})
    action = str(args.get("action") or "status").strip().lower()

    if action == "status":
        return _status_text()

    if action == "grant":
        if access.is_granted():
            return "FULL_DESKTOP_ACCESS_ALREADY_ENABLED: " + _status_text()
        if confirm.pending_title():
            return outcome.ask("desktop_access", "Another confirmation is already pending on the HUD.")
        detail = (
            "Grant JARVIS persistent full-computer access on this device? "
            "This enables screen observation, mouse and keyboard control, "
            "application and browser automation, system settings and process "
            "management, access to files across available drives, and local "
            "development/terminal workflows. The grant is saved "
            "once and remains active across restarts until the user revokes it. "
            "JARVIS only captures and sends screen frames to the currently configured "
            "AI provider while a screen-inspection or live desktop task is active; "
            "it does not continuously record the desktop or save screen video. "
            "Visible screen content may contain private information. OS privacy "
            "permissions and administrator/UAC prompts remain controlled by the "
            "operating system. Password fields and security-bypass actions remain "
            "protected."
        )

        def _grant_after_human() -> str:
            access.grant()
            return (
                "FULL_DESKTOP_ACCESS_GRANTED: the user's persistent grant is saved. "
                "Routine local desktop tasks no longer need repeated permission "
                "prompts. Critical destructive operations and external commitments "
                "remain protected by the central authorization policy."
            )

        return confirm.request(
            key="desktop_access_full",
            title="Grant JARVIS full computer access?",
            detail=detail,
            run=_grant_after_human,
            wait_for_result=True,
        )

    if action == "revoke":
        was_enabled = access.is_granted()
        access.revoke()
        if was_enabled:
            return (
                "FULL_DESKTOP_ACCESS_REVOKED: local desktop tools are now locked. "
                "An active screen-observation stream will stop at its next safety "
                "check, and the focus-mode window monitor has been stopped. Voice, "
                "chat, study tools and web research remain available."
            )
        return "FULL_DESKTOP_ACCESS_ALREADY_DISABLED: no desktop permission was active."

    return outcome.failed("desktop_access", "action must be status, grant or revoke")


TOOL = {
    "name": "desktop_access",
    "description": (
        "Manage the user's persistent, one-time full-computer permission. "
        "Use action=status to inspect the current grant, action=grant only when "
        "the user explicitly asks to enable full PC access, and action=revoke "
        "when asked to remove it. Grant always appears as a human confirmation "
        "on the JARVIS HUD and persists across restarts until revoked. It covers "
        "screen observation, mouse/keyboard, applications, browser, files across "
        "available drives, local code execution and process workflows. It does "
        "not bypass UAC, operating-system privacy prompts, password-field "
        "protections, security controls, or confirmations for critical destructive "
        "actions and external commitments. Screen frames are sent to the configured "
        "AI provider only while a screen task/live observation is active; no screen "
        "recording is saved. Never claim access was granted until the HUD confirms."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["status", "grant", "revoke"],
                "description": "status: inspect; grant: request persistent full access; revoke: disable it immediately.",
            }
        },
        "required": ["action"],
    },
    "handler": desktop_access,
    "tier": "core",
    "brief": "Check, grant once, or revoke JARVIS's persistent full-computer permission.",
}
