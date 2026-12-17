#!/usr/bin/env python3
"""Build a version-to-version JARVIS file-level update archive.

The archive contains only new/changed files plus a manifest of removed files.
The full installer/app archive remains published as a fallback for users who
skip a version or whose base version is not the immediately previous release.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
EXCLUDED_WINDOWS = re.compile(r"^unins\d+\.(?:exe|dat|msg)$", re.IGNORECASE)
WINDOWS_USER_DATA_ROOTS = {
    "memory", "reports", "logs", "user_data", "updates",
    "workspace", "uploads", "cloud_state", "sessions", "history",
    "histories", "recordings", "cache", "tmp",
}
WINDOWS_MERGE_ONLY_ROOTS = {"agents", "plugins", ".agents", "tools"}
MACOS_MERGE_ONLY_ROOTS = {"agents", "plugins", ".agents", "tools", "config"}



def is_windows_user_data(path: str) -> bool:
    parsed = PurePosixPath(path)
    if parsed.parts[0].lower() == "ms-playwright":
        return len(parsed.parts) > 1 and not parsed.parts[1].lower().startswith("chromium_headless_shell-")
    if parsed.parts[0].lower() in WINDOWS_USER_DATA_ROOTS:
        return True
    if parsed.parts[0].lower() == "config":
        return parsed.name.lower() in {".env", "api_keys.json"}
    return parsed.name.lower() in {".env", "api_keys.json"}


def is_windows_merge_only_path(path: str) -> bool:
    parsed = PurePosixPath(path)
    if not parsed.parts:
        return False
    lowered = path.lower()
    if parsed.parts[0].lower() == "config":
        return lowered != "config/jarvis.ico"
    return parsed.parts[0].lower() in WINDOWS_MERGE_ONLY_ROOTS


def is_macos_merge_only_path(path: str) -> bool:
    parts = PurePosixPath(path).parts
    resource_roots = (
        ("Contents", "Resources", "_internal"),
        ("Contents", "Resources"),
        ("Contents", "Frameworks", "_internal"),
    )
    return any(
        parts[:len(prefix)] == prefix
        and len(parts) > len(prefix)
        and parts[len(prefix)].lower() in MACOS_MERGE_ONLY_ROOTS
        for prefix in resource_roots
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_relative(path: str) -> str:
    if not path or any(ord(char) < 32 for char in path) or "\\" in path:
        raise ValueError(f"Unsafe package path: {path!r}")
    parsed = PurePosixPath(path)
    if parsed.is_absolute() or not parsed.parts or any(part in {"", ".", ".."} for part in parsed.parts):
        raise ValueError(f"Unsafe package path: {path!r}")
    if ":" in path:
        raise ValueError(f"Unsafe package path: {path!r}")
    return parsed.as_posix()


def is_safe_symlink_target(relative_path: str, target: str) -> bool:
    """Allow internal relative links, including '..', without escaping the package root."""
    if (
        not target or target.startswith(("/", "\\"))
        or "\\" in target or ":" in target
        or any(ord(char) < 32 for char in target)
    ):
        return False
    resolved = list(PurePosixPath(relative_path).parent.parts)
    for part in PurePosixPath(target).parts:
        if part in {"", "."}:
            continue
        if part == "..":
            if not resolved:
                return False
            resolved.pop()
        else:
            resolved.append(part)
    return True


def scan_tree(root: Path, platform_name: str) -> dict[str, dict]:
    if not root.is_dir():
        raise ValueError(f"Package directory does not exist: {root}")
    result: dict[str, dict] = {}
    for current, directories, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        kept_dirs = []
        for name in directories:
            path = current_path / name
            rel = safe_relative(path.relative_to(root).as_posix())
            if PurePosixPath(rel).name.lower() in {".env", "api_keys.json"}:
                continue
            if platform_name == "windows" and is_windows_user_data(rel):
                continue
            if path.is_symlink():
                if platform_name == "windows":
                    raise ValueError(f"Windows delta packages cannot contain symbolic links: {rel}")
                target = os.readlink(path)
                if not is_safe_symlink_target(rel, target):
                    raise ValueError(f"Unsafe symbolic link: {rel} -> {target}")
                result[rel] = {"type": "symlink", "target": target}
            else:
                kept_dirs.append(name)
        directories[:] = kept_dirs

        for name in filenames:
            path = current_path / name
            rel = safe_relative(path.relative_to(root).as_posix())
            if PurePosixPath(rel).name.lower() in {".env", "api_keys.json"}:
                continue
            if platform_name == "windows" and is_windows_user_data(rel):
                continue
            if platform_name == "windows" and EXCLUDED_WINDOWS.fullmatch(name) and len(PurePosixPath(rel).parts) == 1:
                continue
            if path.is_symlink():
                if platform_name == "windows":
                    raise ValueError(f"Windows delta packages cannot contain symbolic links: {rel}")
                target = os.readlink(path)
                if not is_safe_symlink_target(rel, target):
                    raise ValueError(f"Unsafe symbolic link: {rel} -> {target}")
                result[rel] = {"type": "symlink", "target": target}
                continue
            if not path.is_file():
                continue
            mode = stat.S_IMODE(path.stat().st_mode)
            result[rel] = {
                "type": "file",
                "size": path.stat().st_size,
                "sha256": sha256(path),
                "mode": mode,
                "source": path,
            }
    return result


def assert_compatible_tree_shapes(old: dict[str, dict], new: dict[str, dict]) -> None:
    """Reject file/directory transitions that a path-only delta cannot safely apply."""
    for relative in new:
        parts = PurePosixPath(relative).parts
        for depth in range(1, len(parts)):
            parent = PurePosixPath(*parts[:depth]).as_posix()
            previous = old.get(parent)
            if previous and previous.get("type") in {"file", "symlink"}:
                raise ValueError(
                    f"Unsafe file-to-directory transition at {parent!r}; "
                    "use a full package for this release."
                )
    for relative in old:
        parts = PurePosixPath(relative).parts
        for depth in range(1, len(parts)):
            parent = PurePosixPath(*parts[:depth]).as_posix()
            current_entry = new.get(parent)
            if current_entry and current_entry.get("type") in {"file", "symlink"}:
                raise ValueError(
                    f"Unsafe directory-to-file transition at {parent!r}; "
                    "use a full package for this release."
                )

def build_delta(base: Path, current: Path, output: Path, *, from_version: str,
                to_version: str, platform_name: str, architecture: str) -> dict:
    if not VERSION_RE.fullmatch(from_version) or not VERSION_RE.fullmatch(to_version):
        raise ValueError("Both versions must use stable MAJOR.MINOR.PATCH notation.")
    if platform_name not in {"windows", "macos"}:
        raise ValueError("Platform must be windows or macos.")
    if platform_name == "macos" and architecture not in {"arm64", "x86_64"}:
        raise ValueError("Unsupported macOS architecture.")
    if platform_name == "windows" and architecture != "x86_64":
        raise ValueError("Windows package architecture must be x86_64.")

    old = scan_tree(base, platform_name)
    new = scan_tree(current, platform_name)
    shape_old, shape_new = old, new
    if platform_name == "windows":
        shape_old = {k: v for k, v in old.items() if not is_windows_merge_only_path(k)}
        shape_new = {k: v for k, v in new.items() if not is_windows_merge_only_path(k)}
    elif platform_name == "macos":
        shape_old = {k: v for k, v in old.items() if not is_macos_merge_only_path(k)}
        shape_new = {k: v for k, v in new.items() if not is_macos_merge_only_path(k)}
    assert_compatible_tree_shapes(shape_old, shape_new)
    if platform_name == "macos":
        old = {k: v for k, v in old.items() if "_CodeSignature" not in PurePosixPath(k).parts}
        new = {k: v for k, v in new.items() if "_CodeSignature" not in PurePosixPath(k).parts}

    changed: list[dict] = []
    removed = sorted(
        path for path in (set(old) - set(new))
        if not (
            (platform_name == "windows" and is_windows_merge_only_path(path))
            or (platform_name == "macos" and is_macos_merge_only_path(path))
        )
    )
    for rel in sorted(new):
        entry = new[rel]
        previous = old.get(rel)
        merge_only = (
            (platform_name == "windows" and is_windows_merge_only_path(rel))
            or (platform_name == "macos" and is_macos_merge_only_path(rel))
        )
        if merge_only:
            # Never overwrite user-editable agents/plugins/skills/tools. Also
            # skip new defaults whose parent is already a user-owned file.
            if previous is not None:
                continue
            parts = PurePosixPath(rel).parts
            blocked_by_existing_file = any(
                old.get(PurePosixPath(*parts[:depth]).as_posix(), {}).get("type")
                in {"file", "symlink"}
                for depth in range(1, len(parts))
            )
            if blocked_by_existing_file:
                continue
        same = False
        if previous and previous.get("type") == entry.get("type"):
            if entry["type"] == "symlink":
                same = previous.get("target") == entry.get("target")
            else:
                same = previous.get("sha256") == entry.get("sha256") and previous.get("mode") == entry.get("mode")
        if same:
            continue
        item = {key: value for key, value in entry.items() if key != "source"}
        item["path"] = rel
        if merge_only:
            item["preserve_existing"] = True
        changed.append(item)

    manifest = {
        "schema_version": 1,
        "package_type": "file-delta",
        "platform": platform_name,
        "architecture": architecture,
        "from_version": from_version,
        "version": to_version,
        "bundle_id": "com.blaackwood.jarvis" if platform_name == "macos" else "",
        "files": changed,
        "removed": removed,
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        for item in changed:
            if item["type"] != "file":
                continue
            source = new[item["path"]]["source"]
            info = zipfile.ZipInfo.from_file(source, f"payload/{item['path']}")
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | item["mode"]) << 16
            with source.open("rb") as stream, archive.open(info, "w") as target:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    target.write(chunk)
    os.replace(temporary, output)

    digest = sha256(output)
    output.with_suffix(output.suffix + ".sha256").write_text(
        f"{digest}  {output.name}\n", encoding="ascii"
    )
    return {
        "archive": str(output),
        "size": output.stat().st_size,
        "changed_files": len(changed),
        "removed_files": len(removed),
        "sha256": digest,
        "manifest": manifest,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--current-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--from-version", required=True)
    parser.add_argument("--to-version", required=True)
    parser.add_argument("--platform", choices=("windows", "macos"), required=True)
    parser.add_argument("--architecture", choices=("x86_64", "arm64"), required=True)
    args = parser.parse_args()
    result = build_delta(
        args.base_dir, args.current_dir, args.output,
        from_version=args.from_version, to_version=args.to_version,
        platform_name=args.platform, architecture=args.architecture,
    )
    print(
        f"Delta created: {result['archive']} | "
        f"{result['changed_files']} changed, {result['removed_files']} removed | "
        f"{result['size'] / (1024 * 1024):.1f} MiB | SHA256 {result['sha256']}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
