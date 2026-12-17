from __future__ import annotations

import os
import secrets
import sys
import uuid

import pytest

from core import credential_store


def test_native_os_credential_vault_round_trip():
    if os.environ.get("JARVIS_NATIVE_VAULT_SMOKE") != "1":
        pytest.skip("Native credential-vault smoke test is CI-only.")
    if sys.platform not in {"win32", "darwin"}:
        pytest.skip("This smoke test targets Windows Credential Locker and macOS Keychain.")

    backend = credential_store._keyring().get_keyring()
    assert credential_store._native_backend_module(type(backend).__module__)

    service = "JARVIS.CI.CredentialVaultSmoke." + uuid.uuid4().hex
    account = "smoke-test"
    secret = secrets.token_urlsafe(32)

    try:
        credential_store.set_secret(service, secret, account)
        assert credential_store.get_secret(service, account) == secret
    finally:
        # Use a unique service per run and never leave test credentials behind.
        credential_store.delete_secret(service, account)

    assert credential_store.get_secret(service, account) == ""
