import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import actions.computer_control as computer_control


class NativeKeyboardShortcutTests(unittest.TestCase):
    def setUp(self):
        self.keyboard = SimpleNamespace(hotkey=Mock(), press=Mock())
        self.require = patch.object(computer_control, "_require_pyautogui")
        self.require.start()
        self.keyboard_patch = patch.object(computer_control, "pyautogui", self.keyboard)
        self.keyboard_patch.start()
        self.addCleanup(self.keyboard_patch.stop)
        self.addCleanup(self.require.stop)

    def test_ctrl_alias_becomes_command_on_macos(self):
        with patch("core.screenact._OS", "mac"):
            result = computer_control._hotkey("ctrl", "c")
        self.keyboard.hotkey.assert_called_once_with("command", "c")
        self.assertEqual(result, "Hotkey: command+c")

    def test_cmd_alias_becomes_ctrl_on_windows(self):
        with patch("core.screenact._OS", "windows"):
            result = computer_control._hotkey("cmd", "v")
        self.keyboard.hotkey.assert_called_once_with("ctrl", "v")
        self.assertEqual(result, "Hotkey: ctrl+v")

    def test_physical_mac_control_remains_control(self):
        with patch("core.screenact._OS", "mac"):
            result = computer_control._hotkey("macctrl", "left")
        self.keyboard.hotkey.assert_called_once_with("ctrl", "left")
        self.assertEqual(result, "Hotkey: ctrl+left")

    def test_single_modifier_alias_is_normalised(self):
        with patch("core.screenact._OS", "mac"):
            result = computer_control._press("cmd")
        self.keyboard.press.assert_called_once_with("command")
        self.assertEqual(result, "Pressed: command")

    def test_ctrl_alias_stays_ctrl_on_windows(self):
        with patch("core.screenact._OS", "windows"):
            result = computer_control._hotkey("ctrl", "a")
        self.keyboard.hotkey.assert_called_once_with("ctrl", "a")
        self.assertEqual(result, "Hotkey: ctrl+a")


if __name__ == "__main__":
    unittest.main()
