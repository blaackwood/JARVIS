from __future__ import annotations

import hashlib
import json
import plistlib
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from core import updater


class FakeResponse:
    def __init__(self, body: bytes, url: str = "https://api.github.com/repos/blaackwood/JARVIS/releases/latest", status: int = 200, headers: dict | None = None):
        self._body = body
        self._offset = 0
        self._url = url
        self.status = status
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            result = self._body[self._offset:]
            self._offset = len(self._body)
            return result
        result = self._body[self._offset:self._offset + size]
        self._offset += len(result)
        return result

    def geturl(self) -> str:
        return self._url


def release_payload(installer_bytes: bytes, asset_name: str = "JARVIS-Setup.exe") -> dict:
    return {
        "tag_name": "v0.3.1",
        "draft": False,
        "prerelease": False,
        "html_url": "https://github.com/blaackwood/JARVIS/releases/tag/v0.3.1",
        "body": "Windows and macOS update",
        "assets": [{
            "name": asset_name,
            "browser_download_url": (
                "https://github.com/blaackwood/JARVIS/releases/download/"
                f"v0.3.1/{asset_name}"
            ),
            "size": len(installer_bytes),
            "digest": "sha256:" + hashlib.sha256(installer_bytes).hexdigest(),
        }],
    }


def test_semantic_version_comparison_accepts_only_newer_versions():
    assert updater.is_newer_version("0.3.1", "0.3.0")
    assert updater.is_newer_version("1.0.0", "0.99.99")
    assert not updater.is_newer_version("0.3.0", "0.3.0")
    assert not updater.is_newer_version("0.2.0", "0.3.0")
    with pytest.raises(updater.UpdateError):
        updater.is_newer_version("vNext", "0.3.0")


def test_platform_asset_names_match_architecture():
    assert updater._asset_name_for_platform("Windows", "0.3.1") == "JARVIS-Setup.exe"
    assert updater._asset_name_for_platform("Darwin", "0.3.1", "arm64") == "JARVIS-0.3.1-macOS-arm64.zip"
    assert updater._asset_name_for_platform("Darwin", "0.3.1", "aarch64") == "JARVIS-0.3.1-macOS-arm64.zip"
    assert updater._asset_name_for_platform("Darwin", "0.3.1", "x86_64") == "JARVIS-0.3.1-macOS-x86_64.zip"
    with pytest.raises(updater.UpdateError, match="Unsupported macOS architecture"):
        updater._asset_name_for_platform("Darwin", "0.3.1", "ppc")
    with pytest.raises(updater.UpdateError, match="not supported"):
        updater._asset_name_for_platform("Linux", "0.3.1")


def test_check_for_update_returns_verified_windows_release(tmp_path: Path):
    setup_bytes = b"sample installer payload"
    payload = release_payload(setup_bytes)
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        result = updater.check_for_update(
            "0.3.0",
            force=True,
            now=1000,
            opener=lambda *_args, **_kwargs: response,
            system="Windows",
        )

    assert result is not None
    assert result.version == "0.3.1"
    assert result.asset_name == "JARVIS-Setup.exe"
    assert result.sha256 == hashlib.sha256(setup_bytes).hexdigest()
    assert result.size == len(setup_bytes)
    assert result.installer_url.startswith("https://github.com/")
    assert result.release_url.endswith("/v0.3.1")


@pytest.mark.parametrize(
    ("machine", "asset_name"),
    [
        ("arm64", "JARVIS-0.3.1-macOS-arm64.zip"),
        ("aarch64", "JARVIS-0.3.1-macOS-arm64.zip"),
        ("x86_64", "JARVIS-0.3.1-macOS-x86_64.zip"),
        ("AMD64", "JARVIS-0.3.1-macOS-x86_64.zip"),
    ],
)
def test_check_for_update_selects_matching_macos_archive(tmp_path: Path, machine: str, asset_name: str):
    archive = b"sample macOS app archive"
    payload = release_payload(archive, asset_name)
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        result = updater.check_for_update(
            "0.3.0",
            force=True,
            now=1000,
            opener=lambda *_args, **_kwargs: response,
            system="Darwin",
            machine=machine,
        )
    assert result is not None
    assert result.asset_name == asset_name
    assert result.installer_url.endswith("/" + asset_name)
    assert result.sha256 == hashlib.sha256(archive).hexdigest()


def test_check_for_update_ignores_current_release(tmp_path: Path):
    payload = release_payload(b"setup")
    payload["tag_name"] = "v0.3.0"
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        result = updater.check_for_update(
            "0.3.0", force=True, now=1000,
            opener=lambda *_args, **_kwargs: response, system="Windows",
        )
    assert result is None


