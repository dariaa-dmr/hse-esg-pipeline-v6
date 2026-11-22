from __future__ import annotations

import base64
import getpass
import json
import os
import tempfile
from pathlib import Path
from typing import Mapping

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .errors import SecretVaultError

VERSION = 1
ENV_MASTER = "HSE_ESG_SECRETS_MASTER_KEY"


def _derive_key(master: str, salt: bytes) -> bytes:
    if not master:
        raise SecretVaultError("SECRET_MASTER_KEY_MISSING", "Vault master key is not supplied.")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=600_000,
    )
    return base64.urlsafe_b64encode(kdf.derive(master.encode("utf-8")))


def _master_from_runtime() -> str:
    value = os.getenv(ENV_MASTER, "")
    if value:
        return value
    if os.isatty(0):
        return getpass.getpass("Vault master key: ")
    raise SecretVaultError(
        "SECRET_MASTER_KEY_MISSING",
        f"{ENV_MASTER} is not set and interactive input is unavailable.",
    )


class SecretVault:
    """Small encrypted-at-rest vault for provider credentials.

    The encrypted file contains only ciphertext plus a random salt.
    The master key is deliberately external to the vault.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _read_envelope(self) -> dict:
        if not self.path.exists():
            raise SecretVaultError(
                "SECRET_VAULT_NOT_FOUND",
                f"Encrypted secrets vault not found: {self.path}",
            )
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise SecretVaultError(
                "SECRET_VAULT_CORRUPT",
                "Encrypted secrets vault is not valid JSON.",
            ) from exc

    def _decrypt(self) -> dict:
        env = self._read_envelope()
        if env.get("version") != VERSION:
            raise SecretVaultError(
                "SECRET_VAULT_VERSION_UNSUPPORTED",
                f"Unsupported vault version: {env.get('version')!r}",
            )
        try:
            salt = base64.b64decode(env["salt"])
            token = env["ciphertext"].encode("ascii")
            key = _derive_key(_master_from_runtime(), salt)
            plaintext = Fernet(key).decrypt(token)
            data = json.loads(plaintext.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("payload is not an object")
            return data
        except InvalidToken as exc:
            raise SecretVaultError(
                "SECRET_VAULT_DECRYPT_FAILED",
                "Vault decryption failed. The master key is wrong or the vault is damaged.",
            ) from exc
        except SecretVaultError:
            raise
        except Exception as exc:
            raise SecretVaultError(
                "SECRET_VAULT_DECRYPT_FAILED",
                "Vault decryption failed.",
            ) from exc

    def _encrypt(self, data: Mapping[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        salt = os.urandom(16)
        key = _derive_key(_master_from_runtime(), salt)
        plaintext = json.dumps(dict(data), ensure_ascii=False, sort_keys=True).encode("utf-8")
        token = Fernet(key).encrypt(plaintext)
        envelope = {
            "version": VERSION,
            "kdf": "PBKDF2-HMAC-SHA256",
            "iterations": 600_000,
            "salt": base64.b64encode(salt).decode("ascii"),
            "ciphertext": token.decode("ascii"),
        }
        fd, tmp = tempfile.mkstemp(prefix=self.path.name + ".", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(envelope, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    @classmethod
    def init(cls, path: str | Path) -> "SecretVault":
        vault = cls(path)
        if vault.path.exists():
            raise SecretVaultError("SECRET_VAULT_EXISTS", f"Vault already exists: {vault.path}")
        _ = _master_from_runtime()
        vault._encrypt({})
        return vault

    def get(self, name: str) -> str:
        data = self._decrypt()
        value = data.get(name)
        if value is None:
            raise SecretVaultError("SECRET_NOT_FOUND", f"Secret {name!r} is not present in the vault.")
        if not isinstance(value, str) or not value.strip():
            raise SecretVaultError("SECRET_EMPTY", f"Secret {name!r} is empty.")
        return value.strip()

    def set(self, name: str, value: str) -> None:
        if not name or not name.strip():
            raise SecretVaultError("SECRET_NAME_INVALID", "Secret name must not be empty.")
        if not value or not value.strip():
            raise SecretVaultError("SECRET_EMPTY", f"Secret {name!r} is empty.")
        data = self._decrypt()
        data[name] = value.strip()
        self._encrypt(data)

    def names(self) -> list[str]:
        return sorted(self._decrypt().keys())
