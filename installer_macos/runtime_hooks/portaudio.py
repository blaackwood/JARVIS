"""Resolve the PortAudio dylib bundled inside JARVIS.app before sounddevice loads."""
from __future__ import annotations

import ctypes.util
import sys
from pathlib import Path

_original_find_library = ctypes.util.find_library


def _jarvis_find_library(name: str | None):
    if name and name.casefold() in {"portaudio", "libportaudio"}:
        candidates = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "libportaudio.2.dylib")
        executable = Path(sys.executable).resolve()
        for parent in executable.parents:
            if parent.name == "Contents":
                candidates.append(parent / "Frameworks" / "libportaudio.2.dylib")
                break
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return _original_find_library(name)


ctypes.util.find_library = _jarvis_find_library
