from __future__ import annotations

import json

import pytest

from core.intelligence import mqtt_settings
from core.intelligence.mqtt_bridge import MQTTBridge, MQTTBridgeError
from core.intelligence.mqtt_settings import MQTTSettingsError


class FakeKeyring:
    def __init__(self):
        self.values = {}
        self.priority = 1

    def get_keyring(self):
        return self

    def get_password(self, service, account):
        return self.values.get((service, account))

    def set_password(self, service, account, value):
        self.values[(service, account)] = value

    def delete_password(self, service, account):
        if (service, account) not in self.values:
            raise PasswordDeleteError()
        del self.values[(service, account)]


class PasswordDeleteError(Exception):
    pass


@pytest.fixture
def isolated_settings(tmp_path, monkeypatch):
    vault = FakeKeyring()
    path = tmp_path / "config" / "iot_settings.json"
    monkeypatch.setattr(mqtt_settings, "_settings_path", lambda: path)
    monkeypatch.setattr(mqtt_settings, "_keyring", lambda: vault)
    return path, vault


def _settings():
    return {
        "host": "mqtt.example.test",
        "port": 8883,
        "tls": True,
        "username": "jarvis-client",
        "tls_ca": "",
        "devices": {
            "office_temperature": {
                "name": "Office temperature",
                "kind": "sensor",
                "state_topic": "jarvis/office/temperature",
            },
            "desk_lamp": {
                "name": "Desk lamp",
                "kind": "light",
                "state_topic": "jarvis/desk/lamp/state",
                "command_topic": "jarvis/desk/lamp/set",
            },
        },
    }


def test_save_keeps_broker_password_out_of_json_and_in_native_vault(isolated_settings):
    path, vault = isolated_settings

    saved = mqtt_settings.save_mqtt_settings(_settings(), password="never-write-this")

    raw = path.read_text(encoding="utf-8")
    assert saved["host"] == "mqtt.example.test"
    assert "never-write-this" not in raw
    assert "password" not in json.loads(raw)
    assert vault.get_password("JARVIS.MQTT", "default") == "never-write-this"
    assert mqtt_settings.get_mqtt_password() == "never-write-this"


def test_saved_configuration_is_loaded_by_the_default_mqtt_bridge(isolated_settings):
    path, _vault = isolated_settings
    mqtt_settings.save_mqtt_settings(_settings(), password="secure-password")

    bridge = MQTTBridge()

    assert bridge.host == "mqtt.example.test"
    assert bridge.port == 8883
    assert bridge.use_tls is True
    assert bridge.username == "jarvis-client"
    assert bridge.password == "secure-password"
    assert bridge.devices["office_temperature"].kind == "sensor"
    assert bridge.devices["desk_lamp"].controllable is True


def test_blank_password_keeps_the_existing_vault_secret(isolated_settings):
    path, vault = isolated_settings
    mqtt_settings.save_mqtt_settings(_settings(), password="existing-secret")

    changed = _settings()
    changed["port"] = 9883
    mqtt_settings.save_mqtt_settings(changed, password="")

    assert mqtt_settings.get_mqtt_password() == "existing-secret"
    assert mqtt_settings.load_mqtt_settings()["port"] == 9883


def test_invalid_settings_do_not_replace_the_last_saved_configuration(isolated_settings):
    path, _vault = isolated_settings
    mqtt_settings.save_mqtt_settings(_settings(), password="existing-secret")
    before = path.read_text(encoding="utf-8")

    invalid = _settings()
    invalid["host"] = "mqtt.example.test/path"
    with pytest.raises(MQTTSettingsError):
        mqtt_settings.save_mqtt_settings(invalid, password="new-secret")

    assert path.read_text(encoding="utf-8") == before
    assert mqtt_settings.get_mqtt_password() == "existing-secret"


def test_username_requires_a_password_in_the_vault_or_current_form(isolated_settings):
    _path, _vault = isolated_settings
    with pytest.raises(MQTTSettingsError, match="Enter the broker password"):
        mqtt_settings.save_mqtt_settings(_settings(), password="")


def test_clearing_username_removes_the_stored_password(isolated_settings):
    _path, _vault = isolated_settings
    mqtt_settings.save_mqtt_settings(_settings(), password="existing-secret")
    changed = _settings()
    changed["username"] = ""
    mqtt_settings.save_mqtt_settings(changed, password="")

    assert mqtt_settings.get_mqtt_password() == ""


