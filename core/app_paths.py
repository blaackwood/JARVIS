"""macOS-safe writable data directories for the frozen desktop application.

PyInstaller puts a macOS app's executable in Contents/MacOS and bundled
resources in Contents/Resources and native libraries in Contents/Frameworks. Neither is a place for
user settings or memory. The app therefore copies its shipped data files to
~/Library/Application Support/JARVIS on first launch and keeps mutable state
there across upgrades.
"""
from __future__ import annotations

import os
import platform
import plistlib
import shutil
import sys
from pathlib import Path

_APP_NAME = "JARVIS"
_REPLACE_ON_UPGRADE = (
    "actions",
    "core",
    "dashboard",
    "gui",
    "providers",
    "visual_novo",
)
_MERGE_ON_UPGRADE = {
    "agents": False,
    "config": False,
    "memory": False,
    "plugins": False,
    "tools": False,
    ".agents": False,
}
_USER_DATA_DIRS = (
    "config",
    "memory",
    "plugins",
    "agents",
    "reports",
    "cloud_state",
    "workspace",
    "uploads",
    ".agents",
    "tools",
    "ms-playwright",
)


def app_data_dir() -> Path:
    """Return the writable application root without changing Windows behavior."""
    if getattr(sys, "frozen", False):
        if platform.system() == "Darwin":
            path = Path.home() / "Library" / "Application Support" / _APP_NAME
        else:
            path = Path(sys.executable).resolve().parent
    else:
        path = Path(__file__).resolve().parent.parent
    if platform.system() == "Darwin" and getattr(sys, "frozen", False):
        path.mkdir(parents=True, exist_ok=True)
    return path


def _merge_tree(source: Path, destination: Path, *, overwrite: bool) -> None:
    """Merge a bundled directory while retaining user-created files."""
    if not source.is_dir():
        return
    destination.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        target = destination / item.name
        if item.is_dir() and not item.is_symlink():
            _merge_tree(item, target, overwrite=overwrite)
        elif overwrite or not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() or target.is_symlink():
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            shutil.copy2(item, target)


def _bundle_details() -> tuple[Path, str]:
    executable = Path(sys.executable).resolve()
    app_bundle = next(
        (parent for parent in executable.parents if parent.suffix == ".app"),
        None,
    )
    if app_bundle is None:
        raise RuntimeError("Could not locate JARVIS.app in the macOS bundle.")
    resources = app_bundle / "Contents" / "Resources"
    info_path = app_bundle / "Contents" / "Info.plist"
    with info_path.open("rb") as stream:
        info = plistlib.load(stream)
    version = str(info.get("CFBundleVersion") or info.get("CFBundleShortVersionString") or "0")
    return resources, version


def bootstrap_app_data() -> Path:
    """Install bundled resources into the user's writable Application Support.

    Safe to call on every launch. Code/data folders are refreshed only when the
    bundle build number changes; credentials, memories and custom skills survive.
    """
    if not (getattr(sys, "frozen", False) and platform.system() == "Darwin"):
        return app_data_dir()

    destination = app_data_dir()
    resources, version = _bundle_details()
    marker = destination / ".bundle-version"
    installed_version = marker.read_text(encoding="utf-8").strip() if marker.is_file() else ""

    if installed_version != version:
        for name in _REPLACE_ON_UPGRADE:
            source = resources / name
            if not source.is_dir():
                raise FileNotFoundError(f"JARVIS bundle is missing {name}/")
            target = destination / name
            if target.exists() or target.is_symlink():
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            shutil.copytree(source, target, symlinks=True)

        for name, overwrite in _MERGE_ON_UPGRADE.items():
            _merge_tree(resources / name, destination / name, overwrite=overwrite)

        bundled_main = resources / "main.py"
        if bundled_main.is_file():
            shutil.copy2(bundled_main, destination / "main.py")

        _merge_tree(resources / "ms-playwright", destination / "ms-playwright", overwrite=True)

        bundled_worker = resources / "JARVIS-Tasks"
        if bundled_worker.is_file():
            worker = destination / "JARVIS-Tasks"
            shutil.copy2(bundled_worker, worker)
            worker.chmod(worker.stat().st_mode | 0o111)

        marker.write_text(version + "\n", encoding="utf-8")

    for name in _USER_DATA_DIRS:
        (destination / name).mkdir(parents=True, exist_ok=True)

    return destination
