"""
Push-to-talk — hold a key, speak, release.

Why this exists
---------------
Wake-word is hands-free but it is not always what you want: in a meeting, in a
noisy room, or when you simply do not feel like saying a name out loud, a key
you hold is faster and never mishears. It is also the natural way to use the
assistant while another window has focus.

How it works, and what it costs
-------------------------------
Zero new dependencies, best available mechanism per platform:

* **Windows** — `GetAsyncKeyState` polled from one small thread. This is
  deliberately *not* `RegisterHotKey`, which only reports a press: push-to-talk
  needs the release too, and it needs to work while another application has
  focus. Polling two virtual-key codes 30 times a second is a rounding error of
  CPU and needs no message loop.
* **macOS** — a passive Quartz event tap watches key-down, key-up and modifier
  changes for the current login session. macOS requires the user to grant
  Input Monitoring permission. The tap never swallows or edits keyboard input.
* **Linux** — the chord remains an application shortcut because there is no
  single desktop-independent global keyboard API.

The class never raises. If the platform hook cannot be installed it simply
reports `scope == "window"` and the Qt shortcut carries it.
"""

from __future__ import annotations

import platform
import threading
import time
from typing import Callable

_OS = platform.system()

# Default hold-to-talk chord. Operating systems and input methods may reserve
# it for their own shortcuts; the global listener observes the chord without
# suppressing the OS event, so users can reassign a conflicting system shortcut.
DEFAULT_CHORD = ("ctrl", "space")

# Windows virtual-key codes for the names we accept.
_VK = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12,
    "space": 0x20, "f8": 0x77, "f9": 0x78, "f10": 0x79,
    "capslock": 0x14, "insert": 0x2D,
}

# Qt key sequence text for the same chord, used by the windowed fallback.
_QT_NAME = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "space": "Space",
            "f8": "F8", "f9": "F9", "f10": "F10",
            "capslock": "CapsLock", "insert": "Ins"}

# macOS virtual key codes. Modifier keys are read from event flags; these
# codes are used for non-modifier keys such as Space and F-keys.
_MAC_KEYCODE = {
    "space": 49, "f8": 100, "f9": 101, "f10": 109,
    "capslock": 57, "insert": 114,
}
_MAC_MODIFIER_FLAGS = {
    "ctrl": "kCGEventFlagMaskControl",
    "control": "kCGEventFlagMaskControl",
    "shift": "kCGEventFlagMaskShift",
    "alt": "kCGEventFlagMaskAlternate",
    "option": "kCGEventFlagMaskAlternate",
    "cmd": "kCGEventFlagMaskCommand",
    "command": "kCGEventFlagMaskCommand",
}

_POLL_HZ = 30.0
# A key has to be down this long before we call it speech. It stops a stray
# brush of the chord from opening the microphone.
_DEBOUNCE_S = 0.06


def chord_label(chord=DEFAULT_CHORD) -> str:
    """Human-readable name of the chord, for the UI and the logs."""
    names = dict(_QT_NAME)
    if _OS == "Darwin":
        names.update({"ctrl": "Control", "alt": "Option"})
    return "+".join(names.get(k, k.title()) for k in chord)


def qt_sequence(chord=DEFAULT_CHORD) -> str:
    """The same chord as a QKeySequence string."""
    return "+".join(_QT_NAME.get(k, k.title()) for k in chord)