def test_check_for_update_rejects_untrusted_asset_url(tmp_path: Path):
    payload = release_payload(b"setup")
    payload["assets"][0]["browser_download_url"] = "https://example.com/JARVIS-Setup.exe"
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        with pytest.raises(updater.UpdateError, match="official HTTPS"):
            updater.check_for_update(
                "0.3.0", force=True, now=1000,
                opener=lambda *_args, **_kwargs: response, system="Windows",
            )


def test_check_for_update_requires_macos_asset_for_current_arch(tmp_path: Path):
    payload = release_payload(b"arm app", "JARVIS-0.3.1-macOS-arm64.zip")
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        with pytest.raises(updater.UpdateError, match="does not include an update package"):
            updater.check_for_update(
                "0.3.0", force=True, now=1000,
                opener=lambda *_args, **_kwargs: response,
                system="Darwin", machine="x86_64",
            )


def test_check_for_update_rejects_missing_digest(tmp_path: Path):
    payload = release_payload(b"setup")
    payload["assets"][0]["digest"] = None
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        with pytest.raises(updater.UpdateError, match="SHA-256"):
            updater.check_for_update(
                "0.3.0", force=True, now=1000,
                opener=lambda *_args, **_kwargs: response, system="Windows",
            )


def test_automatic_check_uses_twelve_hour_cache(tmp_path: Path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"last_successful_check": 950}), encoding="utf-8")
    with patch.object(updater, "_state_path", return_value=state):
        result = updater.check_for_update(
            "0.3.0", now=1000,
            opener=lambda *_args, **_kwargs: pytest.fail("network should not be used"),
            system="Windows",
        )
    assert result is None


def _update_info(content: bytes, asset_name: str = "JARVIS-Setup.exe") -> updater.UpdateInfo:
    return updater.UpdateInfo(
        version="0.3.1",
        tag_name="v0.3.1",
        installer_url=(
            "https://github.com/blaackwood/JARVIS/releases/download/"
            f"v0.3.1/{asset_name}"
        ),
        sha256=hashlib.sha256(content).hexdigest(),
        size=len(content),
        release_url="https://github.com/blaackwood/JARVIS/releases/tag/v0.3.1",
        asset_name=asset_name,
    )


def test_download_verifies_windows_installer_and_publishes_atomic_file(tmp_path: Path):
    content = b"trusted installer bytes"
    info = _update_info(content)
    response = FakeResponse(content, "https://release-assets.githubusercontent.com/JARVIS-Setup.exe")
    percentages = []
    result = updater.download_release_installer(
        info,
        destination_dir=tmp_path,
        progress=percentages.append,
        opener=lambda *_args, **_kwargs: response,
    )

    assert result.read_bytes() == content
    assert result.name == "JARVIS-Update-0.3.1.exe"
    assert percentages[-1] == 100
    assert not result.with_suffix(".exe.part").exists()


def test_download_verifies_macos_zip_archive(tmp_path: Path):
    content = b"trusted zipped JARVIS.app"
    asset_name = "JARVIS-0.3.1-macOS-arm64.zip"
    info = _update_info(content, asset_name)
    response = FakeResponse(content, "https://release-assets.githubusercontent.com/JARVIS-0.3.1-macOS-arm64.zip")
    result = updater.download_release_installer(
        info,
        destination_dir=tmp_path,
        opener=lambda *_args, **_kwargs: response,
    )
    assert result.read_bytes() == content
    assert result.name == "JARVIS-Update-0.3.1.zip"


def test_download_rejects_bad_digest_and_removes_partial_file(tmp_path: Path):
    content = b"tampered installer bytes"
    info = updater.UpdateInfo(
        version="0.3.1",
        tag_name="v0.3.1",
        installer_url="https://github.com/blaackwood/JARVIS/releases/download/v0.3.1/JARVIS-Setup.exe",
        sha256="0" * 64,
        size=len(content),
        release_url="https://github.com/blaackwood/JARVIS/releases/tag/v0.3.1",
    )
    response = FakeResponse(content, "https://release-assets.githubusercontent.com/JARVIS-Setup.exe")
    with pytest.raises(updater.UpdateError, match="SHA-256"):
        updater.download_release_installer(
            info,
            destination_dir=tmp_path,
            opener=lambda *_args, **_kwargs: response,
        )
    assert not list(tmp_path.glob("*.part"))


