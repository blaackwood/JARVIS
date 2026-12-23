from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.intelligence.mission_verification import (
    MissionVerificationError,
    MissionVerifier,
)


def test_screen_contains_uses_accessibility_tree_without_ocr(tmp_path):
    view = SimpleNamespace(
        degraded=False,
        source="uia",
        app="chrome.exe",
        title="Profile - Chrome",
        contains_text=lambda value: value == "Profile",
    )
    with patch("core.screenview.look", return_value=view) as look:
        result = MissionVerifier(tmp_path).verify("screen_contains", text="Profile")

    look.assert_called_once_with(budget_s=2.0, allow_ocr=False)
    assert result["passed"] is True
    assert result["evidence"]["source"] == "uia"
    assert result["evidence"]["matched"] is True


def test_screen_contains_rejects_degraded_ocr_view(tmp_path):
    view = SimpleNamespace(
        degraded=True,
        source="ocr",
        app="chrome.exe",
        title="Profile - Chrome",
        contains_text=lambda _value: True,
    )
    with patch("core.screenview.look", return_value=view):
        with pytest.raises(MissionVerificationError, match="reliable screen verification"):
            MissionVerifier(tmp_path).verify("screen_contains", text="Profile")


def test_window_foreground_requires_all_requested_match_fields(tmp_path):
    view = SimpleNamespace(
        degraded=False,
        source="uia",
        app="chrome.exe",
        title="JARVIS settings - Google Chrome",
    )
    with patch("core.screenview.look", return_value=view):
        verifier = MissionVerifier(tmp_path)
        passed = verifier.verify(
            "window_foreground", app_name="chrome", window_title="JARVIS settings"
        )
        wrong_title = verifier.verify(
            "window_foreground", app_name="chrome", window_title="Downloads"
        )

    assert passed["passed"] is True
    assert wrong_title["passed"] is False
    assert wrong_title["evidence"]["app_matched"] is True
    assert wrong_title["evidence"]["title_matched"] is False


def test_window_foreground_requires_at_least_one_expectation(tmp_path):
    view = SimpleNamespace(degraded=False, source="uia", app="chrome", title="Home")
    with patch("core.screenview.look", return_value=view):
        with pytest.raises(MissionVerificationError, match="requires app_name"):
            MissionVerifier(tmp_path).verify("window_foreground")


def test_mission_commander_prompt_requires_screen_postconditions():
    from pathlib import Path

    prompt = (Path(__file__).resolve().parents[1] /
              "agents" / "mission_commander.md").read_text(encoding="utf-8")
    assert "screen_contains" in prompt
    assert "window_foreground" in prompt
    assert "screen_observation permission" in prompt
    assert "OCR guesses" in prompt
