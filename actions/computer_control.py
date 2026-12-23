#computer_control.py
import io
import json
import platform
import re
import string
import subprocess
import sys

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}
import time
import random
from pathlib import Path

from core.app_paths import app_data_dir

from core import appidentity, outcome
from core.lazyimport import LazyModule, installed

# pyautogui and pyperclip are imported on first USE, not at launch — see
# core/lazyimport.py for why and for what stays the same. The flags still mean
# "is it installed?" and still answer without importing anything.
_PYAUTOGUI = installed("pyautogui")
_PYPERCLIP = installed("pyperclip")


def _configure_pyautogui(module) -> None:
    """Settings that used to sit beside the import, run once when it happens."""
    module.FAILSAFE = True
    module.PAUSE    = 0.05


pyautogui = LazyModule("pyautogui", _configure_pyautogui)
pyperclip = LazyModule("pyperclip")

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return app_data_dir()
    return Path(__file__).resolve().parent.parent


_BASE         = _base_dir()
_CONFIG_PATH  = _BASE / "config" / "api_keys.json"
_MEMORY_PATH  = _BASE / "memory" / "long_term.json"

def _load_config() -> dict:
    try:
        from memory.config_manager import load_api_keys
        return load_api_keys()
    except Exception:
        return {}

def _platform_os() -> str:
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )

def _get_os() -> str:
    return _load_config().get("os_system", _platform_os()).lower()


def _get_api_key() -> str:
    from memory.config_manager import get_gemini_key
    return get_gemini_key()

_SAFE_SCREENSHOT_ROOTS = (
    Path.home(),
)

def _safe_screenshot_path(requested: str | None) -> Path:
    fallback = Path.home() / "Desktop" / "jarvis_screenshot.png"
    if not requested:
        return fallback
    try:
        p = Path(requested).expanduser().resolve()
        for root in _SAFE_SCREENSHOT_ROOTS:
            if p.is_relative_to(root.resolve()):
                p.parent.mkdir(parents=True, exist_ok=True)
                return p
    except Exception:
        pass
    return fallback

def _require_pyautogui():
    """Refuse early, with the sentence that says what to install.

    The import itself is the module `__getattr__`'s job; this stays exactly
    what it was — the check that turns a missing optional dependency into an
    instruction rather than a traceback.
    """
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")


def _require_pyperclip() -> bool:
    """Is the clipboard usable? Returns a bool rather than raising, because
    every caller already has a hotkey fallback written for the case where it
    is not — turning that into an exception would break the path built to
    survive it."""
    return _PYPERCLIP

_FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Drew", "Quinn",
    "Avery", "Blake", "Cameron", "Dakota", "Emerson", "Finley", "Harper",
]
_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Wilson", "Moore", "Taylor", "Anderson", "Thomas", "Jackson",
]
_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "mail.com"]


def _random_data(data_type: str) -> str:
    dt = data_type.lower().strip()

    if dt == "first_name":
        return random.choice(_FIRST_NAMES)

    if dt == "last_name":
        return random.choice(_LAST_NAMES)

    if dt == "name":
        return f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"

    if dt == "email":
        first = random.choice(_FIRST_NAMES).lower()
        last  = random.choice(_LAST_NAMES).lower()
        num   = random.randint(10, 999)
        return f"{first}.{last}{num}@{random.choice(_DOMAINS)}"

    if dt == "username":
        return f"{random.choice(_FIRST_NAMES).lower()}{random.randint(100, 9999)}"

    if dt == "password":
        chars = string.ascii_letters + string.digits + "!@#$%"
        raw   = (
            random.choice(string.ascii_uppercase)
            + random.choice(string.digits)
            + random.choice("!@#$%")
            + "".join(random.choices(chars, k=9))
        )
        return "".join(random.sample(raw, len(raw)))

    if dt == "phone":
        return f"+1{random.randint(200,999)}{random.randint(1_000_000, 9_999_999)}"

    if dt == "birthday":
        y = random.randint(1980, 2000)
        m = random.randint(1, 12)
        d = random.randint(1, 28)
        return f"{m:02d}/{d:02d}/{y}"

    if dt == "address":
        num    = random.randint(100, 9999)
        street = random.choice(["Main St", "Oak Ave", "Park Blvd", "Elm St", "Cedar Ln"])
        return f"{num} {street}"

    if dt == "zip_code":
        return str(random.randint(10000, 99999))

    if dt == "city":
        return random.choice(["New York", "Los Angeles", "Chicago", "Houston", "Phoenix"])

    return f"random_{data_type}_{random.randint(1000, 9999)}"

