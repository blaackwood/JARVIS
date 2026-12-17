"""Secure file-level delta update validation and platform installers."""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
import re

MAX_DELTA_UNPACKED_BYTES = 3_000_000_000
MAX_DELTA_FILES = 20_000
WINDOWS_MERGE_ONLY_ROOTS = {"agents", "plugins", ".agents", "tools"}
MACOS_MERGE_ONLY_ROOTS = {"agents", "plugins", ".agents", "tools", "config"}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _error(message: str):
    from core.updater import UpdateError
    raise UpdateError(message)


def _safe_relative(value: object, *, windows: bool) -> str:
    if not isinstance(value, str) or not value or any(ord(ch) < 32 for ch in value):
        _error("The update manifest contains an invalid file path.")
    if PurePosixPath(value).name.lower() in {".env", "api_keys.json"}:
        _error("The update manifest attempted to modify credential files.")
    if "\\" in value or ":" in value:
        _error("The update manifest contains an unsafe file path.")
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        _error("The update manifest contains a path traversal entry.")
    if windows and path.parts[0].lower() == "ms-playwright" and (len(path.parts) < 2 or not path.parts[1].lower().startswith("chromium_headless_shell-")):
        _error("The update manifest attempted to modify an unmanaged browser cache.")
    if windows:
        if path.parts[0].lower() in {
            "memory", "reports", "logs", "user_data", "updates",
            "workspace", "uploads", "cloud_state", "sessions", "history",
            "histories", "recordings", "cache", "tmp",
        }:
            _error("The update manifest attempted to modify user data.")
        lowered = value.lower()
        if path.name.lower() in {".env", "api_keys.json"}:
            _error("The update manifest attempted to modify user credentials.")
    elif not value.startswith("Contents/"):
        _error("The macOS update manifest contains a path outside JARVIS.app.")
    return path.as_posix()


