import unittest
from types import SimpleNamespace
from unittest.mock import patch

from gui.window import MainWindow


class FirstRunApiGateTests(unittest.TestCase):
    def test_missing_key_keeps_setup_locked(self):
        with patch("gui.window._read_full_config", return_value={}), patch(
            "memory.config_manager.has_gemini_key", return_value=False
        ):
            self.assertFalse(MainWindow._check_config(SimpleNamespace()))

    def test_short_or_unavailable_key_keeps_setup_locked(self):
        config = {"os_system": "windows"}
        with patch("gui.window._read_full_config", return_value=config), patch(
            "memory.config_manager.has_gemini_key", return_value=False
        ):
            self.assertFalse(MainWindow._check_config(SimpleNamespace()))

    def test_local_only_without_personal_key_stays_locked(self):
        config = {"os_system": "windows", "local_only": True}
        with patch("gui.window._read_full_config", return_value=config), patch(
            "memory.config_manager.has_gemini_key", return_value=False
        ):
            self.assertFalse(MainWindow._check_config(SimpleNamespace()))

    def test_valid_vault_key_stays_valid_with_local_or_alternate_provider(self):
        config = {
            "os_system": "windows",
            "local_only": True,
            "providers": {"mode": "pipeline"},
        }
        with patch("gui.window._read_full_config", return_value=config), patch(
            "memory.config_manager.has_gemini_key", return_value=True
        ):
            self.assertTrue(MainWindow._check_config(SimpleNamespace()))

    def test_vault_key_releases_setup_gate_without_secret_in_config(self):
        config = {"os_system": "windows", "local_only": False}
        with patch("gui.window._read_full_config", return_value=config), patch(
            "memory.config_manager.has_gemini_key", return_value=True
        ):
            self.assertTrue(MainWindow._check_config(SimpleNamespace()))

    def test_vault_failure_keeps_setup_locked(self):
        config = {"os_system": "windows"}
        with patch("gui.window._read_full_config", return_value=config), patch(
            "memory.config_manager.has_gemini_key",
            side_effect=RuntimeError("locked"),
        ):
            self.assertFalse(MainWindow._check_config(SimpleNamespace()))

    def test_setup_cannot_be_saved_without_validation_flag(self):
        with self.assertRaisesRegex(ValueError, "validated"):
            MainWindow._on_setup_done(
                SimpleNamespace(), "AIza" + "x" * 35, "Windows"
            )


if __name__ == "__main__":
    unittest.main()