def _user_profile() -> dict:
    """Read identity fields from long-term memory."""
    try:
        if _MEMORY_PATH.exists():
            data     = json.loads(_MEMORY_PATH.read_text(encoding="utf-8"))
            identity = data.get("identity", {})
            return {k: v.get("value", "") for k, v in identity.items()}
    except Exception:
        pass
    return {}

def _desktop_stopped() -> bool:
    """Fail closed if the shared desktop emergency-stop state is unavailable."""
    try:
        from core.desktop_control import is_stopped
        return bool(is_stopped())
    except Exception:
        return True


def _stop_message(action: str) -> str:
    return f"DESKTOP_EMERGENCY_STOP: {action} interrupted; no further input was sent."


def _type(text: str, interval: float = 0.03) -> str:
    _require_pyautogui()
    for start in range(0, len(text), 8):
        from core.desktop_control import is_stopped
        if is_stopped():
            return "DESKTOP_EMERGENCY_STOP: typing interrupted; no further keys were sent."
        pyautogui.typewrite(text[start:start + 8], interval=interval)
    return f"Typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _smart_type(text: str, clear_first: bool = True) -> str:
    _require_pyautogui()
    if _desktop_stopped():
        return _stop_message("typing")
    if clear_first:
        _clear_field()
        time.sleep(0.1)
        if _desktop_stopped():
            return _stop_message("typing")

    if len(text) > 20 and _require_pyperclip():
        previous = None
        try:
            previous = pyperclip.paste()
        except Exception:
            previous = None
        pyperclip.copy(text)
        time.sleep(0.1)
        try:
            if _desktop_stopped():
                return _stop_message("typing")
            pyautogui.hotkey(_shortcut_modifier(), "v")
        finally:
            if previous:
                try:
                    pyperclip.copy(previous)
                except Exception:
                    pass
        return f"Smart-typed (clipboard): {text[:60]}{'…' if len(text) > 60 else ''}"

    for start in range(0, len(text), 8):
        if _desktop_stopped():
            return _stop_message("typing")
        pyautogui.typewrite(text[start:start + 8], interval=0.04)
    return f"Smart-typed: {text[:60]}{'…' if len(text) > 60 else ''}"


_PURCHASE_LABELS = (
    "buy now", "purchase", "checkout", "place order", "submit order",
    "complete order", "pay now", "payment", "billing", "add to cart",
    "comprar", "compre agora", "finalizar compra", "fechar pedido",
    "concluir pedido", "pagar agora", "pagamento", "adicionar ao carrinho",
    "confirmar compra", "realizar pedido",
)


def _purchase_label(description: str) -> bool:
    value = str(description or "").casefold()
    return any(term in value for term in _PURCHASE_LABELS)


def _click(x=None, y=None, button: str = "left", clicks: int = 1) -> str:
    _require_pyautogui()
    if _desktop_stopped():
        return _stop_message("click")
    if x is not None and y is not None:
        from core.desktop_control import is_stopped
        if is_stopped():
            return "DESKTOP_EMERGENCY_STOP: click cancelled before mouse movement."
        pyautogui.moveTo(x, y, duration=0.35)
        if is_stopped():
            return "DESKTOP_EMERGENCY_STOP: click cancelled before mouse press."
        pyautogui.click(x, y, button=button, clicks=clicks)
        return f"{'Double-c' if clicks == 2 else 'C'}licked ({x}, {y}) [{button}]"
    pyautogui.click(button=button, clicks=clicks)
    return f"Clicked at current position [{button}]"


def _normalise_key(key: str) -> str:
    """Map shortcut aliases to the native modifier for the running OS."""
    from core.screenact import normalise_key
    return normalise_key(key)


