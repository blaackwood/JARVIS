from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from core import incremental_updater as incremental
from core.updater import UpdateError
from scripts.build_delta_update import build_delta


def _write(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value)


def test_windows_delta_contains_only_added_and_modified_files(tmp_path: Path):
    base = tmp_path / "base"
    current = tmp_path / "current"
    _write(base / "JARVIS.exe", b"old-exe")
    _write(base / "unchanged.dll", b"same")
    _write(base / "obsolete.dll", b"remove-me")
    _write(current / "JARVIS.exe", b"new-exe")
    _write(current / "unchanged.dll", b"same")
    _write(current / "new.dll", b"new-file")

    output = tmp_path / "delta.zip"
    result = build_delta(
        base, current, output, from_version="0.3.2", to_version="0.3.3",
        platform_name="windows", architecture="x86_64",
    )

    assert result["changed_files"] == 2
    assert result["removed_files"] == 1
    with zipfile.ZipFile(output) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
    assert names == {"manifest.json", "payload/JARVIS.exe", "payload/new.dll"}
    assert {item["path"] for item in manifest["files"]} == {"JARVIS.exe", "new.dll"}
    assert manifest["removed"] == ["obsolete.dll"]

    validated = incremental.validate_delta_archive(
        output, version="0.3.3", from_version="0.3.2", system="Windows",
    )
    assert validated["platform"] == "windows"


def test_mac_delta_tracks_changed_files_and_excludes_code_signature(tmp_path: Path):
    base = tmp_path / "base" / "JARVIS.app"
    current = tmp_path / "current" / "JARVIS.app"
    _write(base / "Contents" / "Info.plist", b"old")
    _write(current / "Contents" / "Info.plist", b"new-version")
    _write(base / "Contents" / "Frameworks" / "same.dylib", b"same")
    _write(current / "Contents" / "Frameworks" / "same.dylib", b"same")
    _write(base / "Contents" / "_CodeSignature" / "CodeResources", b"old-signature")
    _write(current / "Contents" / "_CodeSignature" / "CodeResources", b"new-signature")

    output = tmp_path / "mac-delta.zip"
    result = build_delta(
        base, current, output, from_version="0.3.2", to_version="0.3.3",
        platform_name="macos", architecture="arm64",
    )
    assert result["changed_files"] == 1
    manifest = incremental.validate_delta_archive(
        output, version="0.3.3", from_version="0.3.2",
        system="Darwin", machine="arm64",
    )
    assert [item["path"] for item in manifest["files"]] == ["Contents/Info.plist"]


def test_mac_delta_preserves_symlink_entries(tmp_path: Path):
    base = tmp_path / "base"
    current = tmp_path / "current"
    for root in (base, current):
        (root / "Contents" / "Resources").mkdir(parents=True)
        (root / "Contents" / "Frameworks").mkdir(parents=True)
    _write(base / "Contents" / "Info.plist", b"old")
    _write(current / "Contents" / "Info.plist", b"new")
    try:
        os.symlink("../Frameworks/HIServices", base / "Contents" / "Resources" / "HIServices")
        os.symlink("../Frameworks/HIServices-v2", current / "Contents" / "Resources" / "HIServices")
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this Windows runner.")

    output = tmp_path / "symlink-delta.zip"
    build_delta(
        base, current, output, from_version="0.3.2", to_version="0.3.3",
        platform_name="macos", architecture="x86_64",
    )
    manifest = incremental.validate_delta_archive(
        output, version="0.3.3", from_version="0.3.2",
        system="Darwin", machine="x86_64",
    )
    link = next(item for item in manifest["files"] if item["type"] == "symlink")
    assert link["path"] == "Contents/Resources/HIServices"
    assert link["target"] == "../Frameworks/HIServices-v2"
    assert incremental._safe_symlink_target(
        "Contents/Resources/HIServices", "../Frameworks/HIServices-v2"
    )
    assert not incremental._safe_symlink_target(
        "Contents/Resources/HIServices", "../../../outside"
    )


def test_mac_delta_rejects_symlink_that_escapes_app_bundle(tmp_path: Path):
    base = tmp_path / "base"
    current = tmp_path / "current"
    (base / "Contents").mkdir(parents=True)
    (current / "Contents" / "Resources").mkdir(parents=True)
    _write(base / "Contents" / "Info.plist", b"old")
    _write(current / "Contents" / "Info.plist", b"new")
    try:
        os.symlink("../../../outside", current / "Contents" / "Resources" / "escape")
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this Windows runner.")

    with pytest.raises(ValueError, match="Unsafe symbolic link"):
        build_delta(
            base, current, tmp_path / "unsafe-symlink.zip",
            from_version="0.3.2", to_version="0.3.3",
            platform_name="macos", architecture="arm64",
        )


