import hashlib
import json
from pathlib import Path

import pytest

from scripts.update_altstore_source import BUNDLE_IDENTIFIER, update_source


def test_updates_altstore_source_with_matching_ipa_metadata(tmp_path: Path) -> None:
    source_path = tmp_path / "altstore-source.json"
    ipa_path = tmp_path / "JARVIS.ipa"
    ipa_bytes = b"test ipa bytes"
    ipa_path.write_bytes(ipa_bytes)
    source_path.write_text(
        json.dumps({
            "name": "JARVIS",
            "apps": [{
                "name": "JARVIS",
                "bundleIdentifier": BUNDLE_IDENTIFIER,
                "versions": []
            }],
            "news": []
        }),
        encoding="utf-8",
    )

    release = update_source(
        source_path=source_path,
        ipa_path=ipa_path,
        download_url="https://github.com/blaackwood/JARVIS/releases/download/test/JARVIS.ipa",
        version="1.0.0",
        build_version="42",
        description="Primeiro build de teste.",
        release_date="2026-12-17T00:00:00Z",
    )

    result = json.loads(source_path.read_text(encoding="utf-8"))
    published = result["apps"][0]["versions"][0]
    assert published["version"] == "1.0.0"
    assert published["buildVersion"] == "42"
    assert published["downloadURL"].endswith("/JARVIS.ipa")
    assert published["size"] == len(ipa_bytes)
    assert published["sha256"] == hashlib.sha256(ipa_bytes).hexdigest()
    assert published["minOSVersion"] == "16.0"
    assert release == published


def test_new_build_is_first_and_previous_versions_are_retained(tmp_path: Path) -> None:
    source_path = tmp_path / "altstore-source.json"
    ipa_path = tmp_path / "JARVIS.ipa"
    ipa_path.write_bytes(b"ipa")
    previous = [{"version": "1.0.0", "buildVersion": str(i)} for i in range(11, 0, -1)]
    source_path.write_text(
        json.dumps({
            "apps": [{
                "bundleIdentifier": BUNDLE_IDENTIFIER,
                "versions": previous
            }]
        }),
        encoding="utf-8",
    )

    update_source(
        source_path, ipa_path, "https://example.com/JARVIS.ipa",
        "1.0.0", "12", "Atualização."
    )

    versions = json.loads(source_path.read_text(encoding="utf-8"))["apps"][0]["versions"]
    assert versions[0]["buildVersion"] == "12"
    assert len(versions) == 10
    assert versions[1]["buildVersion"] == "11"


def test_refuses_unknown_app_bundle_identifier(tmp_path: Path) -> None:
    source_path = tmp_path / "altstore-source.json"
    ipa_path = tmp_path / "JARVIS.ipa"
    ipa_path.write_bytes(b"ipa")
    source_path.write_text(
        json.dumps({"apps": [{"bundleIdentifier": "com.other.app", "versions": []}]}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="does not contain"):
        update_source(
            source_path, ipa_path, "https://example.com/JARVIS.ipa",
            "1.0.0", "1", "Test"
        )