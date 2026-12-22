import itertools
import sys
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

import core.hotkey as hotkey
from core.ink_gesture import InkGestureWatcher, describe_ink


def quartz_fakes(tap_result=object(), request=None):
    captured = {}
    quartz = types.ModuleType("Quartz")
    quartz.kCGEventKeyDown = 10
    quartz.kCGEventKeyUp = 11
    quartz.kCGEventFlagsChanged = 12
    quartz.kCGSessionEventTap = 1
    quartz.kCGHeadInsertEventTap = 0
    quartz.kCGEventTapOptionListenOnly = 1
    quartz.kCGKeyboardEventKeycode = 9
    quartz.kCGEventFlagMaskControl = 1 << 18
    quartz.kCGEventFlagMaskShift = 1 << 17
    quartz.kCGEventFlagMaskAlternate = 1 << 19
    quartz.kCGEventFlagMaskCommand = 1 << 20
    quartz.kCGEventTapDisabledByTimeout = -2
    quartz.kCGEventTapDisabledByUserInput = -1
    quartz.CGPreflightListenEventAccess = Mock(return_value=tap_result is not None)
    quartz.CGRequestListenEventAccess = request or Mock(return_value=True)

    def create_tap(_location, _placement, _options, event_mask, callback, _refcon):
        captured["event_mask"] = event_mask
        captured["callback"] = callback
        return tap_result

    quartz.CGEventTapCreate = Mock(side_effect=create_tap)
    quartz.CGEventGetIntegerValueField = lambda event, _field: event.get("keycode", 0)
    quartz.CGEventGetFlags = lambda event: event.get("flags", 0)
    quartz.CGEventTapEnable = Mock()

    cf = types.ModuleType("CoreFoundation")
    cf.kCFRunLoopDefaultMode = "default"
    cf.CFMachPortCreateRunLoopSource = Mock(return_value=object())
    cf.CFRunLoopGetCurrent = Mock(return_value=object())
    cf.CFRunLoopAddSource = Mock()
    cf.CFRunLoopRunInMode = lambda _mode, duration, _return: time.sleep(min(duration, 0.01))
    cf.CFRunLoopStop = Mock()
    cf.CFRunLoopWakeUp = Mock()
    cf.CFMachPortInvalidate = Mock()
    return quartz, cf, captured


class MacGlobalKeyboardTests(unittest.TestCase):
    def test_global_event_tap_reports_press_and_release_for_both_chords(self):
        quartz, cf, captured = quartz_fakes()
        primary, secondary = [], []
        with patch.object(hotkey, "_OS", "Darwin"), patch.dict(
            sys.modules, {"Quartz": quartz, "CoreFoundation": cf}
        ):
            detector = hotkey.PushToTalk(primary.append, on_secondary_change=secondary.append)
            self.assertEqual(detector.secondary_label, "Control+Shift")
            self.assertEqual(detector.start(), "global")
            callback = captured["callback"]

            control = quartz.kCGEventFlagMaskControl
            shift = quartz.kCGEventFlagMaskShift
            callback(None, quartz.kCGEventFlagsChanged, {"flags": control}, None)
            space_down = {"keycode": 49, "flags": control}
            self.assertIs(
                callback(None, quartz.kCGEventKeyDown, space_down, None), space_down
            )
            callback(None, quartz.kCGEventKeyUp,
                     {"keycode": 49, "flags": control}, None)

            callback(None, quartz.kCGEventFlagsChanged,
                     {"flags": control | shift}, None)
            callback(None, quartz.kCGEventFlagsChanged,
                     {"flags": control}, None)

            detector.stop()

        self.assertEqual(primary, [True, False])
        self.assertEqual(secondary, [True, False])
        for event_type in (quartz.kCGEventKeyDown, quartz.kCGEventKeyUp,
                           quartz.kCGEventFlagsChanged):
            self.assertTrue(captured["event_mask"] & (1 << event_type))
        quartz.CGEventTapCreate.assert_called_once()
        self.assertEqual(quartz.CGEventTapCreate.call_args.args[2],
                         quartz.kCGEventTapOptionListenOnly)
        cf.CFMachPortInvalidate.assert_called_once()

    def test_permission_denial_falls_back_and_explains_how_to_enable(self):
        request = Mock(return_value=True)
        quartz, cf, _captured = quartz_fakes(tap_result=None, request=request)
        with patch.object(hotkey, "_OS", "Darwin"), patch.dict(
            sys.modules, {"Quartz": quartz, "CoreFoundation": cf}
        ):
            detector = hotkey.PushToTalk(lambda _held: None)
            self.assertEqual(detector.start(), "window")
            self.assertIn("Input Monitoring", detector.failure_reason)
            self.assertIn("System Settings", detector.failure_reason)
            request.assert_called_once_with()
            detector.stop()