def test_macos_generated_delta_helper_checks_symlink_safety(tmp_path: Path):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("Bash is unavailable on this runner.")

    app_bundle = tmp_path / "JARVIS.app"
    (app_bundle / "Contents").mkdir(parents=True)
    archive_path = tmp_path / "update.delta.zip"
    updates_dir = tmp_path / "updates"
    install_script, runner_script = incremental.write_macos_delta_helpers(
        archive_path, app_bundle, "0.3.3", "0.3.2", "a" * 64, updates_dir,
    )

    for script in (install_script, runner_script):
        subprocess.run([bash, "-n", str(script)], check=True, capture_output=True, text=True)

    function = next(
        line for line in install_script.read_text(encoding="utf-8").splitlines()
        if line.startswith("safe_symlink_target() {")
    )
    validation = "\n".join((
        function,
        'safe_symlink_target "Contents/Resources/HIServices" "../Frameworks/HIServices"',
        '! safe_symlink_target "Contents/Resources/HIServices" "../../../outside"',
    ))
    subprocess.run([bash, "-c", validation], check=True, capture_output=True, text=True)


@pytest.mark.parametrize("bad_path", ["../outside.txt", "/absolute.txt", "config/api_keys.json", "config/iot_settings.json", "memory/history.json", "workspace/notes.txt", "uploads/user.pdf", "agents/custom.md", ".agents/skills/private.md", "plugins/custom.py", "tools/custom.py", "ms-playwright/custom-browser/chrome.exe"])
def test_windows_delta_rejects_unsafe_or_user_data_paths(tmp_path: Path, bad_path: str):
    payload = b"bad"
    manifest = {
        "schema_version": 1, "package_type": "file-delta",
        "platform": "windows", "architecture": "x86_64",
        "from_version": "0.3.2", "version": "0.3.3", "bundle_id": "",
        "files": [{
            "path": bad_path, "type": "file", "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(), "mode": 420,
        }],
        "removed": [],
    }
    archive_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        if not bad_path.startswith("/") and ".." not in bad_path:
            archive.writestr(f"payload/{bad_path}", payload)

    with pytest.raises(UpdateError):
        incremental.validate_delta_archive(
            archive_path, version="0.3.3", from_version="0.3.2", system="Windows",
        )


def test_delta_rejects_payload_hash_mismatch(tmp_path: Path):
    actual = b"changed"
    manifest = {
        "schema_version": 1, "package_type": "file-delta",
        "platform": "windows", "architecture": "x86_64",
        "from_version": "0.3.2", "version": "0.3.3", "bundle_id": "",
        "files": [{
            "path": "JARVIS.exe", "type": "file", "size": len(actual),
            "sha256": "0" * 64, "mode": 420,
        }],
        "removed": [],
    }
    archive_path = tmp_path / "bad-hash.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("payload/JARVIS.exe", actual)

    with pytest.raises(UpdateError, match="SHA-256"):
        incremental.validate_delta_archive(
            archive_path, version="0.3.3", from_version="0.3.2", system="Windows",
        )


def test_generated_macos_delta_helpers_pass_bash_syntax_check(tmp_path: Path):
    import shutil
    import subprocess
    import sys

    if sys.platform == "win32":
        pytest.skip("macOS shell syntax is validated on Unix/macOS runners.")
    if not shutil.which("bash"):
        pytest.skip("bash is unavailable")
    app_bundle = tmp_path / "JARVIS.app"
    (app_bundle / "Contents").mkdir(parents=True)
    archive = tmp_path / "delta.zip"
    archive.write_bytes(b"placeholder")
    install_script, runner_script = incremental.write_macos_delta_helpers(
        archive, app_bundle, "0.3.3", "0.3.2", "a" * 64, tmp_path / "updates",
    )
    subprocess.run(["bash", "-n", str(install_script)], check=True, capture_output=True, text=True)
    subprocess.run(["bash", "-n", str(runner_script)], check=True, capture_output=True, text=True)
    generated = install_script.read_text(encoding="utf-8")
    assert "EXPECTED_PACKAGE_SHA256" in generated
    assert "rollback()" in generated
    assert "codesign --verify --deep --strict" in generated
    assert "ensure_safe_parent" in generated
    assert "lipo -archs" in generated
    assert "is_macos_merge_only_path" in generated
    assert "PRESERVE_EXISTING" in generated