def test_download_cancellation_keeps_partial_file_for_resume(tmp_path: Path):
    import threading

    content = b"installer"
    info = _update_info(content)
    cancel = threading.Event()
    cancel.set()
    response = FakeResponse(content, "https://release-assets.githubusercontent.com/JARVIS-Setup.exe")
    with pytest.raises(updater.UpdateCancelled):
        updater.download_release_installer(
            info,
            destination_dir=tmp_path,
            cancel_event=cancel,
            opener=lambda *_args, **_kwargs: response,
        )
    partials = list(tmp_path.glob("*.part"))
    assert len(partials) == 1
    assert partials[0].read_bytes() == b""


def test_download_resumes_a_valid_partial_file(tmp_path: Path):
    content = b"trusted installer bytes for resume"
    info = _update_info(content)
    partial = tmp_path / "JARVIS-Update-0.3.1.exe.part"
    prefix = content[:12]
    partial.write_bytes(prefix)
    response = FakeResponse(
        content[len(prefix):],
        "https://release-assets.githubusercontent.com/JARVIS-Setup.exe",
        status=206,
        headers={"Content-Range": f"bytes {len(prefix)}-{len(content) - 1}/{len(content)}"},
    )
    requests = []
    def opener(request, **_kwargs):
        requests.append(request)
        return response

    result = updater.download_release_installer(
        info, destination_dir=tmp_path, opener=opener
    )
    assert result.read_bytes() == content
    assert requests[0].get_header("Range") == f"bytes={len(prefix)}-"
    assert not partial.exists()


def test_download_rejects_untrusted_redirect_host(tmp_path: Path):
    content = b"trusted installer bytes"
    info = _update_info(content)
    response = FakeResponse(content, "https://example.com/JARVIS-Setup.exe")
    with pytest.raises(updater.UpdateError, match="untrusted host"):
        updater.download_release_installer(
            info,
            destination_dir=tmp_path,
            opener=lambda *_args, **_kwargs: response,
        )
    assert not list(tmp_path.glob("*.part"))


def test_download_rejects_tag_version_mismatch(tmp_path: Path):
    info = updater.UpdateInfo(
        version="0.4.0",
        tag_name="v0.3.1",
        installer_url="https://github.com/blaackwood/JARVIS/releases/download/v0.3.1/JARVIS-Setup.exe",
        sha256="0" * 64,
        size=10,
        release_url="https://github.com/blaackwood/JARVIS/releases/tag/v0.3.1",
    )
    with pytest.raises(updater.UpdateError, match="tag and version"):
        updater.download_release_installer(info, destination_dir=tmp_path)


def test_malformed_update_cache_does_not_break_check(tmp_path: Path):
    cache = tmp_path / "state.json"
    cache.write_text("[]", encoding="utf-8")
    with patch.object(updater, "_state_path", return_value=cache):
        assert updater._read_last_check(cache) == 0.0


def test_macos_updater_scripts_wait_then_install_and_restart(tmp_path: Path):
    import zipfile

    archive = tmp_path / "JARVIS-Update-0.3.1.zip"
    bundle_info = {
        "CFBundleIdentifier": "com.blaackwood.jarvis",
        "CFBundleShortVersionString": "0.3.1",
    }
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("JARVIS.app/Contents/Info.plist", plistlib.dumps(bundle_info))
    bundle = tmp_path / "Applications" / "JARVIS.app"
    (bundle / "Contents").mkdir(parents=True)
    (bundle / "Contents" / "Info.plist").write_bytes(b"plist placeholder")

    with patch.object(updater.sys, "platform", "darwin"):
        with patch.object(updater.subprocess, "Popen", return_value="launched") as popen:
            result = updater.launch_macos_update(
                archive,
                "0.3.1",
                app_bundle=bundle,
                updates_dir=tmp_path / "updates",
            )

    assert result == "launched"
    popen.assert_called_once()
    command = popen.call_args.args[0]
    runner_path = Path(command[1])
    install_path = tmp_path / "updates" / "install-0.3.1.sh"
    runner = runner_path.read_text(encoding="utf-8")
    installer = install_path.read_text(encoding="utf-8")

    assert command[0] == "/bin/bash"
    assert runner_path.exists()
    if sys.platform != "win32":
        assert runner_path.stat().st_mode & 0o777 == 0o700
    if sys.platform != "win32":
        assert install_path.stat().st_mode & 0o777 == 0o700
    assert 'while /bin/kill -0 "$APP_PID"' in runner
    assert "with administrator privileges" in runner
    assert '/usr/bin/open -a "$TARGET"' in runner
    assert "CFBundleIdentifier" in installer
    assert 'test "$BUNDLE_VERSION" = "$VERSION"' in installer
    assert '/bin/mv "$TARGET" "$BACKUP"' in installer
    assert '/bin/mv "$BACKUP" "$TARGET"' in installer


