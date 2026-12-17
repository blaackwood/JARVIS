from __future__ import annotations

import json
import sys
import types

import pytest

from core import credential_store
from memory import config_manager as config


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    config_dir = tmp_path / "config"
    config_file = config_dir / "api_keys.json"
    monkeypatch.setattr(config, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(config, "CONFIG_FILE", config_file)

    vault = {"value": ""}
    def get_value():
        return vault["value"]

    def set_value(value):
        if vault.get("fail_write"):
            raise credential_store.CredentialStoreError("vault unavailable")
        vault["value"] = value

    def delete_value():
        if vault.get("fail_delete"):
            raise credential_store.CredentialStoreError("vault unavailable")
        vault["value"] = ""

    monkeypatch.setattr(config, "_get_vault_secret", get_value)
    monkeypatch.setattr(config, "_set_vault_secret", set_value)
    monkeypatch.setattr(config, "_delete_vault_secret", delete_value)
    return config_file, vault


def test_save_api_key_writes_only_to_vault(isolated_config):
    path, vault = isolated_config
    secret = "AIza" + "s" * 40

    config.save_api_keys(secret)

    assert vault["value"] == secret
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert "gemini_api_key" not in saved
    assert secret not in path.read_text(encoding="utf-8")
    assert "gemini_api_key" not in config.load_api_keys()
    assert config.get_gemini_key() == secret


def test_legacy_plaintext_key_is_migrated_and_removed(isolated_config):
    path, vault = isolated_config
    secret = "AIza" + "l" * 40
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "assistant_name": "JARVIS",
        "gemini_api_key": secret,
        "ui_color": "#8262ff",
    }), encoding="utf-8")

    assert config.get_gemini_key() == secret
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == {"assistant_name": "JARVIS", "ui_color": "#8262ff"}
    assert vault["value"] == secret


def test_settings_reader_does_not_expose_or_destroy_legacy_key(isolated_config):
    path, vault = isolated_config
    secret = "AIza" + "v" * 40
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "gemini_api_key": secret,
        "assistant_name": "JARVIS",
    }), encoding="utf-8")

    settings = config.load_api_keys()

    assert settings == {"assistant_name": "JARVIS"}
    assert secret not in repr(settings)
    assert json.loads(path.read_text(encoding="utf-8"))["gemini_api_key"] == secret
    assert vault["value"] == ""


def test_legacy_key_is_preserved_when_vault_is_unavailable(isolated_config):
    path, vault = isolated_config
    secret = "AIza" + "p" * 40
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"gemini_api_key": secret}), encoding="utf-8")
    vault["fail_write"] = True

    with pytest.raises(credential_store.CredentialStoreError):
        config.get_gemini_key()

    # A failed migration must not destroy the only copy of the user's key.
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["gemini_api_key"] == secret
    assert vault["value"] == ""


def test_existing_vault_value_wins_over_legacy_copy(isolated_config):
    path, vault = isolated_config
    legacy = "AIza" + "a" * 40
    current = "AIza" + "b" * 40
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"gemini_api_key": legacy, "user_name": "Alex"}), encoding="utf-8")
    vault["value"] = current

    assert config.get_gemini_key() == current
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == {"user_name": "Alex"}
    assert vault["value"] == current


def test_update_config_routes_gemini_key_out_of_json(isolated_config):
    path, vault = isolated_config
    secret = "AIza" + "u" * 40

    config.update_config(gemini_api_key=secret, assistant_name="JARVIS")

    assert vault["value"] == secret
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == {"assistant_name": "JARVIS"}


def test_unrelated_setting_update_migrates_legacy_key_first(isolated_config):
    path, vault = isolated_config
    secret = "AIza" + "m" * 40
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"gemini_api_key": secret}), encoding="utf-8")

    config.update_config(camera_index=2)

    assert vault["value"] == secret
    assert json.loads(path.read_text(encoding="utf-8")) == {"camera_index": 2}


def test_unrelated_setting_update_preserves_legacy_key_when_vault_fails(isolated_config):
    path, vault = isolated_config
    secret = "AIza" + "f" * 40
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"gemini_api_key": secret}), encoding="utf-8")
    vault["fail_write"] = True

    with pytest.raises(credential_store.CredentialStoreError):
        config.update_config(camera_index=2)

    assert json.loads(path.read_text(encoding="utf-8")) == {"gemini_api_key": secret}
    assert vault["value"] == ""


def test_removing_credential_clears_json_before_vault(isolated_config):
    path, vault = isolated_config
    secret = "AIza" + "r" * 40
    config.save_api_keys(secret)

    config.save_api_keys("")

    assert vault["value"] == ""
    assert "gemini_api_key" not in json.loads(path.read_text(encoding="utf-8"))


def _fake_keyring(backend_module: str, priority: int = 1):
    backend_type = type(
        "FakeBackend", (), {"__module__": backend_module, "priority": priority}
    )
    backend = backend_type()
    calls = {"value": ""}
    module = types.SimpleNamespace(
        get_keyring=lambda: backend,
        get_password=lambda service, account: calls["value"],
        set_password=lambda service, account, value: calls.update(value=value),
        delete_password=lambda service, account: calls.update(value=""),
    )
    return module, calls


@pytest.mark.parametrize(
    ("platform", "backend"),
    [
        ("win32", "keyring.backends.Windows"),
        ("darwin", "keyring.backends.macOS"),
        ("linux", "keyring.backends.SecretService"),
        ("linux", "keyring.backends.kwallet"),
    ],
)
def test_native_os_backends_are_accepted(monkeypatch, platform, backend):
    module, _ = _fake_keyring(backend)
    monkeypatch.setattr(credential_store.sys, "platform", platform)
    monkeypatch.setitem(sys.modules, "keyring", module)

    assert credential_store._keyring() is module


def test_third_party_or_file_backend_is_rejected(monkeypatch):
    module, _ = _fake_keyring("keyrings.alt.file")
    monkeypatch.setattr(credential_store.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "keyring", module)

    with pytest.raises(credential_store.CredentialStoreError):
        credential_store._keyring()


def test_zero_priority_backend_is_rejected(monkeypatch):
    module, _ = _fake_keyring("keyring.backends.Windows", priority=0)
    monkeypatch.setattr(credential_store.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "keyring", module)

    with pytest.raises(credential_store.CredentialStoreError):
        credential_store._keyring()


def test_vault_write_is_read_back_verified(monkeypatch):
    module, calls = _fake_keyring("keyring.backends.Windows")
    monkeypatch.setattr(credential_store.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "keyring", module)

    credential_store.set_secret("JARVIS.Gemini", "test-secret", "primary")
    assert calls["value"] == "test-secret"

    module.get_password = lambda service, account: ""
    with pytest.raises(credential_store.CredentialStoreError):
        credential_store.set_secret("JARVIS.Gemini", "not-persisted", "primary")