def _shortcut_modifier() -> str:
    """The primary copy/paste modifier: Command on macOS, Ctrl elsewhere."""
    return _normalise_key("ctrl")


def _hotkey(*keys) -> str:
    _require_pyautogui()
    if _desktop_stopped():
        return _stop_message("keyboard shortcut")
    native_keys = tuple(_normalise_key(key) for key in keys)
    if _desktop_stopped():
        return _stop_message("keyboard shortcut")
    pyautogui.hotkey(*native_keys)
    return f"Hotkey: {'+'.join(native_keys)}"


def _press(key: str) -> str:
    _require_pyautogui()
    if _desktop_stopped():
        return _stop_message("key press")
    native_key = _normalise_key(key)
    if _desktop_stopped():
        return _stop_message("key press")
    pyautogui.press(native_key)
    return f"Pressed: {native_key}"


def _scroll(direction: str = "down", amount: int = 3) -> str:
    _require_pyautogui()
    if _desktop_stopped():
        return _stop_message("scroll")
    vertical   = direction in ("up", "down")
    amount     = max(1, min(60, abs(int(amount))))
    # `amount` is wheel notches. pyautogui counts 1/120 of a notch on Windows and
    # whole notches elsewhere, so "scroll 3" moved the page by nothing on Windows.
    units      = amount * 120 if sys.platform == "win32" else amount
    clicks     = units if direction in ("up", "right") else -units
    pyautogui.scroll(clicks) if vertical else pyautogui.hscroll(clicks)
    return f"Scrolled {direction} ×{amount}"


def _move(x: int, y: int, duration: float = 0.3) -> str:
    _require_pyautogui()
    if _desktop_stopped():
        return _stop_message("mouse movement")
    pyautogui.moveTo(x, y, duration=duration)
    return f"Mouse → ({x}, {y})"


def _drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5) -> str:
    _require_pyautogui()
    if _desktop_stopped():
        return _stop_message("drag")
    pyautogui.moveTo(x1, y1, duration=0.35)
    if _desktop_stopped():
        return _stop_message("drag")
    duration = max(0.24, min(10.0, float(duration)))
    steps = max(2, min(40, int(round(duration / 0.12))))
    pressed = False
    try:
        pyautogui.mouseDown(button="left")
        pressed = True
        for index in range(1, steps + 1):
            if _desktop_stopped():
                return _stop_message("drag")
            ratio = index / steps
            x = round(x1 + (x2 - x1) * ratio)
            y = round(y1 + (y2 - y1) * ratio)
            pyautogui.moveTo(x, y, duration=duration / steps)
    finally:
        if pressed:
            try:
                pyautogui.mouseUp(button="left")
            except Exception:
                pass
    return f"Dragged ({x1},{y1}) → ({x2},{y2})"


def _clipboard_get() -> str:
    if _require_pyperclip():
        return pyperclip.paste()
    _hotkey("ctrl", "c")
    time.sleep(0.2)
    return "(copied — pyperclip unavailable for read)"


def _clipboard_paste(text: str) -> str:
    if _require_pyperclip():
        pyperclip.copy(text)
        time.sleep(0.1)
        _require_pyautogui()
        pyautogui.hotkey(_shortcut_modifier(), "v")
        return f"Pasted: {text[:60]}{'…' if len(text) > 60 else ''}"
    return "pyperclip not available"


def _screenshot(save_path: str | None = None) -> str:
    _require_pyautogui()
    path = _safe_screenshot_path(save_path)
    img  = pyautogui.screenshot()
    img.save(str(path))
    return f"Screenshot saved: {path}"


def _clear_field() -> str:
    _require_pyautogui()
    pyautogui.hotkey(_shortcut_modifier(), "a")
    time.sleep(0.1)
    pyautogui.press("delete")
    return "Field cleared"

