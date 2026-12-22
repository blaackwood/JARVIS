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


def test_screen_stream_defaults_are_realtime_and_bounded():
    config = PerceptionStreamConfig.from_args({"mode": "screen"})
    assert config.frame_interval_seconds == 1.0
    assert config.max_duration_seconds == 900
    assert config.context_interval_seconds == 15.0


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
    {"mode": "screen", "frame_interval_seconds": 0.25},
    {"mode": "screen", "max_duration_seconds": 29},
    {"mode": "screen", "max_duration_seconds": 1801},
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



def test_stream_context_options_are_opt_in_and_text_requires_screen_context():
    defaults = PerceptionStreamConfig.from_args({"mode": "camera"})
    assert defaults.include_processes is False
    assert defaults.include_network is False
    assert defaults.include_screen_context is False
    assert defaults.include_screen_text is False

    detailed = PerceptionStreamConfig.from_args({
        "mode": "screen",
        "include_processes": True,
        "include_network": True,
        "include_screen_text": True,
    })
    assert detailed.include_processes is True
    assert detailed.include_network is True
    assert detailed.include_screen_context is True
    assert detailed.include_screen_text is True


def test_stream_boolean_options_require_actual_booleans():
    config = PerceptionStreamConfig.from_args({
        "mode": "camera",
        "include_devices": "false",
        "include_processes": "true",
        "include_network": "true",
        "include_screen_context": 1,
        "include_screen_text": None,
    })
    assert config.include_devices is False
    assert config.include_processes is False
    assert config.include_network is False
    assert config.include_screen_context is False
    assert config.include_screen_text is False


def test_stream_context_contains_only_explicitly_selected_environment_sources():
    from core.intelligence.perception_stream import build_stream_context

    snapshot = {
        "captured_at": "2026-12-17T12:00:00-03:00",
        "system": {"cpu_percent": 12.0, "network": {"bytes_received": 1024}},
        "processes": {"top": [{"name": "browser.exe", "pid": 10}]},
        "screen": {
            "application": "browser.exe",
            "visible_controls": [{"label": "Save"}],
            "visible_text": [{"role": "text", "text": "Private heading"}],
            "text_omitted": 0,
        },
        "home": [{"entity_id": f"sensor.test_{i}", "state": str(i)} for i in range(25)],
    }

    minimal = build_stream_context(
        snapshot,
        PerceptionStreamConfig.from_args({"mode": "camera"}),
        audio_input_active=False,
    )
    assert minimal["system"]["cpu_percent"] == snapshot["system"]["cpu_percent"]
    assert minimal["audio_input_active"] is False
    assert minimal["persistent_recording"] is False
    assert "network" not in minimal["system"]
    assert "processes" not in minimal
    assert "screen" not in minimal
    assert "home_assistant" not in minimal

    detailed_config = PerceptionStreamConfig.from_args({
        "mode": "screen",
        "include_processes": True,
        "include_network": True,
        "include_screen_context": True,
        "include_devices": True,
    })
    detailed = build_stream_context(snapshot, detailed_config, audio_input_active=True)
    assert detailed["processes"] == snapshot["processes"]
    assert detailed["system"]["network"] == snapshot["system"]["network"]
    assert detailed["screen"]["application"] == snapshot["screen"]["application"]
    assert "visible_text" not in detailed["screen"]
    with_screen_text = build_stream_context(
        snapshot,
        PerceptionStreamConfig.from_args({
            "mode": "screen", "include_screen_text": True,
        }),
        audio_input_active=False,
    )
    assert with_screen_text["screen"]["visible_text"] == snapshot["screen"]["visible_text"]
    assert len(detailed["home_assistant"]) == 20
    assert detailed["audio_input_active"] is True
