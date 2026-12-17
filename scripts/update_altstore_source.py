#!/usr/bin/env python3
"""Update the JARVIS LiveContainer/AltStore-compatible source for a published IPA."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BUNDLE_IDENTIFIER = "com.blaackwood.jarvis"
MIN_OS_VERSION = "16.0"
MAX_VERSIONS = 10


def update_source(
    source_path: Path,
    ipa_path: Path,
    download_url: str,
    version: str,
    build_version: str,
    description: str,
    release_date: str | None = None,
) -> dict[str, Any]:
    if not version or not build_version or not download_url.startswith("https://"):
        raise ValueError("version, build version and an HTTPS download URL are required")

    source = json.loads(source_path.read_text(encoding="utf-8"))
    apps = source.get("apps")
    if not isinstance(apps, list):
        raise ValueError("AltStore source must contain an apps array")

    app = next(
        (item for item in apps if item.get("bundleIdentifier") == BUNDLE_IDENTIFIER),
        None,
    )
    if app is None:
        raise ValueError(f"source does not contain {BUNDLE_IDENTIFIER}")

    ipa_path = Path(ipa_path)
    digest = hashlib.sha256(ipa_path.read_bytes()).hexdigest()
    release = {
        "version": version,
        "buildVersion": str(build_version),
        "date": release_date or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "localizedDescription": description,
        "downloadURL": download_url,
        "size": ipa_path.stat().st_size,
        "sha256": digest,
        "minOSVersion": MIN_OS_VERSION,
    }

    old_versions = app.get("versions", [])
    if not isinstance(old_versions, list):
        raise ValueError("app versions must be an array")

    app["versions"] = [
        release,
        *[
            item
            for item in old_versions
            if not (
                str(item.get("version")) == version
                and str(item.get("buildVersion", "")) == str(build_version)
            )
        ],
    ][:MAX_VERSIONS]

    source_path.write_text(
        json.dumps(source, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return release


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--ipa", type=Path, required=True)
    parser.add_argument("--download-url", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--build-version", required=True)
    parser.add_argument("--description", default="Atualização do JARVIS para iPhone.")
    parser.add_argument("--release-date")
    args = parser.parse_args()

    release = update_source(
        source_path=args.source,
        ipa_path=args.ipa,
        download_url=args.download_url,
        version=args.version,
        build_version=args.build_version,
        description=args.description,
        release_date=args.release_date,
    )
    print(
        f"AltStore source updated: {release['version']} "
        f"(build {release['buildVersion']}), {release['size']} bytes, "
        f"SHA-256 {release['sha256']}"
    )


if __name__ == "__main__":
    main()