class PushToTalk:
    """Calls `on_change(held: bool)` whenever the chord is pressed or released.

    Start it once; it is safe to start and stop repeatedly, and safe to stop a
    detector that never started.
    """

    def __init__(self, on_change: Callable[[bool], None], chord=DEFAULT_CHORD,
                 on_secondary_change: Callable[[bool], None] | None = None,
                 secondary_chord=None):
        self._on_change = on_change
        self._chord = tuple(chord)
        self._on_secondary_change = on_secondary_change
        # Avoid Ctrl+Alt because it is AltGr on Windows and the VoiceOver
        # modifier chord (Control+Option) on macOS. Keep the gesture identical
        # across Windows and Mac; Linux retains its existing Ctrl+Alt chord.
        if secondary_chord is None:
            secondary_chord = (
                ("ctrl", "shift") if _OS in {"Windows", "Darwin"}
                else ("ctrl", "alt")
            )
        self._secondary_chord = tuple(secondary_chord)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._held = False
        self._secondary_held = False
        self._scope = "window"
        self._failure_reason = ""
        self._mac_quartz = None
        self._mac_core_foundation = None
        self._mac_tap = None
        self._mac_run_loop = None
        self._mac_callback = None
        self._mac_ready = threading.Event()
        self._mac_pressed: set[int] = set()

    # ── state ───────────────────────────────────────────────────────────────

    @property
    def held(self) -> bool:
        return self._held

    @property
    def scope(self) -> str:
        """'global' once a system-wide hook is running, else 'window'."""
        return self._scope

    @property
    def failure_reason(self) -> str:
        """Why a global hook could not be installed, suitable for a user-facing log."""
        return self._failure_reason

    @property
    def label(self) -> str:
        return chord_label(self._chord)

    @property
    def secondary_label(self) -> str:
        return chord_label(self._secondary_chord)

    # ── lifecycle ───────────────────────────────────────────────────────────

    def start(self) -> str:
        """Begin watching. Returns the scope actually achieved."""
        self.stop()
        self._stop.clear()
        self._failure_reason = ""
        if _OS == "Windows" and self._can_poll():
            self._scope = "global"
            self._thread = threading.Thread(
                target=self._poll_loop, name="push-to-talk", daemon=True)
            self._thread.start()
        elif _OS == "Darwin":
            self._scope = "window"
            self._start_macos()
        else:
            self._scope = "window"
        return self._scope

    def stop(self) -> None:
        self._stop.set()
        run_loop = self._mac_run_loop
        core_foundation = self._mac_core_foundation
        if run_loop is not None and core_foundation is not None:
            try:
                core_foundation.CFRunLoopStop(run_loop)
                core_foundation.CFRunLoopWakeUp(run_loop)
            except Exception:
                pass
        t, self._thread = self._thread, None
        if t is not None and t.is_alive():
            t.join(timeout=1.0)
        self._set_held(False)
        self._set_secondary_held(False)
        if self._mac_tap is not None and core_foundation is not None:
            try:
                core_foundation.CFMachPortInvalidate(self._mac_tap)
            except Exception:
                pass
        self._mac_tap = None
        self._mac_run_loop = None
        self._mac_callback = None
        self._mac_quartz = None
        self._mac_core_foundation = None
        self._mac_pressed.clear()
        if self._scope == "global":
            self._scope = "window"

    def set_secondary_callback(self, callback: Callable[[bool], None] | None) -> None:
        """Attach or replace the secondary-chord listener without another key poller."""
        self._on_secondary_change = callback

    # ── the windowed fallback drives this directly ──────────────────────────

    def set_held(self, held: bool) -> None:
        """Feed a press/release from a Qt shortcut (non-Windows, or no hook)."""
        self._set_held(bool(held))

    # ── internals ───────────────────────────────────────────────────────────

    def _can_poll(self) -> bool:
        try:
            import ctypes
            ctypes.windll.user32.GetAsyncKeyState  # noqa: B018 — presence check
            return (all(k in _VK for k in self._chord)
                    and all(k in _VK for k in self._secondary_chord))
        except Exception:
            return False

    def _start_macos(self) -> bool:
        """Install a listen-only Quartz event tap for global press/release state."""
        try:
            import Quartz
            import CoreFoundation
        except Exception as exc:
            self._failure_reason = f"macOS Quartz input support is unavailable: {exc}"
            return False

        # Ask macOS to display its Input Monitoring consent prompt when needed.
        # The user must still enable JARVIS in Privacy & Security; this request
        # never attempts to bypass the operating-system privacy boundary.
        try:
            preflight = getattr(Quartz, "CGPreflightListenEventAccess", None)
            request = getattr(Quartz, "CGRequestListenEventAccess", None)
            if callable(preflight) and not preflight() and callable(request):
                request()
        except Exception:
            pass

        self._mac_quartz = Quartz
        self._mac_core_foundation = CoreFoundation
        self._mac_callback = self._macos_event_callback
        try:
            event_types = (
                Quartz.kCGEventKeyDown,
                Quartz.kCGEventKeyUp,
                Quartz.kCGEventFlagsChanged,
            )
            event_mask = sum(1 << int(event_type) for event_type in event_types)
            tap = Quartz.CGEventTapCreate(
                Quartz.kCGSessionEventTap,
                Quartz.kCGHeadInsertEventTap,
                Quartz.kCGEventTapOptionListenOnly,
                event_mask,
                self._mac_callback,
                None,
            )
        except Exception as exc:
            self._failure_reason = f"Could not create the macOS global keyboard monitor: {exc}"
            self._mac_callback = None
            self._mac_quartz = None
            self._mac_core_foundation = None
            return False

        if tap is None:
            self._mac_callback = None
            self._mac_quartz = None
            self._mac_core_foundation = None
            self._failure_reason = (
                "macOS has not granted JARVIS Input Monitoring permission. "
                "Open System Settings > Privacy & Security > Input Monitoring, "
                "enable JARVIS, then restart JARVIS."
            )
            return False

        self._mac_tap = tap
        self._mac_pressed.clear()
        self._mac_ready.clear()
        self._thread = threading.Thread(
            target=self._macos_run_loop, name="jarvis-macos-global-keys", daemon=True
        )
        try:
            self._thread.start()
        except Exception as exc:
            self._thread = None
            self._failure_reason = f"Could not start the macOS global keyboard monitor: {exc}"
            CoreFoundation.CFMachPortInvalidate(tap)
            self._mac_tap = None
            self._mac_callback = None
            self._mac_quartz = None
            self._mac_core_foundation = None
            return False
        if not self._mac_ready.wait(timeout=1.5) or self._scope != "global":
            self._stop.set()
            run_loop = self._mac_run_loop
            if run_loop is not None:
                try:
                    CoreFoundation.CFRunLoopStop(run_loop)
                    CoreFoundation.CFRunLoopWakeUp(run_loop)
                except Exception:
                    pass
            thread, self._thread = self._thread, None
            if thread is not None and thread.is_alive():
                thread.join(timeout=1.0)
            if self._mac_tap is not None:
                try:
                    CoreFoundation.CFMachPortInvalidate(self._mac_tap)
                except Exception:
                    pass
            self._mac_tap = None
            self._mac_callback = None
            self._mac_run_loop = None
            self._mac_quartz = None
            self._mac_core_foundation = None
            self._scope = "window"
            if not self._failure_reason:
                self._failure_reason = "The macOS global keyboard event loop did not start."
            return False
        return True

    def _macos_run_loop(self) -> None:
        """Run the event tap on its own thread; callbacks stay short and non-blocking."""
        cf = self._mac_core_foundation
        try:
            source = cf.CFMachPortCreateRunLoopSource(None, self._mac_tap, 0)
            if source is None:
                raise RuntimeError("Quartz could not create a keyboard event source.")
            run_loop = cf.CFRunLoopGetCurrent()
            self._mac_run_loop = run_loop
            cf.CFRunLoopAddSource(run_loop, source, cf.kCFRunLoopDefaultMode)
            if self._stop.is_set():
                return
            self._scope = "global"
            self._mac_ready.set()
            while not self._stop.is_set():
                cf.CFRunLoopRunInMode(cf.kCFRunLoopDefaultMode, 0.25, True)
        except Exception as exc:
            self._failure_reason = f"The macOS global keyboard monitor stopped: {exc}"
            self._scope = "window"
            self._mac_ready.set()
        finally:
            self._set_held(False)
            self._set_secondary_held(False)
            if not self._stop.is_set():
                self._scope = "window"

    def _macos_chord_down(self, chord, flags: int) -> bool:
        quartz = self._mac_quartz
        for key in chord:
            flag_name = _MAC_MODIFIER_FLAGS.get(key)
            if flag_name:
                mask = getattr(quartz, flag_name, None)
                if mask is None or not (flags & int(mask)):
                    return False
                continue
            keycode = _MAC_KEYCODE.get(key)
            if keycode is None or keycode not in self._mac_pressed:
                return False
        return True

    def _macos_event_callback(self, _proxy, event_type, event, _refcon):
        """Observe only modifier/key transitions; never suppress user input."""
        quartz = self._mac_quartz
        try:
            if event_type in (
                getattr(quartz, "kCGEventTapDisabledByTimeout", -2),
                getattr(quartz, "kCGEventTapDisabledByUserInput", -1),
            ):
                if self._mac_tap is not None:
                    quartz.CGEventTapEnable(self._mac_tap, True)
                return event

            if event_type in (quartz.kCGEventKeyDown, quartz.kCGEventKeyUp):
                keycode = int(quartz.CGEventGetIntegerValueField(
                    event, quartz.kCGKeyboardEventKeycode
                ))
                if event_type == quartz.kCGEventKeyDown:
                    self._mac_pressed.add(keycode)
                else:
                    self._mac_pressed.discard(keycode)

            if event_type in (
                quartz.kCGEventKeyDown,
                quartz.kCGEventKeyUp,
                quartz.kCGEventFlagsChanged,
            ):
                flags = int(quartz.CGEventGetFlags(event))
                self._set_held(self._macos_chord_down(self._chord, flags))
                self._set_secondary_held(
                    self._macos_chord_down(self._secondary_chord, flags)
                )
        except Exception:
            # A callback fault must never interrupt the user's physical input.
            pass
        return event

    def _set_held(self, held: bool) -> None:
        if held == self._held:
            return
        self._held = held
        try:
            self._on_change(held)
        except Exception:
            pass          # a listener fault must never kill the watcher

    def _set_secondary_held(self, held: bool) -> None:
        if held == self._secondary_held:
            return
        self._secondary_held = held
        callback = self._on_secondary_change
        if callback is not None:
            try:
                callback(held)
            except Exception:
                pass

    def _poll_loop(self) -> None:
        import ctypes
        user32 = ctypes.windll.user32
        codes = [_VK[k] for k in self._chord]
        secondary_codes = [_VK[k] for k in self._secondary_chord]
        period = 1.0 / _POLL_HZ
        down_since = 0.0
        secondary_since = 0.0

        while not self._stop.is_set():
            try:
                # Both chords share this one global keyboard poller.
                down = all(user32.GetAsyncKeyState(c) & 0x8000 for c in codes)
                secondary_down = all(
                    user32.GetAsyncKeyState(c) & 0x8000 for c in secondary_codes
                )
            except Exception:
                break     # driver or session teardown — fall back to windowed

            now = time.monotonic()
            if down:
                if down_since == 0.0:
                    down_since = now
                elif now - down_since >= _DEBOUNCE_S:
                    self._set_held(True)
            else:
                down_since = 0.0
                self._set_held(False)

            if secondary_down:
                if secondary_since == 0.0:
                    secondary_since = now
                elif now - secondary_since >= _DEBOUNCE_S:
                    self._set_secondary_held(True)
            else:
                secondary_since = 0.0
                self._set_secondary_held(False)

            self._stop.wait(period)

        self._set_held(False)
        self._set_secondary_held(False)
        self._scope = "window"