def test_macos_update_rejects_non_zip_and_invalid_version(tmp_path: Path):
    app = tmp_path / "JARVIS.app"
    (app / "Contents").mkdir(parents=True)
    fake_archive = tmp_path / "setup.dmg"
    fake_archive.write_bytes(b"not a zip")
    with patch.object(updater.sys, "platform", "darwin"):
        with pytest.raises(updater.UpdateError, match="archive"):
            updater.launch_macos_update(fake_archive, "0.3.1", app_bundle=app)
        with pytest.raises(updater.UpdateError, match="version"):
            updater.launch_macos_update(tmp_path / "missing.zip", "latest", app_bundle=app)


def test_macos_update_rejects_zip_path_traversal(tmp_path: Path):
    import zipfile

    archive = tmp_path / "malicious.zip"
    bundle_info = {
        "CFBundleIdentifier": "com.blaackwood.jarvis",
        "CFBundleShortVersionString": "0.3.1",
    }
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("JARVIS.app/Contents/Info.plist", plistlib.dumps(bundle_info))
        zipped.writestr("../outside.txt", "not allowed")

    with pytest.raises(updater.UpdateError, match="path traversal"):
        updater._validate_macos_archive(archive, "0.3.1")


def test_macos_update_rejects_unexpected_bundle_version(tmp_path: Path):
    import zipfile

    archive = tmp_path / "wrong-version.zip"
    bundle_info = {
        "CFBundleIdentifier": "com.blaackwood.jarvis",
        "CFBundleShortVersionString": "0.3.0",
    }
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("JARVIS.app/Contents/Info.plist", plistlib.dumps(bundle_info))

    with pytest.raises(updater.UpdateError, match="version does not match"):
        updater._validate_macos_archive(archive, "0.3.1")


def _release_asset(name: str, version: str, content: bytes) -> dict:
    return {
        "name": name,
        "browser_download_url": (
            f"https://github.com/blaackwood/JARVIS/releases/download/v{version}/{name}"
        ),
        "size": len(content),
        "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
    }


def test_check_for_update_prefers_delta_for_exact_installed_version(tmp_path: Path):
    full = b"full windows installer"
    delta = b"only changed files"
    payload = release_payload(full)
    payload["tag_name"] = "v0.3.3"
    payload["html_url"] = "https://github.com/blaackwood/JARVIS/releases/tag/v0.3.3"
    delta_name = "JARVIS-0.3.3-from-0.3.2-windows-x64.delta.zip"
    payload["assets"] = [
        _release_asset(delta_name, "0.3.3", delta),
        _release_asset("JARVIS-Setup.exe", "0.3.3", full),
    ]
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        result = updater.check_for_update(
            "0.3.2", force=True, now=1000,
            opener=lambda *_args, **_kwargs: FakeResponse(json.dumps(payload).encode()),
            system="Windows",
        )
    assert result is not None
    assert result.package_kind == "delta"
    assert result.from_version == "0.3.2"
    assert result.asset_name == delta_name
    assert result.sha256 == hashlib.sha256(delta).hexdigest()


def test_check_for_update_uses_full_fallback_when_base_version_was_skipped(tmp_path: Path):
    full = b"full windows installer"
    older_delta = b"delta only from 0.3.2"
    payload = release_payload(full)
    payload["tag_name"] = "v0.3.4"
    payload["assets"] = [
        _release_asset(
            "JARVIS-0.3.4-from-0.3.2-windows-x64.delta.zip",
            "0.3.4", older_delta,
        ),
        _release_asset("JARVIS-Setup.exe", "0.3.4", full),
    ]
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        result = updater.check_for_update(
            "0.3.1", force=True, now=1000,
            opener=lambda *_args, **_kwargs: FakeResponse(json.dumps(payload).encode()),
            system="Windows",
        )
    assert result is not None
    assert result.package_kind == "full"
    assert result.from_version is None
    assert result.asset_name == "JARVIS-Setup.exe"


def test_delta_asset_names_include_source_version_and_mac_architecture():
    assert updater._delta_asset_name_for_platform(
        "Windows", "0.3.3", "0.3.2"
    ) == "JARVIS-0.3.3-from-0.3.2-windows-x64.delta.zip"
    assert updater._delta_asset_name_for_platform(
        "Darwin", "0.3.3", "0.3.2", "arm64"
    ) == "JARVIS-0.3.3-from-0.3.2-macOS-arm64.delta.zip"
    assert updater._delta_asset_name_for_platform(
        "Darwin", "0.3.3", "0.3.2", "x86_64"
    ) == "JARVIS-0.3.3-from-0.3.2-macOS-x86_64.delta.zip"
