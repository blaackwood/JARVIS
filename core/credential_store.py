"""Fail-closed access to native operating-system credential vaults.

Only the native Windows Credential Locker, macOS Keychain and Linux Secret
Service/KWallet backends are accepted. A file, environment, null or unknown
third-party backend is never used as a plaintext fallback.
"""
from __future__ import annotations

import sys


class CredentialStoreError(RuntimeError):
    """Raised when a secret cannot be safely read or written."""


def _native_backend_module(module: str) -> bool:
    module = str(module or "")
    if sys.platform == "win32":
        return module == "keyring.backends.Windows"
    if sys.platform == "darwin":
        return module == "keyring.backends.macOS"
    if sys.platform.startswith("linux"):
        return module in {
            "keyring.backends.SecretService",
            "keyring.backends.kwallet",
        }
    return False


def _keyring():
    try:
        import keyring
        backend = keyring.get_keyring()
        priority = getattr(backend, "priority", 0)
        if callable(priority):
            priority = priority()
        if not priority or not _native_backend_module(type(backend).__module__):
            raise CredentialStoreError(
                "Nenhum cofre nativo compatível está disponível. "
                "Configure Windows Credential Locker, macOS Keychain ou "
                "Linux Secret Service/KWallet antes de salvar credenciais."
            )
        return keyring
    except CredentialStoreError:
        raise
    except ImportError:
        raise CredentialStoreError(
            "O armazenamento seguro não está instalado. Reinstale as dependências do JARVIS."
        ) from None
    except Exception:
        raise CredentialStoreError(
            "Não foi possível acessar o cofre de credenciais do sistema operacional."
        ) from None


def get_secret(service: str, account: str = "default") -> str:
    try:
        return str(_keyring().get_password(service, account) or "")
    except CredentialStoreError:
        raise
    except Exception:
        raise CredentialStoreError(
            "Não foi possível ler uma credencial do cofre do sistema operacional."
        ) from None


def set_secret(service: str, value: str, account: str = "default") -> None:
    value = str(value or "")
    try:
        keyring = _keyring()
        keyring.set_password(service, account, value)
        if keyring.get_password(service, account) != value:
            raise CredentialStoreError(
                "O cofre do sistema não confirmou a gravação da credencial."
            )
    except CredentialStoreError:
        raise
    except Exception:
        raise CredentialStoreError(
            "Não foi possível salvar a credencial no cofre do sistema operacional."
        ) from None


def delete_secret(service: str, account: str = "default") -> None:
    try:
        keyring = _keyring()
        if not keyring.get_password(service, account):
            return
        try:
            keyring.delete_password(service, account)
        except Exception:
            # Some native backends report a race as "not found". Verify the
            # resulting state rather than trusting the exception's class name.
            if keyring.get_password(service, account):
                raise CredentialStoreError(
                    "Não foi possível remover a credencial do cofre do sistema operacional."
                ) from None
        if keyring.get_password(service, account):
            raise CredentialStoreError(
                "O cofre do sistema não confirmou a remoção da credencial."
            )
    except CredentialStoreError:
        raise
    except Exception:
        raise CredentialStoreError(
            "Não foi possível remover a credencial do cofre do sistema operacional."
        ) from None
