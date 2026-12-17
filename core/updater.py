"""Verified, opt-in Windows self-updates from official GitHub Releases.

The updater never replaces files itself. It downloads the published Inno Setup
installer, verifies GitHub's SHA-256 asset digest, and asks Inno Setup to perform
the upgrade so user memory, credentials and settings remain outside the payload.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


REPOSITORY = "blaackwood/JARVIS"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
USER_AGENT = "JARVIS-Updater/1"
CHECK_INTERVAL_SECONDS = 12 * 60 * 60
MAX_INSTALLER_BYTES = 1_500_000_000
_ALLOWED_REDIRECT_HOSTS = {
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}
_VERSION_PATTERN = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_SHA256_PATTERN = re.compile(r"^sha256:([0-9a-fA-F]{64})$")


class UpdateError(RuntimeError):
    """A release could not be trusted, downloaded or started."""


class UpdateCancelled(UpdateError):
    """The user cancelled an update download."""


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    tag_name: str
    installer_url: str
    sha256: str
    size: int
    release_url: str
    release_notes: str = ""


def _version_tuple(value: str) -> tuple[int, int, int]:
    match = _VERSION_PATTERN.fullmatch(str(value or "").strip())
    if not match:
        raise UpdateError(f"Invalid JARVIS version: {value!r}")
    return tuple(int(part) for part in match.groups())


def is_newer_version(candidate: str, current: str) -> bool:
    """Return True only for a strictly newer stable semantic version."""
    return _version_tuple(candidate) > _version_tuple(current)


def _state_path() -> Path:
    root = os.environ.get("LOCALAPPDATA")
    if root:
        return Path(root) / "JARVIS" / "update-state.json"
    return Path.home() / ".jarvis" / "update-state.json"


def _download_dir() -> Path:
    root = os.environ.get("LOCALAPPDATA")
    if root:
        return Path(root) / "JARVIS" / "updates"
    return Path(tempfile.gettempdir()) / "JARVIS" / "updates"


def _read_last_check(path: Path) -> float:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return float(payload.get("last_successful_check", 0))
    except (OSError, ValueError, TypeError, AttributeError, json.JSONDecodeError):
        return 0.0


def _write_last_check(path: Path, timestamp: float) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps({"last_successful_check": timestamp}, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    except OSError:
        # Update checks must never prevent JARVIS from starting.
        pass


def _open(request: Request, *, timeout: float, opener=None):
    return (opener or urlopen)(request, timeout=timeout)


def check_for_update(
    current_version: str,
    *,
    force: bool = False,
    now: float | None = None,
    opener=None,
) -> UpdateInfo | None:
    """Check the latest stable release; cache successful checks for 12 hours.

    Network and malformed-release failures raise UpdateError so callers can
    distinguish "already current" from "could not check".
    """
    current = _version_tuple(current_version)
    timestamp = time.time() if now is None else float(now)
    state = _state_path()
    if not force and timestamp - _read_last_check(state) < CHECK_INTERVAL_SECONDS:
        return None

    request = Request(
        LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with _open(request, timeout=12, opener=opener) as response:
            release = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise UpdateError(f"Could not check GitHub Releases: {exc}") from exc

    if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
        raise UpdateError("GitHub did not return a stable JARVIS release.")

    tag = str(release.get("tag_name") or "")
    latest = _version_tuple(tag)
    if latest <= current:
        _write_last_check(state, timestamp)
        return None

    assets = release.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("The latest release has no valid asset list.")
    installer = next(
        (asset for asset in assets
         if isinstance(asset, dict) and asset.get("name") == "JARVIS-Setup.exe"),
        None,
    )
    if installer is None:
        raise UpdateError("The latest release does not include JARVIS-Setup.exe.")

    asset_url = str(installer.get("browser_download_url") or "")
    parsed_url = urlsplit(asset_url)
    if parsed_url.scheme != "https" or parsed_url.hostname != "github.com":
        raise UpdateError("The installer URL is not an official HTTPS GitHub release URL.")

    digest_match = _SHA256_PATTERN.fullmatch(str(installer.get("digest") or ""))
    if digest_match is None:
        raise UpdateError("GitHub did not provide a SHA-256 digest for the installer.")

    try:
        size = int(installer.get("size") or 0)
    except (TypeError, ValueError) as exc:
        raise UpdateError("The installer size reported by GitHub is invalid.") from exc
    if size <= 0 or size > MAX_INSTALLER_BYTES:
        raise UpdateError("The installer size is outside the permitted range.")

    _write_last_check(state, timestamp)
    return UpdateInfo(
        version=".".join(str(part) for part in latest),
        tag_name=tag,
        installer_url=asset_url,
        sha256=digest_match.group(1).lower(),
        size=size,
        release_url=str(release.get("html_url") or f"https://github.com/{REPOSITORY}/releases/tag/{tag}"),
        release_notes=str(release.get("body") or "")[:6000],
    )


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_release_installer(
    info: UpdateInfo,
    *,
    destination_dir: Path | str | None = None,
    progress: Callable[[int], None] | None = None,
    cancel_event: threading.Event | None = None,
    opener=None,
) -> Path:
    """Download the official setup, enforce size limits and verify SHA-256."""
    if _version_tuple(info.version) < (0, 0, 1):
        raise UpdateError("The release version is invalid.")
    if _version_tuple(info.tag_name) != _version_tuple(info.version):
        raise UpdateError("The release tag and version do not match.")
    parsed_url = urlsplit(info.installer_url)
    expected_path = (
        f"/{REPOSITORY}/releases/download/{info.tag_name}/JARVIS-Setup.exe"
    )
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != "github.com"
        or parsed_url.port not in (None, 443)
        or parsed_url.username
        or parsed_url.password
        or parsed_url.path != expected_path
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise UpdateError("Refusing to download from a non-official JARVIS release URL.")
    if not re.fullmatch(r"[0-9a-f]{64}", info.sha256):
        raise UpdateError("The release SHA-256 digest is invalid.")
    if info.size <= 0 or info.size > MAX_INSTALLER_BYTES:
        raise UpdateError("The installer size is outside the permitted range.")

    directory = Path(destination_dir) if destination_dir is not None else _download_dir()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"JARVIS-Setup-{info.version}.exe"
    partial = target.with_suffix(target.suffix + ".part")

    if target.is_file():
        try:
            if target.stat().st_size == info.size and _file_sha256(target) == info.sha256:
                if progress:
                    progress(100)
                return target
        except OSError:
            pass
        target.unlink(missing_ok=True)

    request = Request(info.installer_url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    received = 0
    try:
        with _open(request, timeout=30, opener=opener) as response:
            final_url = urlsplit(str(response.geturl()))
            if final_url.scheme != "https" or final_url.hostname not in _ALLOWED_REDIRECT_HOSTS:
                raise UpdateError("GitHub redirected the installer to an untrusted host.")

            with partial.open("wb") as output:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise UpdateCancelled("The update download was cancelled.")
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > info.size or received > MAX_INSTALLER_BYTES:
                        raise UpdateError("The downloaded installer exceeded its expected size.")
                    output.write(chunk)
                    digest.update(chunk)
                    if progress:
                        progress(min(99, int(received * 100 / info.size)))

        if cancel_event is not None and cancel_event.is_set():
            raise UpdateCancelled("The update download was cancelled.")
        if received != info.size:
            raise UpdateError(
                f"The installer download is incomplete ({received} of {info.size} bytes)."
            )
        if digest.hexdigest() != info.sha256:
            raise UpdateError("The installer SHA-256 checksum does not match GitHub's digest.")

        os.replace(partial, target)
        if progress:
            progress(100)
        return target
    except Exception:
        partial.unlink(missing_ok=True)
        raise


def launch_installer(installer_path: Path | str):
    """Start Inno Setup in update mode; the installer relaunches JARVIS."""
    if sys.platform != "win32":
        raise UpdateError("Automatic installation is currently supported on Windows only.")
    path = Path(installer_path).resolve()
    if not path.is_file() or path.suffix.lower() != ".exe":
        raise UpdateError("The verified JARVIS installer could not be found.")

    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    try:
        return subprocess.Popen(
            [
                str(path),
                "/SILENT",
                "/SUPPRESSMSGBOXES",
                "/NORESTART",
                "/CLOSEAPPLICATIONS",
                "/JARVISUPDATE",
            ],
            cwd=str(path.parent),
            close_fds=True,
            creationflags=flags,
        )
    except OSError as exc:
        raise UpdateError(f"Could not start the JARVIS installer: {exc}") from exc
