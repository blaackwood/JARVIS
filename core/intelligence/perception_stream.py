"""Policy and timing bounds for explicit live perception streams."""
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

        return cls(
            mode=mode,
            frame_interval_seconds=frame_interval,
            context_interval_seconds=context_interval,
            max_duration_seconds=duration,
            include_devices=bool(args.get("include_devices", False)),
            entity_domain=domain,
        )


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
