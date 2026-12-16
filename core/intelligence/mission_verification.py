"""Deterministic, read-only checks used to verify Mission Commander steps.

Only paths inside the mission workspace or the user's home directory are
eligible. File contents are never returned; checks expose boolean results and
small metadata only.
"""
from __future__ import annotations

import csv
import os
import platform
import subprocess
import time
from pathlib import Path
from typing import Callable


class MissionVerificationError(ValueError):
    """A verification request is invalid or outside the permitted scope."""


class MissionVerifier:
    MAX_TEXT_FILE_BYTES = 2 * 1024 * 1024

    def __init__(
        self,
        workdir: Path,
        home: Path | None = None,
        process_probe: Callable[[], list[str]] | None = None,
    ):
        self.workdir = Path(workdir).resolve()
        self.home = Path(home or Path.home()).resolve()
        self.process_probe = process_probe or self._list_process_names

    def _resolve_path(self, raw: str) -> Path:
        raw = str(raw or "").strip()
        if not raw or len(raw) > 1024:
            raise MissionVerificationError("path must contain 1-1024 characters")
        candidate = Path(os.path.expandvars(raw)).expanduser()
        if not candidate.is_absolute():
            candidate = self.workdir / candidate
        resolved = candidate.resolve(strict=False)
        allowed = (self.workdir, self.home)
        if not any(resolved == root or resolved.is_relative_to(root) for root in allowed):
            raise MissionVerificationError(
                "verification is limited to the mission workspace and the user's home directory"
            )
        return resolved

    @staticmethod
    def _list_process_names() -> list[str]:
        if platform.system() == "Windows":
            result = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=5, check=False,
            )
            if result.returncode != 0:
                raise MissionVerificationError("Windows process list is unavailable")
            names = []
            for row in csv.reader(result.stdout.splitlines()):
                if row:
                    names.append(row[0])
            return names
        result = subprocess.run(
            ["ps", "-axo", "comm="],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if result.returncode != 0:
            raise MissionVerificationError("process list is unavailable")
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]

    def verify(self, action: str, **params) -> dict:
        action = str(action or "").strip().lower()
        checked_at = time.time()

        if action == "process_running":
            name = str(params.get("process_name") or "").strip()
            if not name or len(name) > 180 or "/" in name or chr(92) in name:
                raise MissionVerificationError("process_name must be a simple executable name")
            wanted = Path(name).name.casefold()
            matches = sorted({
                Path(item.strip().strip('"')).name
                for item in self.process_probe()
                if Path(item.strip().strip('"')).name.casefold() == wanted
            })
            return {
                "passed": bool(matches),
                "action": action,
                "checked_at": checked_at,
                "evidence": {"process_name": name, "matches": matches[:5]},
                "message": "Process is running" if matches else "Process was not found",
            }

        if action == "file_exists":
            path = self._resolve_path(params.get("path", ""))
            expected = str(params.get("kind") or "any").strip().lower()
            if expected not in {"any", "file", "directory"}:
                raise MissionVerificationError("kind must be any, file or directory")
            is_file = path.is_file()
            is_dir = path.is_dir()
            passed = path.exists() and (
                expected == "any" or (expected == "file" and is_file)
                or (expected == "directory" and is_dir)
            )
            evidence = {
                "path": str(path),
                "kind": "file" if is_file else "directory" if is_dir else "missing",
            }
            if is_file:
                evidence["size_bytes"] = path.stat().st_size
            return {
                "passed": passed, "action": action, "checked_at": checked_at,
                "evidence": evidence,
                "message": "Expected path exists" if passed else "Expected path or type was not found",
            }

        if action == "file_contains":
            path = self._resolve_path(params.get("path", ""))
            needle = str(params.get("text") or "")
            if not needle or len(needle) > 1000:
                raise MissionVerificationError("text must contain 1-1000 characters")
            if not path.is_file():
                passed = False
                size = None
            else:
                size = path.stat().st_size
                if size > self.MAX_TEXT_FILE_BYTES:
                    raise MissionVerificationError("file is too large for a safe text verification (2 MB limit)")
                try:
                    contents = path.read_text(encoding="utf-8-sig")
                except UnicodeError as exc:
                    raise MissionVerificationError("file is not valid UTF-8 text") from exc
                case_sensitive = bool(params.get("case_sensitive", False))
                haystack = contents if case_sensitive else contents.casefold()
                target = needle if case_sensitive else needle.casefold()
                passed = target in haystack
            return {
                "passed": passed, "action": action, "checked_at": checked_at,
                "evidence": {"path": str(path), "size_bytes": size, "matched": passed},
                "message": "Expected text was found" if passed else "Expected text was not found",
            }

        if action == "directory_contains":
            path = self._resolve_path(params.get("path", ""))
            name = str(params.get("name") or "").strip()
            if not name or len(name) > 255 or name in {".", ".."} or "/" in name or chr(92) in name:
                raise MissionVerificationError("name must be a simple directory entry name")
            if not path.is_dir():
                passed = False
            else:
                wanted = name.casefold()
                passed = any(child.name.casefold() == wanted for child in path.iterdir())
            return {
                "passed": passed, "action": action, "checked_at": checked_at,
                "evidence": {"path": str(path), "entry_name": name, "matched": passed},
                "message": "Expected directory entry was found" if passed else "Expected directory entry was not found",
            }

        raise MissionVerificationError(
            "action must be file_exists, file_contains, directory_contains or process_running"
        )
