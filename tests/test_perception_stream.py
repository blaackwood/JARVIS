from __future__ import annotations

import pytest

from core.intelligence.perception_stream import (
    PerceptionStreamConfig,
    microphone_audio_is_forwarded,
)


def test_camera_stream_defaults_are_bounded():
    config = PerceptionStreamConfig.from_args({"mode": "camera"})
    assert config.mode == "camera"
    assert config.frame_interval_seconds == 2.0
    assert config.context_interval_seconds == 15.0
    assert config.max_duration_seconds == 120
    assert config.include_devices is False


def test_screen_stream_accepts_explicit_sensor_context():
    config = PerceptionStreamConfig.from_args({
        "mode": "screen",
        "frame_interval_seconds": 5,
        "context_interval_seconds": 30,
        "max_duration_seconds": 180,
        "include_devices": True,
        "entity_domain": "binary_sensor",
    })
    assert config.mode == "screen"
    assert config.frame_interval_seconds == 5
    assert config.context_interval_seconds == 30
    assert config.max_duration_seconds == 180
    assert config.include_devices is True
    assert config.entity_domain == "binary_sensor"


@pytest.mark.parametrize("args", [
    {"mode": "microphone"},
    {"mode": "camera", "frame_interval_seconds": 1},
    {"mode": "camera", "frame_interval_seconds": 11},
    {"mode": "screen", "context_interval_seconds": 9},
    {"mode": "screen", "context_interval_seconds": 61},
    {"mode": "screen", "max_duration_seconds": 29},
    {"mode": "screen", "max_duration_seconds": 301},
    {"mode": "screen", "max_duration_seconds": "forever"},
    {"mode": "screen", "entity_domain": "sensor;lock"},
    {"mode": "screen", "entity_domain": "../secret"},
])
def test_invalid_stream_modes_and_limits_are_rejected(args):
    with pytest.raises(ValueError):
        PerceptionStreamConfig.from_args(args)


def test_microphone_stream_obeys_existing_privacy_gates():
    assert microphone_audio_is_forwarded(
        awake=True, muted=False, phone_active=False,
        push_to_talk_enabled=False, push_to_talk_held=False,
    )
    assert not microphone_audio_is_forwarded(
        awake=False, muted=False, phone_active=False,
        push_to_talk_enabled=False, push_to_talk_held=False,
    )
    assert not microphone_audio_is_forwarded(
        awake=True, muted=True, phone_active=False,
        push_to_talk_enabled=False, push_to_talk_held=False,
    )
    assert not microphone_audio_is_forwarded(
        awake=True, muted=False, phone_active=False,
        push_to_talk_enabled=True, push_to_talk_held=False,
    )
    assert microphone_audio_is_forwarded(
        awake=True, muted=False, phone_active=False,
        push_to_talk_enabled=True, push_to_talk_held=True,
    )


def test_phone_audio_flag_reflects_the_existing_phone_relay():
    assert microphone_audio_is_forwarded(
        awake=False, muted=True, phone_active=True,
        push_to_talk_enabled=True, push_to_talk_held=False,
    )
