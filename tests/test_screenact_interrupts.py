from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock, patch

from core import screenact


def _point(x: int, y: int, label: str) -> screenact.Point:
    return screenact.Point(x=x, y=y, origin="element", label=label)


def test_click_honors_emergency_stop_before_mouse_press():
    pointer = SimpleNamespace(click=Mock())
    with patch.object(screenact, "available", return_value=(True, "")), \
         patch.object(screenact, "_on_screen", return_value=True), \
         patch.object(screenact, "_move_to"), \
         patch.object(screenact, "_lands_on_self", return_value=False), \
         patch.object(screenact, "_is_interrupted", side_effect=[False, False, True]), \
         patch.object(screenact, "pyautogui", pointer):
        result = screenact.click(_point(100, 100, "Save"))

    assert not result.ok
    assert "DESKTOP_EMERGENCY_STOP" in result.error
    pointer.click.assert_not_called()


def test_drag_releases_mouse_button_when_emergency_stop_arrives_mid_drag():
    pointer = SimpleNamespace(
        moveTo=Mock(), mouseDown=Mock(), mouseUp=Mock()
    )
    # Initial check, after positioning, before mouse-down, first movement,
    # then stop during the drag.
    with patch.object(screenact, "available", return_value=(True, "")), \
         patch.object(screenact, "_on_screen", return_value=True), \
         patch.object(screenact, "_lands_on_self", return_value=False), \
         patch.object(screenact, "_is_interrupted",
                      side_effect=[False, False, False, False, True]), \
         patch.object(screenact.time, "sleep"), \
         patch.object(screenact, "pyautogui", pointer):
        result = screenact.drag(
            _point(100, 100, "Start"), _point(300, 300, "End"), duration=0.2
        )

    assert not result.ok
    assert "DESKTOP_EMERGENCY_STOP" in result.error
    pointer.mouseDown.assert_called_once_with(button="left")
    pointer.mouseUp.assert_called_once_with(button="left")


def test_press_does_not_send_a_key_after_emergency_stop():
    pointer = SimpleNamespace(press=Mock(), hotkey=Mock())
    with patch.object(screenact, "available", return_value=(True, "")), \
         patch.object(screenact, "_self_has_keyboard", return_value=False), \
         patch.object(screenact, "_is_interrupted", return_value=True), \
         patch.object(screenact, "pyautogui", pointer):
        result = screenact.press("enter")

    assert not result.ok
    assert "DESKTOP_EMERGENCY_STOP" in result.error
    pointer.press.assert_not_called()
    pointer.hotkey.assert_not_called()


def test_native_typing_stop_does_not_fall_through_to_clipboard():
    paste = Mock()
    with patch.object(screenact, "_OS", "windows"), \
         patch.object(screenact, "_is_interrupted", return_value=False), \
         patch.object(screenact, "_type_windows",
                      return_value="DESKTOP_EMERGENCY_STOP: interrupted"), \
         patch.object(screenact, "_paste", paste):
        how, error = screenact._deliver_text("long text")

    assert how == ""
    assert "DESKTOP_EMERGENCY_STOP" in error
    paste.assert_not_called()
