"""Verified, opt-in self-updates for Windows and macOS.

Windows and macOS prefer version-matched file-level delta packages and change
only the listed files inside the existing installation. The full Inno Setup
installer and macOS app ZIP remain available as fallbacks for skipped versions
or recovery. Package and per-file SHA-256 checks, path restrictions, staged
replacements and file-level rollback protect the update. Mutable user data is
excluded from delta operations.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import plistlib
import posixpath
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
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
_MAC_BUNDLE_ID = "com.blaackwood.jarvis"


class UpdateError(RuntimeError):
    """A release could not be trusted, downloaded or started."""


class UpdateCancelled(UpdateError):
    """The user cancelled an update download."""


class UpdateInterrupted(UpdateError):
    """The connection ended early; a partial file can be resumed safely."""


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    tag_name: str
    installer_url: str
    sha256: str
    size: int
    release_url: str
    release_notes: str = ""
    asset_name: str = "JARVIS-Setup.exe"
    package_kind: str = "full"
    from_version: str | None = None
    system: str = ""
    machine: str = ""


def _version_tuple(value: str) -> tuple[int, int, int]:
    match = _VERSION_PATTERN.fullmatch(str(value or "").strip())
    if not match:
        raise UpdateError(f"Invalid JARVIS version: {value!r}")
    return tuple(int(part) for part in match.groups())


def is_newer_version(candidate: str, current: str) -> bool:
    """Return True only for a strictly newer stable semantic version."""
    return _version_tuple(candidate) > _version_tuple(current)


def _mac_architecture(machine: str | None = None) -> str:
    value = (machine or platform.machine()).strip().lower()
    if value in {"arm64", "aarch64"}:
        return "arm64"
    if value in {"x86_64", "amd64"}:
        return "x86_64"
    raise UpdateError(f"Unsupported macOS architecture for JARVIS updates: {value or 'unknown'}")


def _asset_name_for_platform(
    system: str,
    version: str,
    machine: str | None = None,
) -> str:
    if system == "Windows":
        return "JARVIS-Setup.exe"
    if system == "Darwin":
        return f"JARVIS-{version}-macOS-{_mac_architecture(machine)}.zip"
    raise UpdateError(f"Automatic updates are not supported on {system}.")


def _delta_asset_name_for_platform(
    system: str,
    version: str,
    from_version: str,
    machine: str | None = None,
) -> str:
    if system == "Windows":
        return f"JARVIS-{version}-from-{from_version}-windows-x64.delta.zip"
    if system == "Darwin":
        arch = _mac_architecture(machine)
        return f"JARVIS-{version}-from-{from_version}-macOS-{arch}.delta.zip"
    raise UpdateError(f"Automatic updates are not supported on {system}.")


def _state_path() -> Path:
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "JARVIS" / "update-state.json"
    root = os.environ.get("LOCALAPPDATA")
    if root:
        return Path(root) / "JARVIS" / "update-state.json"
    return Path.home() / ".jarvis" / "update-state.json"


def _download_dir() -> Path:
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "JARVIS" / "updates"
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
    system: str | None = None,
    machine: str | None = None,
) -> UpdateInfo | None:
    """Check the latest stable release for this OS/architecture.

    Successful checks are cached for twelve hours. Network or malformed-release
    failures raise UpdateError so callers can distinguish an up-to-date app from
    a check that could not be completed.
    """
    current = _version_tuple(current_version)
    os_name = system or platform.system()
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

    version = ".".join(str(part) for part in latest)
    full_asset_name = _asset_name_for_platform(os_name, version, machine)
    base_version = ".".join(str(part) for part in current)
    delta_asset_name = _delta_asset_name_for_platform(
        os_name, version, base_version, machine
    )
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("The latest release has no valid asset list.")

    # Prefer a delta only when it was built from exactly this installed version.
    # The full installer/app ZIP stays available for skipped or older releases.
    installer = next(
        (asset for asset in assets
         if isinstance(asset, dict) and asset.get("name") == delta_asset_name),
        None,
    )
    package_kind = "delta" if installer is not None else "full"
    asset_name = delta_asset_name if installer is not None else full_asset_name
    if installer is None:
        installer = next(
            (asset for asset in assets
             if isinstance(asset, dict) and asset.get("name") == full_asset_name),
            None,
        )
    if installer is None:
        raise UpdateError(
            f"The latest release does not include an update package for this platform: {asset_name}."
        )

    asset_url = str(installer.get("browser_download_url") or "")
    parsed_url = urlsplit(asset_url)
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != "github.com"
        or parsed_url.port not in (None, 443)
        or parsed_url.username
        or parsed_url.password
        or parsed_url.path != f"/{REPOSITORY}/releases/download/{tag}/{asset_name}"
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise UpdateError("The installer URL is not an official HTTPS JARVIS release asset.")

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
        version=version,
        tag_name=tag,
        installer_url=asset_url,
        sha256=digest_match.group(1).lower(),
        size=size,
        release_url=str(release.get("html_url") or f"https://github.com/{REPOSITORY}/releases/tag/{tag}"),
        release_notes=str(release.get("body") or "")[:6000],
        asset_name=asset_name,
        package_kind=package_kind,
        from_version=base_version if package_kind == "delta" else None,
        system=os_name,
        machine=machine or platform.machine(),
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
    progress_detail: Callable[[int, int, float], None] | None = None,
    cancel_event: threading.Event | None = None,
    opener=None,
) -> Path:
    """Download the platform asset, enforce size limits and verify SHA-256."""
    if _version_tuple(info.version) < (0, 0, 1):
        raise UpdateError("The release version is invalid.")
    if _version_tuple(info.tag_name) != _version_tuple(info.version):
        raise UpdateError("The release tag and version do not match.")
    if Path(info.asset_name).name != info.asset_name or not info.asset_name.startswith("JARVIS-"):
        raise UpdateError("The release asset name is invalid.")

    parsed_url = urlsplit(info.installer_url)
    expected_path = (
        f"/{REPOSITORY}/releases/download/{info.tag_name}/{info.asset_name}"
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
    suffix = ".exe" if info.asset_name.endswith(".exe") else ".zip"
    target = directory / f"JARVIS-Update-{info.version}{suffix}"
    partial = target.with_suffix(target.suffix + ".part")

    if target.is_file():
        try:
            if target.stat().st_size == info.size and _file_sha256(target) == info.sha256:
                if info.package_kind == "delta":
                    from core.incremental_updater import validate_delta_archive
                    validate_delta_archive(
                        target, version=info.version,
                        from_version=info.from_version or "",
                        system=info.system or platform.system(),
                        machine=info.machine or None,
                    )
                if progress:
                    progress(100)
                if progress_detail:
                    progress_detail(info.size, info.size, 0.0)
                return target
        except OSError:
            pass
        target.unlink(missing_ok=True)

    # Resume a partially downloaded package when the CDN honours HTTP Range.
    offset = partial.stat().st_size if partial.is_file() else 0
    if offset > info.size:
        partial.unlink(missing_ok=True)
        offset = 0
    if offset == info.size and offset > 0:
        complete_digest = _file_sha256(partial)
        if complete_digest == info.sha256:
            if info.package_kind == "delta":
                from core.incremental_updater import validate_delta_archive
                validate_delta_archive(
                    partial, version=info.version,
                    from_version=info.from_version or "",
                    system=info.system or platform.system(),
                    machine=info.machine or None,
                )
            os.replace(partial, target)
            if progress:
                progress(100)
            if progress_detail:
                progress_detail(info.size, info.size, 0.0)
            return target
        partial.unlink(missing_ok=True)
        offset = 0
    headers = {"User-Agent": USER_AGENT}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = Request(info.installer_url, headers=headers)
    digest = hashlib.sha256()
    received = offset
    transfer_started = time.monotonic()
    try:
        with _open(request, timeout=30, opener=opener) as response:
            final_url = urlsplit(str(response.geturl()))
            if (
                final_url.scheme != "https"
                or final_url.hostname not in _ALLOWED_REDIRECT_HOSTS
                or final_url.username
                or final_url.password
            ):
                raise UpdateError("GitHub redirected the installer to an untrusted host.")

            status = getattr(response, "status", None)
            if status is None:
                getcode = getattr(response, "getcode", None)
                status = getcode() if callable(getcode) else 200
            if offset and status == 206:
                response_headers = getattr(response, "headers", None)
                content_range = response_headers.get("Content-Range", "") if response_headers is not None else ""
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", str(content_range).strip())
                if not match or int(match.group(1)) != offset or int(match.group(3)) != info.size:
                    raise UpdateError("The update server returned an invalid resume range.")
                with partial.open("rb") as existing:
                    for old_chunk in iter(lambda: existing.read(1024 * 1024), b""):
                        digest.update(old_chunk)
                mode = "ab"
            elif status == 200:
                mode = "wb"
                received = 0
                offset = 0
                digest = hashlib.sha256()
            else:
                raise UpdateError(f"The update server returned unexpected HTTP status {status}.")

            with partial.open(mode) as output:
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
                    if progress_detail:
                        elapsed = max(0.001, time.monotonic() - transfer_started)
                        progress_detail(received, info.size, max(0.0, (received - offset) / elapsed))

        if cancel_event is not None and cancel_event.is_set():
            raise UpdateCancelled("The update download was cancelled.")
        if received != info.size:
            raise UpdateInterrupted(
                f"The download was interrupted ({received} of {info.size} bytes). "
                "The partial file was kept; the next attempt will resume it."
            )
        if digest.hexdigest() != info.sha256:
            raise UpdateError("The installer SHA-256 checksum does not match GitHub's digest.")
        if info.package_kind == "delta":
            from core.incremental_updater import validate_delta_archive
            validate_delta_archive(
                partial, version=info.version,
                from_version=info.from_version or "",
                system=info.system or platform.system(),
                machine=info.machine or None,
            )

        os.replace(partial, target)
        if progress:
            progress(100)
        return target
    except (UpdateCancelled, UpdateInterrupted):
        raise
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise
    except Exception as exc:
        raise UpdateInterrupted(
            f"Connection interrupted after {received} of {info.size} bytes. "
            "The partial file was kept; the next attempt will resume it. "
            f"Details: {exc}"
        ) from exc


def _find_macos_app_bundle() -> Path:
    executable = Path(sys.executable).resolve()
    bundle = next(
        (parent for parent in executable.parents if parent.suffix == ".app"),
        None,
    )
    if bundle is None or not (bundle / "Contents" / "Info.plist").is_file():
        raise UpdateError("Could not locate the installed JARVIS.app bundle.")
    try:
        with (bundle / "Contents" / "Info.plist").open("rb") as stream:
            info = plistlib.load(stream)
    except Exception as exc:
        raise UpdateError(f"Could not inspect the installed JARVIS app bundle: {exc}") from exc
    if info.get("CFBundleIdentifier") != _MAC_BUNDLE_ID:
        raise UpdateError("The current app bundle identifier does not match JARVIS.")
    return bundle


def _validate_macos_archive(archive_path: Path, version: str) -> None:
    """Reject ZIP traversal and verify that it contains the expected JARVIS.app."""
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = archive.infolist()
            if not members:
                raise UpdateError("The macOS update archive is empty.")
            total_uncompressed = sum(member.file_size for member in members)
            if total_uncompressed > 3_000_000_000:
                raise UpdateError("The macOS update archive expands beyond the permitted size.")

            info_path = "JARVIS.app/Contents/Info.plist"
            names = set()
            for member in members:
                name = member.filename
                if not name or "\\" in name:
                    raise UpdateError("The macOS update archive contains an invalid path.")
                path = PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts:
                    raise UpdateError("The macOS update archive contains a path traversal entry.")
                if not path.parts or path.parts[0] not in {"JARVIS.app", "__MACOSX"}:
                    raise UpdateError("The macOS update archive contains an unexpected top-level entry.")
                mode = (member.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    link_target = archive.read(member).decode("utf-8", errors="strict")
                    if PurePosixPath(link_target).is_absolute():
                        raise UpdateError("The macOS update archive contains an absolute symbolic link.")
                    resolved_link = posixpath.normpath(posixpath.join(str(path.parent), link_target))
                    if resolved_link != "JARVIS.app" and not resolved_link.startswith("JARVIS.app/"):
                        raise UpdateError("The macOS update archive contains a symbolic link outside JARVIS.app.")
                names.add(name.rstrip("/"))

            if info_path not in names:
                raise UpdateError("The macOS update archive does not contain JARVIS.app/Contents/Info.plist.")

            bundle_info = plistlib.loads(archive.read(info_path))
    except UpdateError:
        raise
    except (OSError, UnicodeError, zipfile.BadZipFile, KeyError, plistlib.InvalidFileException, ValueError) as exc:
        raise UpdateError(f"The macOS update ZIP is invalid: {exc}") from exc

    if bundle_info.get("CFBundleIdentifier") != _MAC_BUNDLE_ID:
        raise UpdateError("The downloaded app bundle identifier does not match JARVIS.")
    if str(bundle_info.get("CFBundleShortVersionString") or "") != version:
        raise UpdateError("The downloaded macOS app bundle version does not match the release.")


def _apple_script_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _write_macos_update_scripts(
    archive_path: Path,
    app_bundle: Path,
    version: str,
    directory: Path,
) -> tuple[Path, Path]:
    """Create the post-exit installer and launcher scripts for macOS."""
    directory.mkdir(parents=True, exist_ok=True)
    install_script = directory / f"install-{version}.sh"
    runner_script = directory / f"apply-{version}.sh"
    log_path = directory / "update.log"
    target = app_bundle.resolve()

    install_contents = "\n".join([
        "#!/bin/bash",
        "set -euo pipefail",
        f"SOURCE={shlex.quote(str(archive_path.resolve()))}",
        f"TARGET={shlex.quote(str(target))}",
        f"VERSION={shlex.quote(version)}",
        'PARENT="$(/usr/bin/dirname "$TARGET")"',
        'TMP_DIR="$(/usr/bin/mktemp -d -t jarvis-update)"',
        'STAGED="$PARENT/.JARVIS.app.staged.$$"',
        'BACKUP="$PARENT/.JARVIS.app.backup.$$"',
        'cleanup() {',
        '  /bin/rm -rf "$TMP_DIR" "$STAGED" >/dev/null 2>&1 || true',
        '  if [ -e "$BACKUP" ]; then',
        '    if [ -e "$TARGET" ]; then /bin/rm -rf "$BACKUP" || true; else /bin/mv "$BACKUP" "$TARGET" || true; fi',
        '  fi',
        '}',
        "trap cleanup EXIT",
        '/usr/bin/ditto -x -k "$SOURCE" "$TMP_DIR"',
        'NEW_APP="$TMP_DIR/JARVIS.app"',
        'test -d "$NEW_APP"',
        'BUNDLE_ID="$(/usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "$NEW_APP/Contents/Info.plist")"',
        'BUNDLE_VERSION="$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$NEW_APP/Contents/Info.plist")"',
        'test "$BUNDLE_ID" = "com.blaackwood.jarvis"',
        'test "$BUNDLE_VERSION" = "$VERSION"',
        'test -d "$TARGET"',
        '/usr/bin/ditto "$NEW_APP" "$STAGED"',
        '/usr/bin/codesign --force --deep --sign - --timestamp=none "$STAGED"',
        '/usr/bin/codesign --verify --deep --strict "$STAGED"',
        '/bin/mv "$TARGET" "$BACKUP"',
        'if /bin/mv "$STAGED" "$TARGET"; then',
        '  /bin/rm -rf "$BACKUP" || true',
        "else",
        '  /bin/mv "$BACKUP" "$TARGET"',
        "  exit 1",
        "fi",
    ]) + "\n"

    install_script.write_text(install_contents, encoding="utf-8")
    install_script.chmod(0o700)

    install_command = f"/bin/bash {shlex.quote(str(install_script))} >> {shlex.quote(str(log_path))} 2>&1"
    apple_script = (
        f"do shell script {_apple_script_string(install_command)} "
        "with administrator privileges"
    )

    runner_contents = "\n".join([
        "#!/bin/bash",
        "set -u",
        'APP_PID="$1"',
        f"TARGET={shlex.quote(str(target))}",
        f"INSTALL_SCRIPT={shlex.quote(str(install_script))}",
        f"LOG={shlex.quote(str(log_path))}",
        'PARENT="$(/usr/bin/dirname "$TARGET")"',
        'while /bin/kill -0 "$APP_PID" 2>/dev/null; do /bin/sleep 0.5; done',
        'if [ -w "$PARENT" ]; then',
        '  /bin/bash "$INSTALL_SCRIPT" >> "$LOG" 2>&1',
        "  RESULT=$?",
        "else",
        f"  /usr/bin/osascript -e {shlex.quote(apple_script)} >> \"$LOG\" 2>&1",
        "  RESULT=$?",
        "fi",
        'if [ "$RESULT" -eq 0 ]; then',
        '  /usr/bin/open -a "$TARGET"',
        '  /usr/bin/osascript -e \'display notification "JARVIS was updated and restarted." with title "JARVIS"\' >/dev/null 2>&1 || true',
        "else",
        '  /usr/bin/osascript -e \'display alert "JARVIS update failed" message "The previous app was not intentionally removed. Check ~/Library/Application Support/JARVIS/updates/update.log for details."\' >/dev/null 2>&1 || true',
        "fi",
    ]) + "\n"

    runner_script.write_text(runner_contents, encoding="utf-8")
    runner_script.chmod(0o700)
    return install_script, runner_script


def launch_macos_update(
    archive_path: Path | str,
    version: str,
    *,
    app_bundle: Path | str | None = None,
    updates_dir: Path | str | None = None,
):
    """Install a verified JARVIS.app ZIP after this process exits.

    If the app lives in a protected directory such as /Applications, macOS
    prompts for administrator authorization before replacing the app bundle.
    """
    if sys.platform != "darwin":
        raise UpdateError("macOS app-bundle updates can only run on macOS.")
    if not _VERSION_PATTERN.fullmatch(version):
        raise UpdateError("The macOS update version is invalid.")

    archive = Path(archive_path).resolve()
    if not archive.is_file() or archive.suffix.lower() != ".zip":
        raise UpdateError("The verified JARVIS macOS update archive could not be found.")
    _validate_macos_archive(archive, version)

    bundle = Path(app_bundle).resolve() if app_bundle is not None else _find_macos_app_bundle()
    if bundle.suffix != ".app" or not (bundle / "Contents" / "Info.plist").is_file():
        raise UpdateError("The macOS update destination is not a valid app bundle.")

    directory = Path(updates_dir) if updates_dir is not None else _download_dir()
    _, runner_script = _write_macos_update_scripts(archive, bundle, version, directory)
    try:
        return subprocess.Popen(
            ["/bin/bash", str(runner_script), str(os.getpid())],
            cwd=str(directory),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )
    except OSError as exc:
        raise UpdateError(f"Could not start the macOS app updater: {exc}") from exc


def launch_installer(
    installer_path: Path | str,
    version: str | None = None,
    from_version: str | None = None,
    package_kind: str = "full",
    package_sha256: str | None = None,
):
    """Start a full native installer or apply a version-matched file delta."""
    path = Path(installer_path).resolve()
    if not path.is_file():
        raise UpdateError("The verified JARVIS update file could not be found.")

    if package_kind == "delta":
        if (
            not version or not from_version or path.suffix.lower() != ".zip"
            or not re.fullmatch(r"[0-9a-f]{64}", package_sha256 or "")
        ):
            raise UpdateError("The verified incremental update package, checksum or base version is missing.")
        from core.incremental_updater import (
            launch_macos_delta_update,
            launch_windows_delta_update,
        )
        if sys.platform == "win32":
            return launch_windows_delta_update(path, version, from_version, package_sha256 or "")
        if sys.platform == "darwin":
            return launch_macos_delta_update(path, version, from_version, package_sha256 or "")

    if sys.platform == "win32":
        if path.suffix.lower() != ".exe":
            raise UpdateError("The verified Windows installer could not be found.")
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

    if sys.platform == "darwin":
        if path.suffix.lower() != ".zip" or not version:
            raise UpdateError("The verified macOS JARVIS app archive or version is missing.")
        return launch_macos_update(path, version)

    raise UpdateError("Automatic installation is currently supported on Windows and macOS only.")