def _minimize_jarvis_window() -> str:
    """Minimize only a visible top-level window owned by this JARVIS process."""
    if platform.system() != "Windows":
        return "minimize_jarvis is currently supported on Windows only."
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        own_pid = os.getpid() if "os" in globals() else __import__("os").getpid()
        matches = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if int(pid.value) == own_pid:
                title_len = user32.GetWindowTextLengthW(hwnd)
                title_buf = ctypes.create_unicode_buffer(title_len + 1)
                user32.GetWindowTextW(hwnd, title_buf, title_len + 1)
                if user32.GetWindow(hwnd, 4) == 0:  # no owner; main top-level window
                    matches.append((hwnd, title_buf.value))
            return True
        user32.EnumWindows(callback_type(visit), 0)
        if not matches:
            return "JARVIS window not found; no other window was changed."
        hwnd, title = max(matches, key=lambda item: user32.GetWindowTextLengthW(item[0]))
        user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        time.sleep(0.25)
        if user32.IsIconic(hwnd):
            return f"JARVIS minimized: {title or 'main window'}."
        return "JARVIS minimize was requested but could not be verified."
    except Exception as exc:
        return f"Could not minimize JARVIS: {exc}"


def _focus_window(title: str) -> str:
    os_name = _get_os()

    if os_name == "windows":
        try:
            script = f'(New-Object -ComObject WScript.Shell).AppActivate("{title}")'
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, timeout=5, **_WIN_HIDE,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (Windows) failed: {e}"

    if os_name == "mac":
        script = (
            f'tell application "System Events" to '
            f'set frontmost of (first process whose name contains "{title}") to true'
        )
        try:
            subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (macOS) failed: {e}"

    if os_name == "linux":
        try:
            result = subprocess.run(
                ["wmctrl", "-a", title],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
        except FileNotFoundError:
            pass
        try:
            result = subprocess.run(
                ["xdotool", "search", "--name", title, "windowactivate"],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except FileNotFoundError:
            return "focus_window (Linux) requires wmctrl or xdotool"
        except Exception as e:
            return f"focus_window (Linux) failed: {e}"

    return f"focus_window: unknown OS '{os_name}'"

def _close_app(app_name: str, confirmed_index: int | None = None) -> str:
    """Close the application the user named — that one, and never this one.

    THE BUG THIS REPLACES
        `computer_settings.close_app` was two lines:

            if _OS == "Darwin": pyautogui.hotkey("command", "q")
            else:               pyautogui.hotkey("alt", "f4")

        No target. It sent Alt+F4 to whatever window had focus, and while
        somebody is talking to the assistant the window with focus is very
        often the assistant — which is why people reported that asking it to
        close an app closed JARVIS itself. It also returned nothing at all, so
        the model announced a success it had no information about.

        The keystroke is not fixable by aiming it better. "The focused window"
        is the wrong idea: the user named an application, so the application is
        what should be found and asked to close.

    HOW THIS ONE BEHAVES
        * The name is matched against what is actually RUNNING — no list of
          applications, so anything on any machine in any country works.
        * The assistant's own process tree is never a candidate. When the only
          thing matching is the assistant, that is said out loud rather than
          obeyed.
        * Two equally good matches is a question, not a coin toss. Closing the
          wrong window loses somebody's unsaved work.
        * It asks politely — WM_CLOSE on Windows, SIGTERM elsewhere — so an
          application with unsaved changes gets to say so, and it NEVER
          escalates to a kill.
        * It then checks whether the process is gone, and answers `done` only
          if it is.
    """
    app_name = (app_name or "").strip()
    if not app_name:
        return outcome.failed("close_app", "no application name was given")

    if not appidentity._PSUTIL:
        return outcome.failed(
            "close_app",
            "psutil is not installed, so running applications cannot be found "
            "- run: pip install psutil",
            app=app_name,
        )

    matches = appidentity.running(app_name)

    if not matches:
        # Nothing, or nothing that is not us. Telling those two apart matters:
        # "it is not running" and "the only thing by that name is me" need
        # completely different sentences.
        including_self = appidentity.running(app_name, include_self=True)
        if any(m.is_self for m in including_self):
            return outcome.failed(
                "close_app",
                "the only thing matching that name is the assistant itself, "
                "and it will not close itself - if the user really wants the "
                "assistant closed they should close its window themselves",
                app=app_name,
            )
        return outcome.failed(
            "close_app",
            "no running application matches that name - it may already be "
            "closed, or be running under a different name",
            app=app_name,
        )

    # Group by process NAME, because twenty `opera.exe` are one application
    # with nineteen helpers, not twenty applications — and closing "Opera"
    # means all of them. `matches` is already best-first, so insertion order
    # here ranks the groups.
    by_name: dict[str, list] = {}
    for match in matches:
        by_name.setdefault(match.label, []).append(match)

    ranked = list(by_name.items())          # [(name, [matches...]), ...]
    target_name, group = ranked[0]

    # Two DIFFERENT applications that answer equally well is a question, not a
    # coin toss. Only when they tie: "discord" beating "discordcanary" on an
    # exact match is a clear winner and interrupting the user to confirm it
    # would be the assistant refusing to do an unambiguous thing.
    if len(ranked) > 1 and not confirmed_index:
        best_score = group[0].score
        tied = [name for name, ms in ranked if ms[0].score == best_score]
        if len(tied) > 1:
            return outcome.ask(
                "close_app",
                f"more than one application matches '{app_name}' equally well: "
                f"{', '.join(tied[:4])} - which one should be closed?",
                app=app_name, candidates=len(tied),
            )
        print(f"[ComputerControl] close_app: '{app_name}' -> {target_name} "
              f"(also matched: {', '.join(n for n, _ in ranked[1:5])})")

    closed, still_open, reason = 0, 0, ""
    for match in group:
        gone, detail = appidentity.request_close(match)
        if gone:
            closed += 1
        else:
            still_open += 1
            reason = reason or detail

    if closed and not still_open:
        return outcome.done(
            "close_app", app=app_name, closed=target_name,
            processes=closed, verified=True,
        )

    if closed and still_open:
        # Partly gone. Common and benign for multi-process applications: the
        # window is shut and a background helper is taking its time. Said as
        # `unverified` because that is exactly what it is.
        return outcome.unverified(
            "close_app",
            f"{closed} of {closed + still_open} processes closed; the rest are "
            f"still running - {reason}",
            app=app_name, closed=target_name,
        )

    return outcome.failed(
        "close_app", reason or "the application did not close",
        app=app_name, matched=target_name,
    )


def _screen_pixel_to_mouse(px: int, py: int, image_width: int, image_height: int,
                           monitor: dict, pixels_per_mouse_unit: float,
                           virtual: dict) -> tuple[int, int] | None:
    """Convert a point in a monitor screenshot to absolute desktop mouse units."""
    try:
        scale = float(pixels_per_mouse_unit)
        if scale <= 0 or not (0 <= int(px) < int(image_width)
                              and 0 <= int(py) < int(image_height)):
            return None
        x = int(round(int(monitor["left"]) + int(px) / scale))
        y = int(round(int(monitor["top"]) + int(py) / scale))
        if (int(virtual["left"]) <= x < int(virtual["left"]) + int(virtual["width"])
                and int(virtual["top"]) <= y < int(virtual["top"]) + int(virtual["height"])):
            return x, y
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    return None


def _prepare_visual_screen():
    """Hide JARVIS before visual search, even when another window is foreground.

    JARVIS can be an always-on-top overlay while Windows still reports Chrome
    as the foreground process. Checking only `view.source == 'self'` therefore
    leaves our own HUD covering the target and sends a perfectly plausible
    click to the wrong window. Minimize our own visible top-level window first,
    then take a fresh view so monitor selection and coordinates are current.
    """
    from core import screenview
    current = screenview.look(allow_ocr=False)
    minimized = _minimize_jarvis_window()
    if minimized.startswith("JARVIS minimized:"):
        time.sleep(0.35)
        return screenview.look(allow_ocr=False)
    if current.source == "self":
        print(f"[ComputerControl] {minimized}")
        return None
    return current


def _screen_find(description: str) -> tuple[int, int] | None:
    api_key = _get_api_key()
    if not api_key:
        print("[ComputerControl] ⚠️ No API key for screen_find")
        return None

    try:
        from google import genai
        from google.genai import types as gtypes

        _require_pyautogui()
        from core import screenview
        # Always clear a visible JARVIS overlay first; foreground app detection
        # alone misses always-on-top windows owned by JARVIS.
        current = _prepare_visual_screen()
        if current is None:
            return None

        # Capture the monitor containing the foreground window, not always the
        # primary display. The capture also measures pixel/mouse scaling for
        # this exact monitor, including mixed-DPI desktops.
        monitor = screenview.monitor_rect(current)
        img, monitor, pixels_per_mouse_unit = screenview.capture(monitor)
        w, h = img.size
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        image_bytes = buf.getvalue()

        prompt = (
            f"This is a screenshot of a {w}×{h} pixel screen. "
            f"Locate the UI element described as: '{description}'. "
            f"Reply with ONLY the center coordinates as: x,y "
            f"If the element is not visible, reply: NOT_FOUND"
        )

        from core import gemini
        response = gemini.call(
            [gtypes.Part.from_bytes(data=image_bytes, mime_type="image/png"), prompt],
            # A visual lookup is an interactive desktop step, not a background
            # research job. Try one fast REST rung and return quickly instead of
            # walking the entire model ladder while the user waits for a click.
            tier="gemini-3.5-flash-lite", timeout_ms=10_000, max_attempts=1,
        )
        if response is None:
            return None

        text = (response.text or "").strip()
        if "NOT_FOUND" in text.upper():
            return None

        match = re.search(r"(\d+)\s*,\s*(\d+)", text)
        if match:
            px, py = int(match.group(1)), int(match.group(2))
            point = _screen_pixel_to_mouse(
                px, py, w, h, monitor, pixels_per_mouse_unit,
                screenview.virtual_rect(),
            )
            if point is not None:
                return point
            print(f"[ComputerControl] screen_find returned invalid point: {px},{py} for image {w}x{h}")
            return None

    except Exception as e:
        print(f"[ComputerControl] ⚠️ screen_find failed: {e}")

    return None

def computer_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    Dispatch table for all computer control actions.

    parameters keys (all optional unless noted):
      action        : (required) one of the actions listed below
      text          : text to type or paste
      x, y          : screen coordinates
      button        : 'left' | 'right' (default: left)
      keys          : hotkey string; ctrl/cmd aliases adapt to the host OS
      key           : single key name, e.g. 'enter'
      direction     : 'up' | 'down' | 'left' | 'right'
      amount        : scroll amount (default: 3)
      seconds       : wait duration
      title         : window title fragment for focus_window
      description   : natural-language element description for screen_find/click
      type          : data type for random_data
      field         : memory field name for user_data
      clear_first   : bool, clear field before typing (default: true)
      path          : save path for screenshot (must be inside home dir)

    Actions:
      type          — type text at cursor
      smart_type    — clear field + type (clipboard-backed)
      click         — left click
      double_click  — double left click
      right_click   — right click
      move          — move mouse
      drag          — click-drag between two points
      hotkey        — key combination
      press         — single key
      scroll        — scroll the wheel
      copy          — read clipboard
      paste         — write + paste clipboard
      screenshot    — capture screen (safe path only)
      wait          — sleep N seconds
      clear_field   — select-all + delete
      focus_window  — bring window to foreground
      screen_find   — AI element finder (returns x,y)
      screen_click  — AI element finder + click
      random_data   — generate fake form data
      user_data     — pull real data from memory
    """
    params = parameters or {}
    action = params.get("action", "").lower().strip()

    if not action:
        return "No action specified for computer_control."

    try:
        from core.desktop_control import is_stopped
        read_only_actions = {"copy", "screenshot", "screen_find", "random_data", "user_data"}
        if is_stopped() and action not in read_only_actions:
            return "DESKTOP_EMERGENCY_STOP: computer input is paused. Resume explicitly before another action."
    except Exception:
        pass

    if player:
        # Terminal, not the HUD: the activity log is for the conversation and
        # for problems, not a receipt for every keystroke. See
        # core/outcome.is_problem().
        print(f"[ComputerControl] {action}")

    print(f"[ComputerControl] ▶ {action}  {params}")

    try:

        if action == "type":
            return _type(params.get("text", ""))

        if action == "smart_type":
            return _smart_type(
                params.get("text", ""),
                clear_first=params.get("clear_first", True),
            )

        if action in ("click", "left_click", "double_click", "right_click"):
            target_description = str(params.get("description") or "").strip()
            if not target_description:
                return ("CLICK_BLOCKED: describe the visible target in 'description' "
                        "so JARVIS can apply its purchase restriction before clicking.")
            if _purchase_label(target_description):
                return "PURCHASE_BLOCKED: JARVIS cannot click purchase, checkout or payment controls."
            if action == "double_click":
                return _click(params.get("x"), params.get("y"), "left", 2)
            if action == "right_click":
                return _click(params.get("x"), params.get("y"), "right", 1)
            return _click(params.get("x"), params.get("y"), "left", 1)

        if action == "move":
            return _move(int(params.get("x", 0)), int(params.get("y", 0)))

        if action == "drag":
            return _drag(
                int(params.get("x1", 0)), int(params.get("y1", 0)),
                int(params.get("x2", 0)), int(params.get("y2", 0)),
            )

        if action == "hotkey":
            raw  = params.get("keys", "")
            keys = [k.strip() for k in raw.split("+")] if isinstance(raw, str) else raw
            return _hotkey(*keys)

        if action == "press":
            return _press(params.get("key", "enter"))

        if action == "scroll":
            return _scroll(
                direction=params.get("direction", "down"),
                amount=int(params.get("amount", 3)),
            )

        if action == "copy":
            return _clipboard_get()

        if action == "paste":
            return _clipboard_paste(params.get("text", ""))

        if action == "screenshot":
            return _screenshot(params.get("path"))

        if action == "screen_find":
            coords = _screen_find(params.get("description", ""))
            return f"{coords[0]},{coords[1]}" if coords else "NOT_FOUND"

        if action == "screen_click":
            desc = str(params.get("description", "")).strip()
            if _purchase_label(desc):
                return "PURCHASE_BLOCKED: JARVIS cannot click purchase, checkout or payment controls."
            coords = _screen_find(desc)
            if coords:
                time.sleep(0.2)
                delivered = _click(x=coords[0], y=coords[1])
                if "failed" in str(delivered).casefold() or "error" in str(delivered).casefold():
                    return f"ACTION_FAILED: visual target {desc!r} at {coords}: {delivered}"
                # A delivered mouse event is not proof that the application
                # accepted it. Read the desktop again and report the observed
                # foreground window, leaving the agent to verify the requested
                # postcondition rather than claiming the task is complete.
                try:
                    from core import screenview
                    after = screenview.wait_stable(timeout_s=2.0, budget_s=0.6)
                    observed = f"foreground={after.app!r}, title={after.title!r}, source={after.source}"
                except Exception as verify_error:
                    observed = f"screen re-read unavailable: {verify_error}"
                return (
                    f"ACTION_DELIVERED_NOT_VERIFIED: visual click for {desc!r} "
                    f"at {coords}. {observed}. Inspect the new screen and confirm "
                    "the requested result before reporting completion."
                )
            return f"NOT_FOUND: visual target was not located: '{desc}'. No click was sent."

        if action == "wait":
            secs = max(0.0, min(float(params.get("seconds", 1.0)), 30.0))
            deadline = time.monotonic() + secs
            while time.monotonic() < deadline:
                try:
                    from core.desktop_control import is_stopped
                    if is_stopped():
                        return "DESKTOP_EMERGENCY_STOP: wait interrupted; no further input was sent."
                except Exception:
                    pass
                time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
            return f"Waited {secs}s"

        if action == "clear_field":
            return _clear_field()

        if action == "focus_window":
            return _focus_window(params.get("title", ""))

        if action in {"minimize_jarvis", "hide_jarvis"}:
            return _minimize_jarvis_window()

        if action in ("close_app", "close_application", "quit_app"):
            return _close_app(
                params.get("app_name") or params.get("text") or "",
                confirmed_index=params.get("confirmed"),
            )

        if action == "random_data":
            dt     = params.get("type", "name")
            result = _random_data(dt)
            print(f"[ComputerControl] 🎲 random {dt} → {result}")
            return result

        if action == "user_data":
            field   = params.get("field", "name")
            profile = _user_profile()
            value   = profile.get(field, "")
            if not value:
                value = _random_data(field)
                print(f"[ComputerControl] ⚠️ No '{field}' in memory, using random: {value}")
            return value

        return f"Unknown action: '{action}'"

    except Exception as e:
        print(f"[ComputerControl] ❌ {action}: {e}")
        return f"computer_control '{action}' failed: {e}"


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "computer_control",
    "description": (
        "Full desktop control after the user's one-time desktop_access grant: "
        "move/click/double-click/right-click/drag the mouse, type, press keys, use "
        "hotkeys, scroll, inspect screenshots and find visible elements. For a "
        "multi-step desktop task, start_perception_stream(mode='screen') first to "
        "observe the changes at one frame per second, verify progress, and stop the "
        "stream immediately when done. Do not start background observation when no "
        "desktop task is active. Before any visual search, if JARVIS itself is covering the target, "
        "call action='minimize_jarvis' and verify it is minimized. screen_find and "
        "screen_click use a fresh full screenshot and visual location; screen_click "
        "re-reads the foreground after acting and must be followed by verification. "
        "Use action='close_app' with 'app_name' whenever the user asks to "
        "close, quit or exit a program - 'close Spotify', 'quit Chrome'. "
        "Always name the application in 'app_name'; there is no action that "
        "closes 'whatever is in front', because that is usually the assistant. "
        "To OPEN an application use the open_app tool instead. "
        "Read the status the tool returns: 'done' means it was confirmed, "
        "'unverified' means it was requested and could NOT be confirmed - say "
        "so rather than claiming success - and 'ask' means nothing was done "
        "and the question must go to the user first."
    ),
    # Used in place of `description` only when a small model is on a tool
    # budget - Gemini still gets the full text. See providers/schema.py.
    "brief": (
        "Controls the computer: type, click, hotkeys, scroll, screenshots, and close_app to close a named application (put its name in 'app_name'). Use open_app to open one."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "type | smart_type | click | double_click | right_click | hotkey | press | scroll | move | copy | paste | screenshot | wait | clear_field | focus_window | minimize_jarvis | close_app | screen_find | screen_click | random_data | user_data"
            },
            "app_name": {
                "type": "STRING",
                "description": (
                    "For close_app: the application to close, named as the "
                    "user said it. Any application running on the machine "
                    "works - there is no fixed list. Never leave this empty."
                )
            },
            "confirmed": {
                "type": "BOOLEAN",
                "description": (
                    "For close_app: set true only after the tool asked which "
                    "application was meant AND the user answered. Pass their "
                    "answer in 'app_name'."
                )
            },
            "text": {
                "type": "STRING",
                "description": "Text to type or paste"
            },
            "x": {
                "type": "INTEGER",
                "description": "X coordinate"
            },
            "y": {
                "type": "INTEGER",
                "description": "Y coordinate"
            },
            "keys": {
                "type": "STRING",
                "description": "Key combination, e.g. 'ctrl+c'. The shortcut modifier is mapped to Command on macOS and Ctrl on Windows/Linux."
            },
            "key": {
                "type": "STRING",
                "description": "Single key or modifier alias e.g. 'enter', 'ctrl', 'cmd'. Platform shortcut aliases are mapped to the native key."
            },
            "direction": {
                "type": "STRING",
                "description": "up | down | left | right"
            },
            "amount": {
                "type": "INTEGER",
                "description": "Scroll amount (default: 3)"
            },
            "seconds": {
                "type": "NUMBER",
                "description": "Seconds to wait"
            },
            "title": {
                "type": "STRING",
                "description": "Window title for focus_window"
            },
            "description": {
                "type": "STRING",
                "description": "Describe the visible target for screen_find/screen_click and every coordinate click; used to block purchase/checkout controls."
            },
            "type": {
                "type": "STRING",
                "description": "Data type for random_data"
            },
            "field": {
                "type": "STRING",
                "description": "Field for user_data: name|email|city"
            },
            "clear_first": {
                "type": "BOOLEAN",
                "description": "Clear field before typing (default: true)"
            },
            "path": {
                "type": "STRING",
                "description": "Save path for screenshot"
            }
        },
        "required": [
            "action"
        ]
    },
    "handler": computer_control,
}
