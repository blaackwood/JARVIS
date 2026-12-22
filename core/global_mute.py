"""Global, listen-only macOS F4 mute and Escape emergency-stop shortcuts.

The event tap observes only the F4 and Escape keycodes and never suppresses, stores, or
forwards keyboard input. macOS requires the user to grant Input Monitoring.
"""
from __future__ import annotations

import threading
from typing import Callable


class MacGlobalMuteHotkey:
    """Watch F4 and optional Escape system-wide, once per physical key press."""

    _F4_KEYCODE = 118  # macOS virtual key code for the F4 function key.
    _ESCAPE_KEYCODE = 53  # macOS virtual key code for Escape.

    def __init__(
        self,
        on_press: Callable[[], None],
        on_escape: Callable[[], None] | None = None,
    ):
        self._on_press = on_press
        self._on_escape = on_escape
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._quartz = None
        self._cf = None
        self._tap = None
        self._cf_run_loop = None
        self._callback = None
        self._key_down = False
        self._escape_down = False
        self._scope = "window"
        self._failure_reason = ""

    @property
    def scope(self) -> str:
        return self._scope

    @property
    def failure_reason(self) -> str:
        return self._failure_reason

    def start(self) -> str:
        self.stop()
        self._stop.clear()
        self._ready.clear()
        self._failure_reason = ""
        try:
            import Quartz
            import CoreFoundation
        except Exception as exc:
            self._failure_reason = f"macOS Quartz input support is unavailable: {exc}"
            return self._scope

        # Uses Apple's normal consent flow; it does not bypass TCC.
        try:
            preflight = getattr(Quartz, "CGPreflightListenEventAccess", None)
            request = getattr(Quartz, "CGRequestListenEventAccess", None)
            if callable(preflight) and not preflight() and callable(request):
                request()
        except Exception:
            pass

        self._quartz = Quartz
        self._cf = CoreFoundation
        self._callback = self._event_callback
        event_mask = (
            (1 << int(Quartz.kCGEventKeyDown))
            | (1 << int(Quartz.kCGEventKeyUp))
        )
        try:
            self._tap = Quartz.CGEventTapCreate(
                Quartz.kCGSessionEventTap,
                Quartz.kCGHeadInsertEventTap,
                Quartz.kCGEventTapOptionListenOnly,
                event_mask,
                self._callback,
                None,
            )
        except Exception as exc:
            self._failure_reason = f"Could not create the global F4 monitor: {exc}"
            self._clear_native_refs()
            return self._scope

        if self._tap is None:
            self._failure_reason = (
                "macOS has not granted JARVIS Input Monitoring permission. "
                "Open System Settings > Privacy & Security > Input Monitoring, "
                "enable JARVIS, then restart it."
            )
            self._clear_native_refs()
            return self._scope

        self._thread = threading.Thread(
            target=self._run_loop, name="jarvis-global-mute-f4", daemon=True
        )
        try:
            self._thread.start()
        except Exception as exc:
            self._failure_reason = f"Could not start the global F4 monitor: {exc}"
            try:
                CoreFoundation.CFMachPortInvalidate(self._tap)
            except Exception:
                pass
            self._clear_native_refs()
            return self._scope

        if not self._ready.wait(timeout=2.0) or self._scope != "global":
            self._stop.set()
            self._wake_run_loop()
            thread, self._thread = self._thread, None
            if thread is not None and thread.is_alive():
                thread.join(timeout=1.0)
            if self._tap is not None:
                try:
                    CoreFoundation.CFMachPortInvalidate(self._tap)
                except Exception:
                    pass
            if not self._failure_reason:
                self._failure_reason = "The global F4 event loop did not start."
            self._clear_native_refs()
            self._scope = "window"
        return self._scope

    def stop(self) -> None:
        self._stop.set()
        self._wake_run_loop()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        if self._tap is not None and self._cf is not None:
            try:
                self._cf.CFMachPortInvalidate(self._tap)
            except Exception:
                pass
        self._clear_native_refs()
        self._key_down = False
        self._escape_down = False
        if self._scope == "global":
            self._scope = "window"

    def _wake_run_loop(self) -> None:
        if self._cf_run_loop is not None and self._cf is not None:
            try:
                self._cf.CFRunLoopStop(self._cf_run_loop)
                self._cf.CFRunLoopWakeUp(self._cf_run_loop)
            except Exception:
                pass

    def _clear_native_refs(self) -> None:
        self._tap = None
        self._cf_run_loop = None
        self._callback = None
        self._quartz = None
        self._cf = None

    def _run_loop(self) -> None:
        cf = self._cf
        try:
            source = cf.CFMachPortCreateRunLoopSource(None, self._tap, 0)
            if source is None:
                raise RuntimeError("Quartz could not create the F4 event source.")
            run_loop = cf.CFRunLoopGetCurrent()
            self._cf_run_loop = run_loop
            cf.CFRunLoopAddSource(run_loop, source, cf.kCFRunLoopDefaultMode)
            if self._stop.is_set():
                return
            self._scope = "global"
            self._ready.set()
            while not self._stop.is_set():
                cf.CFRunLoopRunInMode(cf.kCFRunLoopDefaultMode, 0.25, True)
        except Exception as exc:
            self._failure_reason = f"The global F4 monitor stopped: {exc}"
            self._scope = "window"
            self._ready.set()
        finally:
            self._key_down = False
            self._escape_down = False
            if not self._stop.is_set():
                self._scope = "window"

    def _event_callback(self, _proxy, event_type, event, _refcon):
        quartz = self._quartz
        try:
            if event_type in (
                getattr(quartz, "kCGEventTapDisabledByTimeout", -2),
                getattr(quartz, "kCGEventTapDisabledByUserInput", -1),
            ):
                if self._tap is not None:
                    quartz.CGEventTapEnable(self._tap, True)
                return event

            if event_type not in (quartz.kCGEventKeyDown, quartz.kCGEventKeyUp):
                return event

            # Read only these two hardware keycodes. No typed text or other
            # keyboard input is inspected, stored, suppressed or transmitted.
            keycode = int(quartz.CGEventGetIntegerValueField(
                event, quartz.kCGKeyboardEventKeycode
            ))
            if keycode == self._F4_KEYCODE:
                if event_type == quartz.kCGEventKeyDown:
                    if not self._key_down:
                        self._key_down = True
                        try:
                            self._on_press()
                        except Exception:
                            pass
                else:
                    self._key_down = False
            elif keycode == self._ESCAPE_KEYCODE and self._on_escape is not None:
                if event_type == quartz.kCGEventKeyDown:
                    if not self._escape_down:
                        self._escape_down = True
                        try:
                            self._on_escape()
                        except Exception:
                            pass
                else:
                    self._escape_down = False
        except Exception:
            # A listener fault must never suppress or interrupt physical input.
            pass
        return event

