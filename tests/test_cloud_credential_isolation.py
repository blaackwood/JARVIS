from core import cloud


def test_remote_settings_sync_never_accepts_desktop_api_credentials():
    secret = "AIza" + "s" * 40

    patch = cloud._safe_remote_settings_patch({
        "assistant_name": "JARVIS",
        "user_name": "Alex",
        "gemini_api_key": secret,
        "os_system": "Windows",
        "provider_token": "do-not-copy",
    })

    assert patch == {"assistant_name": "JARVIS", "user_name": "Alex"}
    assert secret not in repr(patch)


def test_remote_settings_sync_rejects_non_mapping_payloads():
    assert cloud._safe_remote_settings_patch(None) == {}
    assert cloud._safe_remote_settings_patch("gemini_api_key=secret") == {}


def test_headless_cloud_bundle_contains_credential_store_dependencies():
    assert "core/credential_store.py" in cloud.MANIFEST
    assert any(item.startswith("keyring>=") for item in cloud.REQUIREMENTS)
    assert "core.credential_store" in cloud.IMPORT_CHECK