def _safe_symlink_target(relative_path: str, target: object) -> bool:
    """Allow internal relative links, including '..', without escaping JARVIS.app."""
    if (
        not isinstance(target, str) or not target
        or target.startswith(("/", "\\"))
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


def _is_macos_merge_only_path(path: str) -> bool:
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


def _hash_stream(stream) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    while chunk := stream.read(1024 * 1024):
        size += len(chunk)
        digest.update(chunk)
    return digest.hexdigest(), size


def validate_delta_archive(
    archive_path: Path | str, *, version: str, from_version: str,
    system: str, machine: str | None = None,
) -> dict:
    """Validate the package, every destination path and every changed-file hash."""
    archive_path = Path(archive_path)
    is_windows = system == "Windows"
    platform_name = "windows" if is_windows else "macos" if system == "Darwin" else ""
    if not platform_name:
        _error("File-level updates are supported only on Windows and macOS.")
    if platform_name == "macos":
        from core.updater import _mac_architecture
        architecture = _mac_architecture(machine)
    else:
        architecture = "x86_64"
    try:
        with zipfile.ZipFile(archive_path, "r") as archive:
            members = archive.infolist()
            names = [member.filename for member in members]
            if not members or len(members) > MAX_DELTA_FILES * 2 + 1 or len(names) != len(set(names)):
                _error("The delta update contains an invalid file list.")
            if "manifest.json" not in names or any(member.flag_bits & 1 for member in members):
                _error("The delta update manifest is missing or the archive is encrypted.")
            if sum(member.file_size for member in members) > MAX_DELTA_UNPACKED_BYTES:
                _error("The delta update expands beyond the permitted size.")
            manifest_bytes = archive.read("manifest.json")
            if len(manifest_bytes) > 4_000_000:
                _error("The delta update manifest is too large.")
            manifest = json.loads(manifest_bytes.decode("utf-8"))
            if not isinstance(manifest, dict) or (
                manifest.get("schema_version") != 1
                or manifest.get("package_type") != "file-delta"
                or manifest.get("platform") != platform_name
                or manifest.get("architecture") != architecture
                or manifest.get("from_version") != from_version
                or manifest.get("version") != version
            ):
                _error("The delta update is not compatible with this JARVIS version or platform.")
            if platform_name == "macos" and manifest.get("bundle_id") != "com.blaackwood.jarvis":
                _error("The delta update does not belong to the official JARVIS app bundle.")

            files, removed = manifest.get("files"), manifest.get("removed")
            if not isinstance(files, list) or not isinstance(removed, list) or len(files) + len(removed) > MAX_DELTA_FILES:
                _error("The delta update manifest has invalid file lists.")
            changed: set[str] = set()
            expected_zip_entries = {"manifest.json"}
            for item in files:
                if not isinstance(item, dict):
                    _error("The delta update manifest contains an invalid file record.")
                rel = _safe_relative(item.get("path"), windows=is_windows)
                if rel in changed:
                    _error("The delta update manifest contains duplicate file paths.")
                changed.add(rel)
                merge_only = (
                    (is_windows and (rel.split("/", 1)[0].lower() in WINDOWS_MERGE_ONLY_ROOTS or (rel.lower().startswith("config/") and rel.lower() != "config/jarvis.ico")))
                    or (platform_name == "macos" and _is_macos_merge_only_path(rel))
                )
                preserve_existing = item.get("preserve_existing", False)
                if not isinstance(preserve_existing, bool) or preserve_existing != merge_only:
                    _error("The delta contains an invalid user-content merge policy.")
                if item.get("type") == "file":
                    size, digest, mode = item.get("size"), item.get("sha256"), item.get("mode")
                    if (
                        not isinstance(size, int) or isinstance(size, bool) or size < 0
                        or not isinstance(digest, str) or not _SHA256.fullmatch(digest)
                        or not isinstance(mode, int) or isinstance(mode, bool) or not 0 <= mode <= 0o777
                    ):
                        _error("The delta update manifest contains invalid file metadata.")
                    payload = f"payload/{rel}"
                    expected_zip_entries.add(payload)
                    try:
                        with archive.open(payload) as stream:
                            actual_hash, actual_size = _hash_stream(stream)
                    except KeyError:
                        _error(f"The delta update is missing payload: {rel}")
                    if actual_size != size or actual_hash != digest:
                        _error(f"The delta update file failed SHA-256 verification: {rel}")
                elif item.get("type") == "symlink" and platform_name == "macos":
                    target = item.get("target")
                    if not _safe_symlink_target(rel, target):
                        _error("The delta update contains an unsafe symbolic link.")
                else:
                    _error("The delta update contains an unsupported file type.")

            removed_paths: set[str] = set()
            for raw in removed:
                rel = _safe_relative(raw, windows=is_windows)
                if rel in removed_paths or rel in changed:
                    _error("The delta update manifest contains conflicting file operations.")
                if (
                    (is_windows and (rel.split("/", 1)[0].lower() in WINDOWS_MERGE_ONLY_ROOTS or (rel.lower().startswith("config/") and rel.lower() != "config/jarvis.ico")))
                    or (platform_name == "macos" and _is_macos_merge_only_path(rel))
                ):
                    _error("The delta attempted to remove user-editable content.")
                removed_paths.add(rel)
            if is_windows:
                lowered_paths = [path.casefold() for path in (changed | removed_paths)]
                if len(lowered_paths) != len(set(lowered_paths)):
                    _error("The Windows delta contains paths that collide by case.")
            all_operations = changed | removed_paths
            for relative in all_operations:
                parts = PurePosixPath(relative).parts
                for depth in range(1, len(parts)):
                    parent = PurePosixPath(*parts[:depth]).as_posix()
                    if parent in all_operations:
                        _error("The delta contains conflicting file and directory operations.")
            if platform_name == "macos" and "Contents/Info.plist" not in changed:
                _error("The macOS delta does not update the app version metadata.")
            if set(names) != expected_zip_entries:
                _error("The delta update archive contains unexpected or missing files.")
            return manifest
    except Exception as exc:
        from core.updater import UpdateError
        if isinstance(exc, UpdateError):
            raise
        if isinstance(exc, (OSError, UnicodeError, zipfile.BadZipFile, KeyError, ValueError, TypeError)):
            raise UpdateError(f"The JARVIS delta update is invalid: {exc}") from exc
        raise


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def write_windows_delta_helper(
    archive_path: Path, target_dir: Path, version: str,
    from_version: str, package_sha256: str, updates_dir: Path,
) -> Path:
    """Create a detached PowerShell helper with per-file rollback."""
    updates_dir.mkdir(parents=True, exist_ok=True)
    script = updates_dir / f"apply-{version}.ps1"
    stage, backup = updates_dir / f"stage-{version}", updates_dir / f"backup-{version}"
    lines = [
        "$ErrorActionPreference = 'Stop'",
        "$ProgressPreference = 'SilentlyContinue'",
        "Add-Type -AssemblyName System.IO.Compression.FileSystem",
        f"$Target = {_ps_quote(str(target_dir.resolve()))}",
        f"$Archive = {_ps_quote(str(archive_path.resolve()))}",
        f"$ExpectedVersion = {_ps_quote(version)}",
        f"$BaseVersion = {_ps_quote(from_version)}",
        f"$ExpectedPackageSha256 = {_ps_quote(package_sha256)}",
        f"$ParentPid = {os.getpid()}",
        f"$Stage = {_ps_quote(str(stage.resolve()))}",
        f"$BackupRoot = {_ps_quote(str(backup.resolve()))}",
        f"$Log = {_ps_quote(str((updates_dir / 'update.log').resolve()))}",
        "$root = [IO.Path]::GetFullPath($Target).TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar",
        "$changes = New-Object System.Collections.Generic.List[object]",
        "$rollbackFailed = $false",
        "function Get-SafeDestination([string]$Relative, [bool]$AllowExistingReparse = $false) {",
        "  if ([string]::IsNullOrWhiteSpace($Relative) -or $Relative.Contains('\') -or $Relative.Contains(':') ) { throw 'Unsafe update path.' }",
        "  $parts = $Relative.Split('/')",
        "  if ($parts -contains '..' -or $parts -contains '.' -or $Relative.StartsWith('/')) { throw 'Unsafe update path.' }",
        "  $lower = $Relative.ToLowerInvariant()",
        "  $topLevel = $lower.Split('/')[0]",
        "  if ($topLevel -in @('memory','reports','logs','user_data','updates','workspace','uploads','cloud_state','sessions','history','histories','recordings','cache','tmp')) { throw 'Update attempted to modify user data.' }",
        "  if ($topLevel -eq 'ms-playwright' -and ($parts.Count -lt 2 -or $parts[1] -notlike 'chromium_headless_shell-*')) { throw 'Update attempted to modify an unmanaged browser cache.' }",
        "  if ([IO.Path]::GetFileName($lower) -in @('.env','api_keys.json')) { throw 'Update attempted to modify credentials.' }",
        "  $full = [IO.Path]::GetFullPath((Join-Path $Target ($Relative.Replace('/', '\'))))",
        "  if (-not $full.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) { throw 'Update path escaped the application directory.' }",
        "  if (Test-Path -LiteralPath $full) { $node = Get-Item -LiteralPath $full -Force; if (($node.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 -and -not $AllowExistingReparse) { throw 'Refusing to replace a Windows reparse point.' } }",
        "  $cursor = Split-Path -Parent $full",
        "  while ($cursor.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {",
        "    if (Test-Path -LiteralPath $cursor) { $node = Get-Item -LiteralPath $cursor -Force; if (($node.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'Refusing to write through a Windows reparse point.' } }",
        "    if ($cursor.TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar) -eq $Target.TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)) { break }",
        "    $cursor = Split-Path -Parent $cursor",
        "  }",
        "  return $full",
        "}",
        "try {",
        "  $targetNode = Get-Item -LiteralPath $Target -Force",
        "  if (($targetNode.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'The JARVIS install directory is a reparse point.' }",
        "  while (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 300 }",
        "  Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessId -ne $PID -and $_.ExecutablePath -and $_.ExecutablePath.StartsWith($root, [StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }",
        "  $archiveHash = (Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash.ToLowerInvariant()",
        "  if ($archiveHash -ne $ExpectedPackageSha256) { throw 'Delta package SHA-256 mismatch.' }",
        "  Remove-Item -LiteralPath $Stage,$BackupRoot -Recurse -Force -ErrorAction SilentlyContinue",
        "  New-Item -ItemType Directory -Path $Stage,$BackupRoot -Force | Out-Null",
        "  [IO.Compression.ZipFile]::ExtractToDirectory($Archive, $Stage)",
        "  $manifest = Get-Content -LiteralPath (Join-Path $Stage 'manifest.json') -Raw | ConvertFrom-Json",
        "  if ($manifest.schema_version -ne 1 -or $manifest.package_type -ne 'file-delta' -or $manifest.platform -ne 'windows' -or $manifest.architecture -ne 'x86_64' -or $manifest.version -ne $ExpectedVersion -or $manifest.from_version -ne $BaseVersion) { throw 'Delta manifest is not compatible with this installation.' }",
        "  foreach ($entry in $manifest.files) {",
        "    if ($entry.type -ne 'file') { throw 'Unsupported Windows delta file type.' }",
        "    $source = Join-Path $Stage ('payload\' + $entry.path.Replace('/', '\'))",
        "    $entryPathLower = ([string]$entry.path).ToLowerInvariant()",
        "    $mergeOnly = ($entryPathLower.Split('/')[0] -in @('agents','plugins','.agents','tools')) -or ($entryPathLower.StartsWith('config/') -and $entryPathLower -ne 'config/jarvis.ico')",
        "    if ([bool]$entry.preserve_existing -ne $mergeOnly) { throw 'Invalid custom-content merge policy.' }",
        "    $null = Get-SafeDestination ([string]$entry.path) ([bool]$entry.preserve_existing)",
        "    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw ('Missing update payload: ' + $entry.path) }",
        "    $item = Get-Item -LiteralPath $source",
        "    $hash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()",
        "    if ($item.Length -ne [long]$entry.size -or $hash -ne [string]$entry.sha256) { throw ('Update file hash mismatch: ' + $entry.path) }",
        "  }",
        "  foreach ($relative in $manifest.removed) {",
        "    $removedPathLower = ([string]$relative).ToLowerInvariant()",
        "    if ($removedPathLower.Split('/')[0] -in @('agents','plugins','.agents','tools') -or ($removedPathLower.StartsWith('config/') -and $removedPathLower -ne 'config/jarvis.ico')) { throw 'Delta attempted to remove user-editable content.' }",
        "    $null = Get-SafeDestination ([string]$relative)",
        "  }",
        "  $operations = @()",
        "  foreach ($entry in $manifest.files) { $operations += [pscustomobject]@{ Path=[string]$entry.path; Source=(Join-Path $Stage ('payload\' + $entry.path.Replace('/', '\'))); Remove=$false; PreserveExisting=[bool]$entry.preserve_existing } }",
        "  foreach ($relative in $manifest.removed) { $operations += [pscustomobject]@{ Path=[string]$relative; Source=$null; Remove=$true } }",
        "  foreach ($operation in $operations) {",
        "    $destination = Get-SafeDestination $operation.Path $operation.PreserveExisting",
        "    if ($operation.PreserveExisting -and (Test-Path -LiteralPath $destination)) { continue }",
        "    if (Test-Path -LiteralPath $destination -PathType Container) { throw ('Update destination is a directory: ' + $operation.Path) }",
        "    $hadOriginal = Test-Path -LiteralPath $destination -PathType Leaf",
        "    $backupPath = Join-Path $BackupRoot ($operation.Path.Replace('/', '\'))",
        "    if ($hadOriginal) { New-Item -ItemType Directory -Path (Split-Path -Parent $backupPath) -Force | Out-Null; Copy-Item -LiteralPath $destination -Destination $backupPath -Force }",
        "    $changes.Add([pscustomobject]@{ Destination=$destination; Backup=$backupPath; HadOriginal=$hadOriginal })",
        "    if ($operation.Remove) { if ($hadOriginal) { Remove-Item -LiteralPath $destination -Force } }",
        "    else {",
        "      New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force | Out-Null",
        "      $temporary = $destination + '.jarvis-update.tmp'",
        "      Copy-Item -LiteralPath $operation.Source -Destination $temporary -Force",
        "      Move-Item -LiteralPath $temporary -Destination $destination -Force",
        "    }",
        "  }",
        "  $exe = Join-Path $Target 'JARVIS.exe'",
        "  if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'JARVIS.exe is missing after the update.' }",
        "  $newProcess = Start-Process -FilePath $exe -WorkingDirectory $Target -PassThru",
        "  Start-Sleep -Seconds 10",
        "  $newProcess.Refresh()",
        "  if ($newProcess.HasExited) { throw 'JARVIS exited immediately after the update.' }",
        "  Remove-Item -LiteralPath $BackupRoot,$Stage -Recurse -Force -ErrorAction SilentlyContinue",
        "} catch {",
        "  $message = $_.Exception.Message",
        "  for ($index = $changes.Count - 1; $index -ge 0; $index--) {",
        "    $change = $changes[$index]",
        "    try {",
        "      if ($change.HadOriginal) {",
        "        if (-not (Test-Path -LiteralPath $change.Backup -PathType Leaf)) { throw ('Missing rollback backup: ' + $change.Backup) }",
        "        New-Item -ItemType Directory -Path (Split-Path -Parent $change.Destination) -Force | Out-Null",
        "        Copy-Item -LiteralPath $change.Backup -Destination $change.Destination -Force",
        "      } elseif (-not $change.HadOriginal) { Remove-Item -LiteralPath $change.Destination -Force -ErrorAction SilentlyContinue }",
        "    } catch { $rollbackFailed = $true; Add-Content -LiteralPath $Log -Value ('Rollback error: ' + $_.Exception.Message) }",
        "  }",
        "  Add-Content -LiteralPath $Log -Value ('Update ' + $ExpectedVersion + ' failed: ' + $message)",
        "  $exe = Join-Path $Target 'JARVIS.exe'",
        "  if (-not $rollbackFailed -and (Test-Path -LiteralPath $exe -PathType Leaf)) { Start-Process -FilePath $exe -WorkingDirectory $Target }",
        "  try { Add-Type -AssemblyName System.Windows.Forms; $notice = if ($rollbackFailed) { 'Rollback was incomplete. A backup was retained at: ' + $BackupRoot } else { 'Your previous application files were restored.' }; [System.Windows.Forms.MessageBox]::Show(($notice + [Environment]::NewLine + $message), 'JARVIS update failed') | Out-Null } catch {}",
        "} finally { Remove-Item -LiteralPath $Stage -Recurse -Force -ErrorAction SilentlyContinue; if (-not $rollbackFailed) { Remove-Item -LiteralPath $BackupRoot -Recurse -Force -ErrorAction SilentlyContinue } else { Add-Content -LiteralPath $Log -Value ('Rollback incomplete; backup retained at ' + $BackupRoot) } }",
        "",
    ]
    script.write_text("\n".join(lines), encoding="utf-8-sig")
    return script


def launch_windows_delta_update(
    archive_path: Path, version: str, from_version: str, package_sha256: str, *,
    install_dir: Path | None = None, updates_dir: Path | None = None,
):
    if sys.platform != "win32":
        _error("Windows file-level updates can only run on Windows.")
    target = install_dir or Path(sys.executable).resolve().parent
    if not (target / "JARVIS.exe").is_file():
        _error("Could not locate the installed JARVIS Windows application directory.")
    directory = updates_dir or (Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "JARVIS" / "updates")
    helper = write_windows_delta_helper(Path(archive_path), target, version, from_version, package_sha256, directory)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(helper)],
            cwd=str(directory), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, close_fds=True, creationflags=flags,
        )
    except OSError as exc:
        _error(f"Could not start the JARVIS incremental updater: {exc}")


