from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import app_paths


class AppPathTests(unittest.TestCase):
    def test_source_mode_uses_the_project_root(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(app_paths.app_data_dir(), root)

    def test_windows_frozen_mode_keeps_executable_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / "JARVIS.exe"
            patches = (
                mock.patch.object(app_paths.sys, "frozen", True, create=True),
                mock.patch.object(app_paths.platform, "system", return_value="Windows"),
                mock.patch.object(app_paths.sys, "executable", str(executable)),
            )
            with patches[0], patches[1], patches[2]:
                self.assertEqual(app_paths.app_data_dir(), executable.resolve().parent)
    def test_merge_tree_preserves_user_files_unless_overwrite_is_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "bundle"
            target = Path(tmp) / "user"
            source.mkdir()
            target.mkdir()
            (source / "built_in.py").write_text("new built-in", encoding="utf-8")
            (source / "new_skill.md").write_text("new skill", encoding="utf-8")
            (target / "built_in.py").write_text("user copy", encoding="utf-8")
            (target / "my_plugin.py").write_text("custom plugin", encoding="utf-8")

            app_paths._merge_tree(source, target, overwrite=False)
            self.assertEqual((target / "built_in.py").read_text(encoding="utf-8"), "user copy")
            self.assertEqual((target / "new_skill.md").read_text(encoding="utf-8"), "new skill")
            self.assertEqual((target / "my_plugin.py").read_text(encoding="utf-8"), "custom plugin")

            app_paths._merge_tree(source, target, overwrite=True)
            self.assertEqual((target / "built_in.py").read_text(encoding="utf-8"), "new built-in")

    def test_macos_bootstrap_copies_runtime_and_keeps_user_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            resources = root / "Resources"
            destination = root / "Application Support" / "JARVIS"

            for name in app_paths._REPLACE_ON_UPGRADE:
                folder = resources / name
                folder.mkdir(parents=True)
                (folder / "runtime.py").write_text(name, encoding="utf-8")

            for name in app_paths._MERGE_ON_UPGRADE:
                folder = resources / name
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "default.txt").write_text(name, encoding="utf-8")

            (resources / ".agents" / "skills" / "humanizer").mkdir(parents=True)
            (resources / ".agents" / "skills" / "humanizer" / "SKILL.md").write_text(
                "Humanizer skill", encoding="utf-8"
            )
            (resources / "ms-playwright" / "chromium").mkdir(parents=True)
            (resources / "ms-playwright" / "chromium" / "browser").write_text(
                "headless shell", encoding="utf-8"
            )
            (resources / "main.py").write_text("frozen entry point", encoding="utf-8")
            (resources / "JARVIS-Tasks").write_text("worker binary", encoding="utf-8")

            (destination / "config").mkdir(parents=True)
            (destination / "config" / "api_keys.json").write_text(
                '{"gemini_api_key":"user-key"}', encoding="utf-8"
            )
            (destination / "agents").mkdir(parents=True)
            (destination / "agents" / "my-agent.md").write_text(
                "user agent", encoding="utf-8"
            )
            (destination / ".agents" / "skills" / "custom").mkdir(parents=True)
            (destination / ".agents" / "skills" / "custom" / "SKILL.md").write_text(
                "user skill", encoding="utf-8"
            )
            (destination / "plugins").mkdir(parents=True)
            (destination / "plugins" / "built_in.py").write_text(
                "old plugin", encoding="utf-8"
            )
            (resources / "plugins" / "built_in.py").write_text(
                "new plugin", encoding="utf-8"
            )
            (resources / "plugins" / "default.txt").write_text(
                "plugin defaults", encoding="utf-8"
            )

            patches = (
                mock.patch.object(app_paths.sys, "frozen", True, create=True),
                mock.patch.object(app_paths.platform, "system", return_value="Darwin"),
                mock.patch.object(app_paths, "app_data_dir", return_value=destination),
                mock.patch.object(app_paths, "_bundle_details", return_value=(resources, "0.2.1.7")),
            )
            with patches[0], patches[1], patches[2], patches[3]:
                result = app_paths.bootstrap_app_data()

            self.assertEqual(result, destination)
            self.assertEqual(
                (destination / "config" / "api_keys.json").read_text(encoding="utf-8"),
                '{"gemini_api_key":"user-key"}',
            )
            self.assertEqual((destination / "agents" / "my-agent.md").read_text(encoding="utf-8"), "user agent")
            self.assertEqual(
                (destination / ".agents" / "skills" / "custom" / "SKILL.md").read_text(encoding="utf-8"),
                "user skill",
            )
            self.assertEqual(
                (destination / ".agents" / "skills" / "humanizer" / "SKILL.md").read_text(encoding="utf-8"),
                "Humanizer skill",
            )
            self.assertEqual((destination / "plugins" / "built_in.py").read_text(encoding="utf-8"), "old plugin")
            self.assertEqual((destination / "plugins" / "default.txt").read_text(encoding="utf-8"), "plugin defaults")
            self.assertEqual(
                (destination / "ms-playwright" / "chromium" / "browser").read_text(encoding="utf-8"),
                "headless shell",
            )
            self.assertEqual((destination / "main.py").read_text(encoding="utf-8"), "frozen entry point")
            self.assertTrue((destination / "JARVIS-Tasks").stat().st_mode & 0o111)
            self.assertEqual((destination / ".bundle-version").read_text(encoding="utf-8").strip(), "0.2.1.7")


if __name__ == "__main__":
    unittest.main()
