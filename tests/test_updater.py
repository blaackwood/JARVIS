from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from core import updater


class FakeResponse:
    def __init__(self, body: bytes, url: str = "https://api.github.com/repos/blaackwood/JARVIS/releases/latest"):
        self._body = body
        self._offset = 0
        self._url = url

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


def release_payload(installer_bytes: bytes) -> dict:
    return {
        "tag_name": "v0.3.0",
        "draft": False,
        "prerelease": False,
        "html_url": "https://github.com/blaackwood/JARVIS/releases/tag/v0.3.0",
        "body": "Windows update",
        "assets": [{
            "name": "JARVIS-Setup.exe",
            "browser_download_url": "https://github.com/blaackwood/JARVIS/releases/download/v0.3.0/JARVIS-Setup.exe",
            "size": len(installer_bytes),
            "digest": "sha256:" + hashlib.sha256(installer_bytes).hexdigest(),
        }],
    }


def test_semantic_version_comparison_accepts_only_newer_versions():
    assert updater.is_newer_version("0.3.0", "0.2.1")
    assert updater.is_newer_version("1.0.0", "0.99.99")
    assert not updater.is_newer_version("0.2.1", "0.2.1")
    assert not updater.is_newer_version("0.2.0", "0.2.1")
    with pytest.raises(updater.UpdateError):
        updater.is_newer_version("vNext", "0.2.1")


def test_check_for_update_returns_only_verified_stable_release(tmp_path: Path):
    setup_bytes = b"sample installer payload"
    payload = release_payload(setup_bytes)
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        result = updater.check_for_update("0.2.1", force=True, now=1000, opener=lambda *_args, **_kwargs: response)

    assert result is not None
    assert result.version == "0.3.0"
    assert result.sha256 == hashlib.sha256(setup_bytes).hexdigest()
    assert result.size == len(setup_bytes)
    assert result.installer_url.startswith("https://github.com/")
    assert result.release_url.endswith("/v0.3.0")


def test_check_for_update_ignores_current_release(tmp_path: Path):
    payload = release_payload(b"setup")
    payload["tag_name"] = "v0.2.1"
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        result = updater.check_for_update("0.2.1", force=True, now=1000, opener=lambda *_args, **_kwargs: response)
    assert result is None


def test_check_for_update_rejects_untrusted_asset_url(tmp_path: Path):
    payload = release_payload(b"setup")
    payload["assets"][0]["browser_download_url"] = "https://example.com/JARVIS-Setup.exe"
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        with pytest.raises(updater.UpdateError, match="official HTTPS GitHub"):
            updater.check_for_update("0.2.1", force=True, now=1000, opener=lambda *_args, **_kwargs: response)


def test_check_for_update_rejects_missing_digest(tmp_path: Path):
    payload = release_payload(b"setup")
    payload["assets"][0]["digest"] = None
    response = FakeResponse(json.dumps(payload).encode("utf-8"))
    with patch.object(updater, "_state_path", return_value=tmp_path / "state.json"):
        with pytest.raises(updater.UpdateError, match="SHA-256"):
            updater.check_for_update("0.2.1", force=True, now=1000, opener=lambda *_args, **_kwargs: response)


def test_automatic_check_uses_twelve_hour_cache(tmp_path: Path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"last_successful_check": 950}), encoding="utf-8")
    with patch.object(updater, "_state_path", return_value=state):
        result = updater.check_for_update("0.2.1", now=1000, opener=lambda *_args, **_kwargs: pytest.fail("network should not be used"))
    assert result is None


def test_download_verifies_digest_and_publishes_atomic_file(tmp_path: Path):
    content = b"trusted installer bytes"
    info = updater.UpdateInfo(
        version="0.3.0",
        tag_name="v0.3.0",
        installer_url="https://github.com/blaackwood/JARVIS/releases/download/v0.3.0/JARVIS-Setup.exe",
        sha256=hashlib.sha256(content).hexdigest(),
        size=len(content),
        release_url="https://github.com/blaackwood/JARVIS/releases/tag/v0.3.0",
    )
    response = FakeResponse(content, "https://release-assets.githubusercontent.com/JARVIS-Setup.exe")
    percentages = []
    result = updater.download_release_installer(
        info,
        destination_dir=tmp_path,
        progress=percentages.append,
        opener=lambda *_args, **_kwargs: response,
    )

    assert result.read_bytes() == content
    assert result.name == "JARVIS-Setup-0.3.0.exe"
    assert percentages[-1] == 100
    assert not result.with_suffix(".exe.part").exists()


def test_download_rejects_bad_digest_and_removes_partial_file(tmp_path: Path):
    content = b"tampered installer bytes"
    info = updater.UpdateInfo(
        version="0.3.0",
        tag_name="v0.3.0",
        installer_url="https://github.com/blaackwood/JARVIS/releases/download/v0.3.0/JARVIS-Setup.exe",
        sha256="0" * 64,
        size=len(content),
        release_url="https://github.com/blaackwood/JARVIS/releases/tag/v0.3.0",
    )
    response = FakeResponse(content, "https://release-assets.githubusercontent.com/JARVIS-Setup.exe")
    with pytest.raises(updater.UpdateError, match="SHA-256"):
        updater.download_release_installer(
            info,
            destination_dir=tmp_path,
            opener=lambda *_args, **_kwargs: response,
        )
    assert not list(tmp_path.glob("*.part"))


def test_download_cancellation_removes_partial_file(tmp_path: Path):
    import threading

    content = b"installer"
    info = updater.UpdateInfo(
        version="0.3.0",
        tag_name="v0.3.0",
        installer_url="https://github.com/blaackwood/JARVIS/releases/download/v0.3.0/JARVIS-Setup.exe",
        sha256=hashlib.sha256(content).hexdigest(),
        size=len(content),
        release_url="https://github.com/blaackwood/JARVIS/releases/tag/v0.3.0",
    )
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
    assert not list(tmp_path.glob("*.part"))


def test_download_rejects_untrusted_redirect_host(tmp_path: Path):
    content = b"trusted installer bytes"
    info = updater.UpdateInfo(
        version="0.3.0",
        tag_name="v0.3.0",
        installer_url="https://github.com/blaackwood/JARVIS/releases/download/v0.3.0/JARVIS-Setup.exe",
        sha256=hashlib.sha256(content).hexdigest(),
        size=len(content),
        release_url="https://github.com/blaackwood/JARVIS/releases/tag/v0.3.0",
    )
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
        tag_name="v0.3.0",
        installer_url="https://github.com/blaackwood/JARVIS/releases/download/v0.3.0/JARVIS-Setup.exe",
        sha256="0" * 64,
        size=10,
        release_url="https://github.com/blaackwood/JARVIS/releases/tag/v0.3.0",
    )
    with pytest.raises(updater.UpdateError, match="tag and version"):
        updater.download_release_installer(info, destination_dir=tmp_path)


def test_malformed_update_cache_does_not_break_check(tmp_path: Path):
    cache = tmp_path / "state.json"
    cache.write_text("[]", encoding="utf-8")
    with patch.object(updater, "_state_path", return_value=cache):
        assert updater._read_last_check(cache) == 0.0