def test_generated_windows_helper_confines_paths_and_checks_archive_hash(tmp_path: Path):
    import shutil
    import subprocess
    import sys

    target = tmp_path / "JARVIS"
    target.mkdir()
    _write(target / "JARVIS.exe", b"old-exe")
    archive = tmp_path / "delta.zip"
    archive.write_bytes(b"placeholder")
    helper = incremental.write_windows_delta_helper(
        archive, target, "0.3.3", "0.3.2", "b" * 64, tmp_path / "updates",
    )
    generated = helper.read_text(encoding="utf-8")
    assert "ExpectedPackageSha256" in generated
    assert "Get-SafeDestination" in generated
    assert "ReparsePoint" in generated
    assert "ms-playwright" in generated
    assert "chromium_headless_shell-*" in generated
    assert "PreserveExisting" in generated
    assert "user-editable content" in generated
    assert "config/jarvis.ico" in generated
    assert "entryPathLower" in generated
    assert "JARVIS exited immediately after the update" in generated
    assert "Rollback" in generated

    if sys.platform == "win32":
        powershell = shutil.which("pwsh") or shutil.which("powershell.exe") or shutil.which("powershell")
        if not powershell:
            pytest.skip("PowerShell is unavailable")
        parser = tmp_path / "parse-powershell.ps1"
        parser.write_text(
            "$tokens = $null\n"
            "$errors = $null\n"
            "[System.Management.Automation.Language.Parser]::ParseFile($args[0], [ref]$tokens, [ref]$errors) | Out-Null\n"
            "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Error $_.Message }; exit 1 }\n",
            encoding="utf-8",
        )
        subprocess.run(
            [powershell, "-NoProfile", "-File", str(parser), str(helper)],
            check=True, capture_output=True, text=True,
        )


def test_windows_delta_omits_user_owned_state_from_package_comparison(tmp_path: Path):
    base = tmp_path / "base"
    current = tmp_path / "current"
    _write(base / "JARVIS.exe", b"old")
    _write(current / "JARVIS.exe", b"new")
    _write(base / "config" / "jarvis.ico", b"old-icon")
    _write(current / "config" / "jarvis.ico", b"new-icon")
    _write(base / "config" / "iot_settings.json", b"user-settings")
    _write(current / "config" / "iot_settings.json", b"upstream-default-must-not-overwrite")
    _write(current / "config" / "new_default.json", b"new-default-only")
    _write(base / "config" / "api_keys.json", b"user-credentials")
    _write(base / "memory" / "history.json", b"user-memory")
    _write(base / "workspace" / "notes.txt", b"user-workspace")
    _write(base / "uploads" / "document.pdf", b"user-upload")

    output = tmp_path / "safe-delta.zip"
    manifest = build_delta(
        base, current, output, from_version="0.3.2", to_version="0.3.3",
        platform_name="windows", architecture="x86_64",
    )["manifest"]

    paths = {item["path"] for item in manifest["files"]}
    assert paths == {"JARVIS.exe", "config/jarvis.ico", "config/new_default.json"}
    config_default = next(item for item in manifest["files"] if item["path"] == "config/new_default.json")
    assert config_default["preserve_existing"] is True
    assert manifest["removed"] == []


@pytest.mark.parametrize(
    "base_files,current_files",
    [
        ({"node": b"old-file"}, {"node/child.txt": b"new-child"}),
        ({"node/child.txt": b"old-child"}, {"node": b"new-file"}),
    ],
)
def test_builder_rejects_file_directory_type_transitions(
    tmp_path: Path, base_files: dict[str, bytes], current_files: dict[str, bytes],
):
    base, current = tmp_path / "base", tmp_path / "current"
    for relative, data in base_files.items():
        _write(base / relative, data)
    for relative, data in current_files.items():
        _write(current / relative, data)

    with pytest.raises(ValueError, match="transition"):
        build_delta(
            base, current, tmp_path / "unsafe-delta.zip",
            from_version="0.3.2", to_version="0.3.3",
            platform_name="windows", architecture="x86_64",
        )


def test_windows_delta_preserves_user_browser_cache_and_updates_bundled_headless_shell(tmp_path: Path):
    base, current = tmp_path / "base", tmp_path / "current"
    _write(base / "JARVIS.exe", b"old")
    _write(current / "JARVIS.exe", b"new")
    mutable = (
        "agents/custom.md", ".agents/skills/local/SKILL.md",
        "plugins/custom_plugin.py", "tools/my_tool.py",
        "workspace/custom-browser/README.txt",
    )
    for relative in mutable:
        _write(base / relative, b"user-owned content")
    _write(base / "ms-playwright" / "custom-browser" / "chrome.exe", b"user browser")
    _write(current / "ms-playwright" / "custom-browser" / "chrome.exe", b"user browser updated locally")
    _write(base / "ms-playwright" / "chromium_headless_shell-123" / "chrome.exe", b"old bundled headless shell")
    _write(current / "ms-playwright" / "chromium_headless_shell-125" / "chrome.exe", b"new bundled headless shell")

    result = build_delta(
        base, current, tmp_path / "preserve-custom.zip",
        from_version="0.3.2", to_version="0.3.3",
        platform_name="windows", architecture="x86_64",
    )
    changed = {entry["path"] for entry in result["manifest"]["files"]}
    assert changed == {"JARVIS.exe", "ms-playwright/chromium_headless_shell-125/chrome.exe"}
    assert result["manifest"]["removed"] == ["ms-playwright/chromium_headless_shell-123/chrome.exe"]


