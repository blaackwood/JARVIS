"""Policy, timing and context selection for explicit live perception streams."""
from __future__ import annotations

from dataclasses import dataclass
import re


_DOMAIN_RE = re.compile(r"^[a-z_]{1,32}$")


@dataclass(frozen=True)
class PerceptionStreamConfig:
    mode: str = "camera"
    frame_interval_seconds: float = 2.0
    context_interval_seconds: float = 15.0
    max_duration_seconds: int = 120
    include_devices: bool = False
    entity_domain: str = ""
    include_processes: bool = False
    include_network: bool = False
    include_screen_context: bool = False
    include_screen_text: bool = False

    @classmethod
    def from_args(cls, args: dict | None = None) -> "PerceptionStreamConfig":
        args = dict(args or {})
        mode = str(args.get("mode") or "camera").strip().lower()
        if mode not in {"camera", "screen"}:
            raise ValueError("perception mode must be camera or screen")

        try:
            frame_interval = float(args.get("frame_interval_seconds", 2.0))
            context_interval = float(args.get("context_interval_seconds", 15.0))
            duration = int(args.get("max_duration_seconds", 120))
        except (TypeError, ValueError, OverflowError):
            raise ValueError("perception stream timing values must be numeric") from None

        if not 2.0 <= frame_interval <= 10.0:
            raise ValueError("frame_interval_seconds must be between 2 and 10")
        if not 10.0 <= context_interval <= 60.0:
            raise ValueError("context_interval_seconds must be between 10 and 60")
        if not 30 <= duration <= 300:
            raise ValueError("max_duration_seconds must be between 30 and 300")

        domain = str(args.get("entity_domain") or "").strip().lower()
        if domain and not _DOMAIN_RE.fullmatch(domain):
            raise ValueError("entity_domain must be a Home Assistant domain name")

        include_screen_text = args.get("include_screen_text") is True
        return cls(
            mode=mode,
            frame_interval_seconds=frame_interval,
            context_interval_seconds=context_interval,
            max_duration_seconds=duration,
            include_devices=args.get("include_devices") is True,
            entity_domain=domain,
            include_processes=args.get("include_processes") is True,
            include_network=args.get("include_network") is True,
            include_screen_context=(
                args.get("include_screen_context") is True or include_screen_text
            ),
            include_screen_text=include_screen_text,
        )


def build_stream_context(snapshot: dict, config: PerceptionStreamConfig,
                         audio_input_active: bool) -> dict:
    """Select only context sources explicitly enabled for this stream."""
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    system = snapshot.get("system")
    if isinstance(system, dict):
        system = dict(system)
        if not config.include_network:
            system.pop("network", None)
    context = {
        "captured_at": snapshot.get("captured_at"),
        "system": system,
        "audio_input_active": bool(audio_input_active),
        "camera_or_screen_mode": config.mode,
        "persistent_recording": False,
    }
    if config.include_processes and "processes" in snapshot:
        context["processes"] = snapshot["processes"]
    if config.include_screen_context and "screen" in snapshot:
        screen = snapshot["screen"]
        if isinstance(screen, dict):
            screen = dict(screen)
            if not config.include_screen_text:
                screen.pop("visible_text", None)
                screen.pop("text_omitted", None)
        context["screen"] = screen
    if config.include_devices and "home" in snapshot:
        home = snapshot["home"]
        context["home_assistant"] = home[:20] if isinstance(home, list) else home
    return context


def microphone_audio_is_forwarded(
    *, awake: bool, muted: bool, phone_active: bool,
    push_to_talk_enabled: bool, push_to_talk_held: bool,
) -> bool:
    """Reflect the existing Live mic gates; never opens or activates a mic."""
    if phone_active:
        return True
    return bool(
        awake and not muted
        and (not push_to_talk_enabled or push_to_talk_held)
    )