class MacGlobalMuteHotkeyTests(unittest.TestCase):
    def test_global_f4_toggles_once_per_physical_press_and_ignores_other_keys(self):
        from core.global_mute import MacGlobalMuteHotkey

        quartz, cf, captured = quartz_fakes()
        toggles = []
        with patch.dict(sys.modules, {"Quartz": quartz, "CoreFoundation": cf}):
            listener = MacGlobalMuteHotkey(lambda: toggles.append("toggle"))
            self.assertEqual(listener.start(), "global")
            callback = captured["callback"]

            # Key repeat while F4 is held must not repeatedly toggle mute.
            callback(None, quartz.kCGEventKeyDown, {"keycode": 118}, None)
            callback(None, quartz.kCGEventKeyDown, {"keycode": 118}, None)
            callback(None, quartz.kCGEventKeyDown, {"keycode": 0}, None)
            callback(None, quartz.kCGEventKeyUp, {"keycode": 118}, None)
            callback(None, quartz.kCGEventKeyDown, {"keycode": 118}, None)
            listener.stop()

        self.assertEqual(toggles, ["toggle", "toggle"])
        self.assertEqual(
            captured["event_mask"],
            (1 << quartz.kCGEventKeyDown) | (1 << quartz.kCGEventKeyUp),
        )
        quartz.CGEventTapCreate.assert_called_once()
        self.assertEqual(
            quartz.CGEventTapCreate.call_args.args[2],
            quartz.kCGEventTapOptionListenOnly,
        )
        cf.CFMachPortInvalidate.assert_called_once()

    def test_global_escape_triggers_emergency_callback_once_per_physical_press(self):
        from core.global_mute import MacGlobalMuteHotkey

        quartz, cf, captured = quartz_fakes()
        escapes = []
        with patch.dict(sys.modules, {"Quartz": quartz, "CoreFoundation": cf}):
            listener = MacGlobalMuteHotkey(
                lambda: None, on_escape=lambda: escapes.append("stop")
            )
            self.assertEqual(listener.start(), "global")
            callback = captured["callback"]

            callback(None, quartz.kCGEventKeyDown, {"keycode": 53}, None)
            callback(None, quartz.kCGEventKeyDown, {"keycode": 53}, None)
            callback(None, quartz.kCGEventKeyUp, {"keycode": 53}, None)
            callback(None, quartz.kCGEventKeyDown, {"keycode": 53}, None)
            callback(None, quartz.kCGEventKeyDown, {"keycode": 0}, None)
            listener.stop()

        self.assertEqual(escapes, ["stop", "stop"])
        self.assertEqual(
            captured["event_mask"],
            (1 << quartz.kCGEventKeyDown) | (1 << quartz.kCGEventKeyUp),
        )
        cf.CFMachPortInvalidate.assert_called_once()
    def test_permission_denial_reports_input_monitoring_and_keeps_window_fallback(self):
        from core.global_mute import MacGlobalMuteHotkey

        request = Mock(return_value=True)
        quartz, cf, _captured = quartz_fakes(tap_result=None, request=request)
        with patch.dict(sys.modules, {"Quartz": quartz, "CoreFoundation": cf}):
            listener = MacGlobalMuteHotkey(lambda: self.fail("must not be called"))
            self.assertEqual(listener.start(), "window")
            self.assertIn("Input Monitoring", listener.failure_reason)
            self.assertIn("System Settings", listener.failure_reason)
            request.assert_called_once_with()
            listener.stop()

class MacGlobalInkTests(unittest.TestCase):
    def test_mac_cursor_sampler_reports_global_points_without_window_focus(self):
        quartz = types.ModuleType("Quartz")
        positions = itertools.count()
        quartz.CGEventCreate = Mock(return_value=object())
        quartz.CGEventGetLocation = lambda _event: types.SimpleNamespace(
            x=440.0 + next(positions) * 5.0,
            y=280.0 + next(positions) * 3.0,
        )
        points_ready = threading.Event()
        released = threading.Event()
        states, paths = [], []

        def on_points(points, _snapped):
            paths.extend(points)
            points_ready.set()

        watcher = InkGestureWatcher(
            states.append, on_points, lambda _points: released.set()
        )
        with patch("core.ink_gesture.platform.system", return_value="Darwin"), patch.dict(
            sys.modules, {"Quartz": quartz}
        ):
            self.assertEqual(watcher.start(), "global")
            self.assertEqual(watcher._cursor_backend, "macos")
            watcher.set_held(True)
            self.assertTrue(points_ready.wait(1.0))
            watcher.set_held(False)
            self.assertTrue(released.wait(1.0))
            watcher.stop()

        self.assertEqual(states, [True, False])
        self.assertGreaterEqual(len(paths), 2)
        quartz.CGEventCreate.assert_called()

    def test_mac_accessibility_description_names_the_correct_provider(self):
        description = describe_ink(
            [(0, 0), (1, 1)],
            matched_control={
                "label": "Save", "role": "button", "app": "TextEdit", "source": "ax"
            },
        )
        self.assertIn("macOS Accessibility", description)
        self.assertNotIn("Windows accessibility", description)


if __name__ == "__main__":
    unittest.main()