def test_windows_delta_rejects_case_colliding_paths(tmp_path: Path):
    payload_a, payload_b = b"one", b"two"
    manifest = {
        "schema_version": 1, "package_type": "file-delta",
        "platform": "windows", "architecture": "x86_64",
        "from_version": "0.3.2", "version": "0.3.3", "bundle_id": "",
        "files": [
            {"path": "Core.dll", "type": "file", "size": len(payload_a),
             "sha256": hashlib.sha256(payload_a).hexdigest(), "mode": 420},
            {"path": "core.dll", "type": "file", "size": len(payload_b),
             "sha256": hashlib.sha256(payload_b).hexdigest(), "mode": 420},
        ],
        "removed": [],
    }
    archive_path = tmp_path / "case-collision.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("payload/Core.dll", payload_a)
        archive.writestr("payload/core.dll", payload_b)

    with pytest.raises(UpdateError, match="collide by case"):
        incremental.validate_delta_archive(
            archive_path, version="0.3.3", from_version="0.3.2", system="Windows",
        )


def test_windows_merge_only_roots_add_new_defaults_without_overwriting_existing(tmp_path: Path):
    base, current = tmp_path / "base", tmp_path / "current"
    _write(base / "JARVIS.exe", b"old exe")
    _write(current / "JARVIS.exe", b"new exe")
    _write(base / "agents" / "builtin.md", b"user-edited old prompt")
    _write(current / "agents" / "builtin.md", b"updated upstream prompt")
    _write(base / "plugins" / "local_plugin.py", b"user plugin")
    _write(current / "plugins" / "local_plugin.py", b"updated upstream plugin")
    _write(current / "agents" / "new_builtin.md", b"new default")
    _write(current / ".agents" / "skills" / "new_skill" / "SKILL.md", b"new skill")
    _write(current / "tools" / "new_tool.py", b"new tool")

    output = tmp_path / "merge-only.zip"
    result = build_delta(
        base, current, output, from_version="0.3.2", to_version="0.3.3",
        platform_name="windows", architecture="x86_64",
    )
    entries = {item["path"]: item for item in result["manifest"]["files"]}
    assert set(entries) == {
        "JARVIS.exe", "agents/new_builtin.md",
        ".agents/skills/new_skill/SKILL.md", "tools/new_tool.py",
    }
    assert entries["JARVIS.exe"].get("preserve_existing") is None
    assert all(
        entries[path]["preserve_existing"]
        for path in entries if path != "JARVIS.exe"
    )
    assert result["manifest"]["removed"] == []
    validated = incremental.validate_delta_archive(
        output, version="0.3.3", from_version="0.3.2", system="Windows",
    )
    assert validated["files"] == result["manifest"]["files"]


def test_macos_delta_adds_new_skills_but_preserves_customized_content(tmp_path: Path):
    base = tmp_path / "base" / "JARVIS.app"
    current = tmp_path / "current" / "JARVIS.app"
    _write(base / "Contents" / "Info.plist", b"0.3.2")
    _write(current / "Contents" / "Info.plist", b"0.3.3")
    user_skill = "Contents/Resources/_internal/.agents/skills/local/SKILL.md"
    user_plugin = "Contents/Resources/_internal/plugins/local_plugin.py"
    removed_skill = "Contents/Resources/_internal/.agents/skills/removed/SKILL.md"
    new_skill = "Contents/Resources/_internal/.agents/skills/new_builtin/SKILL.md"
    _write(base / user_skill, b"user edited skill")
    _write(current / user_skill, b"new upstream default must not overwrite")
    _write(base / user_plugin, b"user plugin")
    _write(base / removed_skill, b"custom skill to keep")
    _write(current / new_skill, b"new built-in skill")
    _write(base / "Contents" / "Resources" / "_internal" / "config" / "settings.json", b"user settings")
    _write(current / "Contents" / "Resources" / "_internal" / "config" / "settings.json", b"upstream must not overwrite")

    output = tmp_path / "mac-merge-only.zip"
    result = build_delta(
        base, current, output, from_version="0.3.2", to_version="0.3.3",
        platform_name="macos", architecture="arm64",
    )
    entries = {item["path"]: item for item in result["manifest"]["files"]}
    assert set(entries) == {"Contents/Info.plist", new_skill}
    assert entries[new_skill]["preserve_existing"] is True
    assert result["manifest"]["removed"] == []

    manifest = incremental.validate_delta_archive(
        output, version="0.3.3", from_version="0.3.2",
        system="Darwin", machine="arm64",
    )
    assert manifest["files"] == result["manifest"]["files"]