def _apple_script_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_macos_delta_helpers(
    archive_path: Path, app_bundle: Path, version: str,
    from_version: str, package_sha256: str, updates_dir: Path,
) -> tuple[Path, Path]:
    """Create a helper that replaces only changed app files and can roll back."""
    updates_dir.mkdir(parents=True, exist_ok=True)
    install_script = updates_dir / f"install-delta-{version}.sh"
    runner_script = updates_dir / f"apply-delta-{version}.sh"
    log_path = updates_dir / "update.log"
    target = app_bundle.resolve()
    install_lines = [
        "#!/bin/bash", "set -euo pipefail",
        f"SOURCE={shlex.quote(str(archive_path.resolve()))}",
        f"TARGET={shlex.quote(str(target))}",
        f"VERSION={shlex.quote(version)}",
        f"BASE_VERSION={shlex.quote(from_version)}",
        f"EXPECTED_PACKAGE_SHA256={shlex.quote(package_sha256)}",
        f"LOG={shlex.quote(str(log_path.resolve()))}",
        'PARENT="$(/usr/bin/dirname "$TARGET")"',
        'TMP_DIR="$(/usr/bin/mktemp -d -t jarvis-delta)"',
        'BACKUP="$PARENT/.JARVIS-delta-backup.$$"',
        'MANIFEST="$TMP_DIR/manifest.plist"',
        'JOURNAL_FILE="$TMP_DIR/journal.txt"',
        'JOURNAL_COUNT=0', 'ROLLBACK_NEEDED=1',
        ': > "$JOURNAL_FILE"',
        'cleanup() { /bin/rm -rf "$TMP_DIR" "$BACKUP" >/dev/null 2>&1 || true; }',
        'safe_relative() { case "$1" in ""|/*|*\\\\*|*:*|../*|*/../*|*/..) return 1 ;; esac; return 0; }',
        'safe_symlink_target() { local rel="$1" target="$2" depth part; case "$target" in ""|/*|*\\\\*|*:* ) return 1 ;; esac; depth="$(printf "%s" "${rel%/*}" | /usr/bin/awk -F/ "{print NF}")"; local -a segments=(); IFS="/" read -r -a segments <<< "$target"; for part in "${segments[@]}"; do case "$part" in ""|.) ;; ..) depth=$((depth-1)); [ "$depth" -ge 0 ] || return 1 ;; *) depth=$((depth+1)) ;; esac; done; return 0; }',
        'is_macos_merge_only_path() { case "$1" in Contents/Resources/_internal/agents/*|Contents/Resources/_internal/plugins/*|Contents/Resources/_internal/.agents/*|Contents/Resources/_internal/tools/*|Contents/Resources/_internal/config/*|Contents/Resources/agents/*|Contents/Resources/plugins/*|Contents/Resources/.agents/*|Contents/Resources/tools/*|Contents/Resources/config/*|Contents/Frameworks/_internal/agents/*|Contents/Frameworks/_internal/plugins/*|Contents/Frameworks/_internal/.agents/*|Contents/Frameworks/_internal/tools/*|Contents/Frameworks/_internal/config/*) return 0 ;; esac; return 1; }',
        'ensure_safe_parent() { local rel="$1" cursor="$TARGET" segment; while [[ "$rel" == */* ]]; do segment="$(printf "%s" "$rel" | /usr/bin/cut -d "/" -f 1)"; rel="$(printf "%s" "$rel" | /usr/bin/cut -d "/" -f 2-)"; cursor="$cursor/$segment"; if [ -L "$cursor" ]; then return 1; fi; done; return 0; }',
        'backup_path() {',
        '  local rel="$1" dest="$TARGET/$1" saved="$BACKUP/files/$1" marker="$BACKUP/created/$1"',
        '  if [ -e "$dest" ] || [ -L "$dest" ]; then /bin/mkdir -p "$(/usr/bin/dirname "$saved")"; /bin/cp -pP "$dest" "$saved";',
        '  else /bin/mkdir -p "$(/usr/bin/dirname "$marker")"; : > "$marker"; fi',
        '  printf "%s\\n" "$rel" >> "$JOURNAL_FILE"; JOURNAL_COUNT=$((JOURNAL_COUNT+1))',
        '}',
        'rollback() {',
        '  local rel dest saved marker failed=0',
        '  while IFS= read -r rel; do',
        '    dest="$TARGET/$rel"; saved="$BACKUP/files/$rel"; marker="$BACKUP/created/$rel"',
        '    /bin/rm -f "$dest" || failed=1',
        '    if [ -e "$saved" ] || [ -L "$saved" ]; then',
        '      /bin/mkdir -p "$(/usr/bin/dirname "$dest")" || failed=1',
        '      /bin/cp -pP "$saved" "$dest" || failed=1',
        '    elif [ -f "$marker" ]; then /bin/rm -f "$dest" || failed=1; fi',
        '  done < <(/usr/bin/tail -r "$JOURNAL_FILE")',
        '  /usr/bin/codesign --force --deep --sign - --timestamp=none "$TARGET" >/dev/null 2>&1 || failed=1',
        '  return "$failed"',
        '}',
        'on_exit() {',
        '  local status=$? rollback_status=0',
        '  trap - EXIT',
        '  if [ "$status" -ne 0 ] && [ "$ROLLBACK_NEEDED" -eq 1 ]; then',
        '    rollback || rollback_status=$?',
        '    if [ "$rollback_status" -eq 0 ]; then',
        '      echo "Incremental update failed; previous app files were restored (exit $status)." >> "$LOG"',
        '      cleanup',
        '    else',
        '      /bin/rm -rf "$TMP_DIR" >/dev/null 2>&1 || true',
        '      echo "ROLLBACK FAILED; backup retained at $BACKUP. Do not delete it." >> "$LOG"',
        '    fi',
        '  else',
        '    cleanup',
        '  fi',
        '  exit "$status"',
        '}',
        'trap on_exit EXIT',
        'ACTUAL_PACKAGE_SHA256="$(/usr/bin/shasum -a 256 "$SOURCE")"; ACTUAL_PACKAGE_SHA256="${ACTUAL_PACKAGE_SHA256%% *}"',
        'test "$EXPECTED_PACKAGE_SHA256" = "$ACTUAL_PACKAGE_SHA256"',
        '/usr/bin/ditto -x -k "$SOURCE" "$TMP_DIR"',
        '/usr/bin/plutil -convert xml1 -o "$MANIFEST" "$TMP_DIR/manifest.json"',
        'BUNDLE_ID="$(/usr/libexec/PlistBuddy -c "Print :bundle_id" "$MANIFEST")"',
        'BUNDLE_VERSION="$(/usr/libexec/PlistBuddy -c "Print :version" "$MANIFEST")"',
        'BUNDLE_BASE="$(/usr/libexec/PlistBuddy -c "Print :from_version" "$MANIFEST")"',
        'PLATFORM="$(/usr/libexec/PlistBuddy -c "Print :platform" "$MANIFEST")"',
        'ARCH="$(/usr/libexec/PlistBuddy -c "Print :architecture" "$MANIFEST")"',
        'CURRENT_ID="$(/usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "$TARGET/Contents/Info.plist")"',
        'CURRENT_VERSION="$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$TARGET/Contents/Info.plist")"',
        'CURRENT_ARCH="$(/usr/bin/lipo -archs "$TARGET/Contents/MacOS/JARVIS")"',
        'test "$BUNDLE_ID" = "com.blaackwood.jarvis" && test "$BUNDLE_VERSION" = "$VERSION" && test "$BUNDLE_BASE" = "$BASE_VERSION"',
        'test "$PLATFORM" = "macos" && test "$ARCH" = "$CURRENT_ARCH" && test "$CURRENT_ID" = "com.blaackwood.jarvis" && test "$CURRENT_VERSION" = "$BASE_VERSION"',
        '/bin/mkdir -p "$BACKUP"',
        'INDEX=0',
        'while /usr/libexec/PlistBuddy -c "Print :files:$INDEX:path" "$MANIFEST" >/dev/null 2>&1; do',
        '  REL="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:path" "$MANIFEST")"; TYPE="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:type" "$MANIFEST")"',
        '  safe_relative "$REL" || { echo "Unsafe update path: $REL" >&2; exit 1; }',
        '  PRESERVE_EXISTING="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:preserve_existing" "$MANIFEST" 2>/dev/null || echo false)"',
        '  EXPECTED_PRESERVE=false; if is_macos_merge_only_path "$REL"; then EXPECTED_PRESERVE=true; fi',
        '  test "$PRESERVE_EXISTING" = "$EXPECTED_PRESERVE"',
        '  if [ "$TYPE" = "file" ]; then',
        '    SRC="$TMP_DIR/payload/$REL"; EXPECTED_SIZE="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:size" "$MANIFEST")"; EXPECTED_HASH="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:sha256" "$MANIFEST")"',
        '    ACTUAL_SIZE="$(/usr/bin/stat -f%z "$SRC")"; ACTUAL_HASH="$(/usr/bin/shasum -a 256 "$SRC")"; ACTUAL_HASH="${ACTUAL_HASH%% *}"',
        '    test "$EXPECTED_SIZE" = "$ACTUAL_SIZE" && test "$EXPECTED_HASH" = "$ACTUAL_HASH"',
        '  elif [ "$TYPE" = "symlink" ]; then LINK_TARGET="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:target" "$MANIFEST")"; safe_symlink_target "$REL" "$LINK_TARGET" || exit 1;',
        '  else exit 1; fi',
        '  INDEX=$((INDEX+1))',
        'done',
        'INDEX=0',
        'while /usr/libexec/PlistBuddy -c "Print :removed:$INDEX" "$MANIFEST" >/dev/null 2>&1; do REL="$(/usr/libexec/PlistBuddy -c "Print :removed:$INDEX" "$MANIFEST")"; safe_relative "$REL" || exit 1; if is_macos_merge_only_path "$REL"; then echo "Delta attempted to remove user-editable app content: $REL" >&2; exit 1; fi; INDEX=$((INDEX+1)); done',
        'INDEX=0',
        'while /usr/libexec/PlistBuddy -c "Print :files:$INDEX:path" "$MANIFEST" >/dev/null 2>&1; do',
        '  REL="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:path" "$MANIFEST")"; TYPE="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:type" "$MANIFEST")"',
        '  MODE="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:mode" "$MANIFEST" 2>/dev/null || echo 493)"; PRESERVE_EXISTING="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:preserve_existing" "$MANIFEST" 2>/dev/null || echo false)"; DEST="$TARGET/$REL"; STAGED="$TMP_DIR/staged/$REL"',
        '  ensure_safe_parent "$REL" || { echo "Refusing to write through a symlinked app directory: $REL" >&2; exit 1; }',
        '  if [ "$PRESERVE_EXISTING" = "true" ] && { [ -e "$DEST" ] || [ -L "$DEST" ]; }; then INDEX=$((INDEX+1)); continue; fi',
        '  /bin/mkdir -p "$(/usr/bin/dirname "$STAGED")"',
        '  if [ "$TYPE" = "file" ]; then /bin/cp -p "$TMP_DIR/payload/$REL" "$STAGED"; /bin/chmod "$(printf "%o" "$MODE")" "$STAGED";',
        '  else LINK_TARGET="$(/usr/libexec/PlistBuddy -c "Print :files:$INDEX:target" "$MANIFEST")"; /bin/ln -s "$LINK_TARGET" "$STAGED"; fi',
        '  if [ -d "$DEST" ] && [ ! -L "$DEST" ]; then echo "Refusing to replace a directory containing possible user data: $REL" >&2; exit 1; fi',
        '  backup_path "$REL"; /bin/mkdir -p "$(/usr/bin/dirname "$DEST")"; /bin/mv -f "$STAGED" "$DEST"; INDEX=$((INDEX+1))',
        'done',
        'INDEX=0',
        'while /usr/libexec/PlistBuddy -c "Print :removed:$INDEX" "$MANIFEST" >/dev/null 2>&1; do REL="$(/usr/libexec/PlistBuddy -c "Print :removed:$INDEX" "$MANIFEST")"; DEST="$TARGET/$REL"; ensure_safe_parent "$REL" || { echo "Refusing to remove through a symlinked app directory: $REL" >&2; exit 1; }; if [ -d "$DEST" ] && [ ! -L "$DEST" ]; then echo "Refusing to remove a directory containing possible user data: $REL" >&2; exit 1; fi; if [ -e "$DEST" ] || [ -L "$DEST" ]; then backup_path "$REL"; /bin/rm -f "$DEST"; fi; INDEX=$((INDEX+1)); done',
        'NEW_VERSION="$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$TARGET/Contents/Info.plist")"; test "$NEW_VERSION" = "$VERSION"',
        '/usr/bin/codesign --force --deep --sign - --timestamp=none "$TARGET"',
        '/usr/bin/codesign --verify --deep --strict "$TARGET"',
        'ROLLBACK_NEEDED=0; echo "Updated JARVIS to $VERSION using changed files only." >> "$LOG"',
        "",
    ]
    install_script.write_text("\n".join(install_lines), encoding="utf-8")
    install_script.chmod(0o700)

    install_command = f"/bin/bash {shlex.quote(str(install_script))} >> {shlex.quote(str(log_path))} 2>&1"
    apple_script = f"do shell script {_apple_script_string(install_command)} with administrator privileges"
    runner_lines = [
        "#!/bin/bash", "set -u", 'APP_PID="$1"',
        f"TARGET={shlex.quote(str(target))}", f"INSTALL_SCRIPT={shlex.quote(str(install_script))}",
        f"LOG={shlex.quote(str(log_path))}", 'PARENT="$(/usr/bin/dirname "$TARGET")"',
        'while /bin/kill -0 "$APP_PID" 2>/dev/null; do /bin/sleep 0.5; done',
        'if [ -w "$PARENT" ]; then /bin/bash "$INSTALL_SCRIPT" >> "$LOG" 2>&1; RESULT=$?',
        "else",
        f"  /usr/bin/osascript -e {shlex.quote(apple_script)} >> \"$LOG\" 2>&1; RESULT=$?",
        "fi",
        'if [ "$RESULT" -eq 0 ]; then /usr/bin/open -a "$TARGET"; /usr/bin/osascript -e \'display notification "JARVIS was updated and restarted." with title "JARVIS"\' >/dev/null 2>&1 || true',
        'else /usr/bin/osascript -e \'display alert "JARVIS update failed" message "The previous app files were restored. Check ~/Library/Application Support/JARVIS/updates/update.log."\' >/dev/null 2>&1 || true; fi',
        "",
    ]
    runner_script.write_text("\n".join(runner_lines), encoding="utf-8")
    runner_script.chmod(0o700)
    return install_script, runner_script


def launch_macos_delta_update(
    archive_path: Path, version: str, from_version: str, package_sha256: str, *,
    app_bundle: Path | None = None, updates_dir: Path | None = None,
):
    if sys.platform != "darwin":
        _error("macOS file-level updates can only run on macOS.")
    from core.updater import _find_macos_app_bundle
    target = app_bundle or _find_macos_app_bundle()
    if target.suffix != ".app" or not (target / "Contents" / "Info.plist").is_file():
        _error("The macOS update destination is not a valid JARVIS.app bundle.")
    directory = updates_dir or Path.home() / "Library" / "Application Support" / "JARVIS" / "updates"
    _, runner = write_macos_delta_helpers(Path(archive_path), target, version, from_version, package_sha256, directory)
    try:
        return subprocess.Popen(
            ["/bin/bash", str(runner), str(os.getpid())], cwd=str(directory),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, start_new_session=True,
        )
    except OSError as exc:
        _error(f"Could not start the JARVIS incremental updater: {exc}")