def test_mqtt_bridge_environment_overrides_saved_gui_configuration(isolated_settings):
    _path, _vault = isolated_settings
    mqtt_settings.save_mqtt_settings(_settings(), password="saved-secret")

    bridge = MQTTBridge(env={
        "JARVIS_MQTT_HOST": "192.168.1.20",
        "JARVIS_MQTT_PORT": "1883",
        "JARVIS_MQTT_TLS": "false",
        "JARVIS_MQTT_USERNAME": "",
        "JARVIS_MQTT_PASSWORD": "",
        "JARVIS_MQTT_DEVICES_JSON": json.dumps({
            "sensor": {"kind": "sensor", "state_topic": "test/sensor"}
        }),
    })
    assert bridge.host == "192.168.1.20"
    assert bridge.use_tls is False
    assert set(bridge.devices) == {"sensor"}


def test_saved_devices_are_still_validated_by_the_mqtt_allow_list(isolated_settings):
    _path, _vault = isolated_settings
    invalid = _settings()
    invalid["devices"] = {
        "front_door": {
            "name": "Front door lock",
            "kind": "lock",
            "state_topic": "home/lock/state",
            "command_topic": "home/lock/set",
        }
    }
    with pytest.raises(MQTTSettingsError, match="safety-sensitive"):
        mqtt_settings.save_mqtt_settings(invalid, password="secret")


def test_home_assistant_token_is_saved_only_in_the_operating_system_vault(isolated_settings, monkeypatch):
    from core.intelligence.home_assistant import HomeAssistantClient

    path, vault = isolated_settings
    monkeypatch.delenv("JARVIS_HOME_ASSISTANT_URL", raising=False)
    monkeypatch.delenv("JARVIS_HOME_ASSISTANT_TOKEN", raising=False)

    saved = mqtt_settings.save_home_assistant_settings(
        "https://ha.example.test", "long-lived-ha-token"
    )

    raw = path.read_text(encoding="utf-8")
    assert saved == {"home_assistant_url": "https://ha.example.test", "token_saved": True}
    assert "long-lived-ha-token" not in raw
    assert "token" not in json.loads(raw)
    assert vault.get_password("JARVIS.HomeAssistant", "default") == "long-lived-ha-token"

    client = HomeAssistantClient()
    assert client.base_url == "https://ha.example.test"
    assert client.token == "long-lived-ha-token"
    assert client.configured is True


def test_home_assistant_url_must_be_secure_for_remote_hosts(isolated_settings):
    with pytest.raises(MQTTSettingsError, match="Plain HTTP"):
        mqtt_settings.save_home_assistant_settings(
            "http://ha.example.test", "long-lived-ha-token"
        )


def test_home_assistant_credentials_can_be_cleared(isolated_settings, monkeypatch):
    from core.intelligence.home_assistant import HomeAssistantClient

    path, vault = isolated_settings
    monkeypatch.delenv("JARVIS_HOME_ASSISTANT_URL", raising=False)
    monkeypatch.delenv("JARVIS_HOME_ASSISTANT_TOKEN", raising=False)
    mqtt_settings.save_home_assistant_settings("https://ha.example.test", "long-lived-ha-token")
    mqtt_settings.save_home_assistant_settings("", "")

    assert mqtt_settings.load_mqtt_settings()["home_assistant_url"] == ""
    assert vault.get_password("JARVIS.HomeAssistant", "default") is None
    assert HomeAssistantClient().configured is False



def test_home_assistant_environment_variables_override_saved_workspace_settings(isolated_settings, monkeypatch):
    from core.intelligence.home_assistant import HomeAssistantClient

    mqtt_settings.save_home_assistant_settings("https://stored.example.test", "stored-token")
    monkeypatch.setenv("JARVIS_HOME_ASSISTANT_URL", "https://env.example.test")
    monkeypatch.setenv("JARVIS_HOME_ASSISTANT_TOKEN", "env-token")

    client = HomeAssistantClient()
    assert client.base_url == "https://env.example.test"
    assert client.token == "env-token"


def test_saving_mqtt_settings_preserves_home_assistant_url_and_token(isolated_settings):
    path, vault = isolated_settings
    mqtt_settings.save_home_assistant_settings("https://ha.example.test", "ha-token")
    mqtt_settings.save_mqtt_settings(_settings(), password="mqtt-password")

    loaded = mqtt_settings.load_mqtt_settings()
    assert loaded["home_assistant_url"] == "https://ha.example.test"
    assert vault.get_password("JARVIS.HomeAssistant", "default") == "ha-token"
    assert vault.get_password("JARVIS.MQTT", "default") == "mqtt-password"

def test_local_no_auth_broker_can_be_saved_without_a_vault_backend(isolated_settings, monkeypatch):
    path, _vault = isolated_settings

    def unavailable():
        raise MQTTSettingsError("No operating-system credential vault is available.")

    monkeypatch.setattr(mqtt_settings, "_keyring", unavailable)
    settings = _settings()
    settings["username"] = ""
    saved = mqtt_settings.save_mqtt_settings(settings, password="")

    assert saved["username"] == ""
    assert json.loads(path.read_text(encoding="utf-8"))["host"] == "mqtt.example.test"
