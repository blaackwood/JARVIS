"""Local IoT settings with credentials stored in the operating-system vault.

Broker/Home Assistant addresses and fixed device metadata live in the
per-user JARVIS config folder. Passwords and access tokens are stored through
the platform keyring backend (Windows Credential Manager, macOS Keychain or
Linux Secret Service). There is intentionally no plaintext-file fallback.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


_MQTT_SERVICE = "JARVIS.MQTT"
_HA_SERVICE = "JARVIS.HomeAssistant"
_ACCOUNT = "default"


class MQTTSettingsError(RuntimeError):
    """Safe error raised when local IoT settings cannot be validated or secured."""


def _settings_path() -> Path:
    from core.app_paths import app_data_dir
    return app_data_dir() / "config" / "iot_settings.json"


def _keyring():
    try:
        import keyring
    except ImportError:
        raise MQTTSettingsError(
            "Secure credential storage is unavailable. Reinstall JARVIS dependencies."
        ) from None
    try:
        backend = keyring.get_keyring()
        priority = getattr(backend, "priority", 0)
        if callable(priority):
            priority = priority()
        if not priority:
            raise MQTTSettingsError(
                "No operating-system credential vault is available. Configure Windows Credential Manager, "
                "macOS Keychain or a Linux Secret Service before saving an IoT credential."
            )
    except MQTTSettingsError:
        raise
    except Exception:
        raise MQTTSettingsError("Could not access the operating-system credential vault.") from None
    return keyring


def _get_secret(service: str) -> str:
    try:
        value = _keyring().get_password(service, _ACCOUNT)
    except MQTTSettingsError:
        raise
    except Exception:
        raise MQTTSettingsError("Could not read a credential from the operating-system vault.") from None
    return str(value or "")


def _set_secret(service: str, value: str) -> None:
    try:
        _keyring().set_password(service, _ACCOUNT, str(value))
    except MQTTSettingsError:
        raise
    except Exception:
        raise MQTTSettingsError("Could not save a credential in the operating-system vault.") from None


def _delete_secret(service: str) -> None:
    try:
        _keyring().delete_password(service, _ACCOUNT)
    except MQTTSettingsError:
        raise
    except Exception as exc:
        if type(exc).__name__ not in {"PasswordDeleteError", "CredentialNotFound"}:
            raise MQTTSettingsError("Could not remove a credential from the operating-system vault.") from None


def get_mqtt_password() -> str:
    return _get_secret(_MQTT_SERVICE)


def get_home_assistant_token() -> str:
    return _get_secret(_HA_SERVICE)


def load_mqtt_settings() -> dict:
    path = _settings_path()
    if not path.is_file():
        payload = {}
    else:
        try:
            raw = path.read_text(encoding="utf-8")
            if len(raw.encode("utf-8")) > 64_000:
                raise MQTTSettingsError("The local IoT settings file exceeds its size limit.")
            payload = json.loads(raw)
        except MQTTSettingsError:
            raise
        except (OSError, json.JSONDecodeError):
            raise MQTTSettingsError("The saved IoT settings file is unreadable or invalid.") from None
        if not isinstance(payload, dict):
            raise MQTTSettingsError("The saved IoT settings must be a JSON object.")
    return {
        "host": str(payload.get("host") or ""),
        "port": payload.get("port", 8883),
        "tls": bool(payload.get("tls", True)),
        "username": str(payload.get("username") or ""),
        "tls_ca": str(payload.get("tls_ca") or ""),
        "devices": payload.get("devices") if isinstance(payload.get("devices"), dict) else {},
        "home_assistant_url": str(payload.get("home_assistant_url") or ""),
    }


def _write_config(payload: dict) -> None:
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="\n", dir=str(path.parent),
            prefix="iot_settings.", suffix=".tmp", delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            try:
                temp_path.chmod(0o600)
            except OSError:
                pass
        os.replace(temp_path, path)
    except OSError:
        raise MQTTSettingsError("Could not write the local IoT settings file.") from None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


def save_mqtt_settings(settings: dict, *, password: str = "") -> dict:
    """Validate MQTT metadata and save the password only in the OS vault."""
    if not isinstance(settings, dict):
        raise MQTTSettingsError("MQTT settings must be an object.")
    previous = load_mqtt_settings()
    safe = {
        "host": str(settings.get("host") or "").strip(),
        "port": settings.get("port", 8883),
        "tls": bool(settings.get("tls", True)),
        "username": str(settings.get("username") or "").strip(),
        "tls_ca": str(settings.get("tls_ca") or "").strip(),
        "devices": settings.get("devices") if isinstance(settings.get("devices"), dict) else {},
        "home_assistant_url": str(
            settings.get("home_assistant_url", previous.get("home_assistant_url", "")) or ""
        ).strip(),
    }

    try:
        from core.intelligence.mqtt_bridge import MQTTBridge
        current_password = str(password or "")
        if safe["username"] and not current_password:
            current_password = get_mqtt_password()
        if safe["username"] and not current_password:
            raise MQTTSettingsError("Enter the broker password before saving this username.")
        env = {
            "JARVIS_MQTT_HOST": safe["host"],
            "JARVIS_MQTT_PORT": str(safe["port"]),
            "JARVIS_MQTT_TLS": "true" if safe["tls"] else "false",
            "JARVIS_MQTT_USERNAME": safe["username"],
            "JARVIS_MQTT_PASSWORD": current_password,
            "JARVIS_MQTT_TLS_CA": safe["tls_ca"],
            "JARVIS_MQTT_DEVICES_JSON": json.dumps(safe["devices"], ensure_ascii=False),
        }
        bridge = MQTTBridge(env=env)
        safe["port"] = bridge.port
    except MQTTSettingsError:
        raise
    except Exception as exc:
        raise MQTTSettingsError(str(exc)[:220]) from None

    # Store credentials before replacing metadata: a vault error leaves the
    # user's previous working configuration intact.
    if password:
        _set_secret(_MQTT_SERVICE, password)
    elif not safe["username"]:
        try:
            _delete_secret(_MQTT_SERVICE)
        except MQTTSettingsError:
            # Auth is disabled; a headless vault must not block a local no-auth broker.
            pass
    _write_config(safe)
    return safe


def save_home_assistant_settings(base_url: str, token: str = "") -> dict:
    """Validate Home Assistant URL and store its long-lived token in the OS vault."""
    url = str(base_url or "").strip()
    current_token = str(token or "")
    try:
        from core.intelligence.home_assistant import HomeAssistantClient, _normalise_url
        if url:
            url = _normalise_url(url)
        if url and not current_token:
            current_token = get_home_assistant_token()
        if url and not current_token:
            raise MQTTSettingsError("Enter the Home Assistant long-lived access token before saving.")
        if url:
            HomeAssistantClient(base_url=url, token=current_token)
    except MQTTSettingsError:
        raise
    except Exception as exc:
        raise MQTTSettingsError(str(exc)[:220]) from None

    settings = load_mqtt_settings()
    settings["home_assistant_url"] = url
    if url and current_token and token:
        _set_secret(_HA_SERVICE, current_token)
    elif not url:
        try:
            _delete_secret(_HA_SERVICE)
        except MQTTSettingsError:
            pass
    _write_config(settings)
    return {"home_assistant_url": url, "token_saved": bool(url and current_token)}


def mqtt_password_is_saved() -> bool:
    return bool(get_mqtt_password())


def home_assistant_token_is_saved() -> bool:
    return bool(get_home_assistant_token())
