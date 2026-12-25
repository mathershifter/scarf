"""Password storage drivers backed by Python keyring implementations."""

from __future__ import annotations

import base64
import json
import os
import tempfile
from getpass import getpass
from pathlib import Path
from typing import Any, Protocol

import keyring
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from filelock import FileLock
from keyrings.alt.file import PlaintextKeyring  # type: ignore[import-untyped]

from scarf.config import VaultProfile


class VaultError(ValueError):
    """A password vault is missing, unavailable, or could not be accessed."""


class VaultDriver(Protocol):
    """The operations Scarf needs from a password storage backend."""

    def get_password(self, key: str) -> str | None: ...

    def set_password(self, key: str, password: str) -> None: ...

    def delete_password(self, key: str) -> None: ...


class KeyringDriver:
    """Adapt a keyring backend to one named Scarf vault."""

    def __init__(self, backend: Any, service: str, *, private_file: Path | None = None):
        self._backend = backend
        self._service = service
        self._private_file = private_file

    def get_password(self, key: str) -> str | None:
        self._enforce_file_permissions()
        password = self._backend.get_password(self._service, key)
        self._enforce_file_permissions()
        return password

    def set_password(self, key: str, password: str) -> None:
        self._enforce_file_permissions()
        self._backend.set_password(self._service, key, password)
        self._enforce_file_permissions()

    def delete_password(self, key: str) -> None:
        self._enforce_file_permissions()
        self._backend.delete_password(self._service, key)
        self._enforce_file_permissions()

    def _enforce_file_permissions(self) -> None:
        if self._private_file is not None and self._private_file.exists():
            self._private_file.chmod(0o600)


class EncryptedFileDriver:
    """Store credentials in an authenticated, Scrypt-encrypted JSON file."""

    _associated_data = b"scarf-encrypted-vault-v1"

    def __init__(self, path: Path, service: str):
        self._path = path
        self._service = service
        self._salt: bytes | None = None
        self._key: bytes | None = None
        self._lock = FileLock(f"{path}.lock", mode=0o600)

    def get_password(self, key: str) -> str | None:
        with self._lock:
            entries = self._read_entries()
            return entries.get(self._entry_key(key))

    def set_password(self, key: str, password: str) -> None:
        with self._lock:
            entries = self._read_entries()
            entries[self._entry_key(key)] = password
            self._write_entries(entries)

    def delete_password(self, key: str) -> None:
        with self._lock:
            entries = self._read_entries()
            try:
                del entries[self._entry_key(key)]
            except KeyError as exc:
                raise VaultError(
                    "Credential does not exist in the encrypted vault"
                ) from exc
            self._write_entries(entries)

    def _entry_key(self, key: str) -> str:
        return f"{self._service}\0{key}"

    def _read_entries(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        try:
            contents = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(contents, dict):
                raise VaultError("Encrypted vault contents are invalid")
            if contents.get("version") != 1:
                raise VaultError("Unsupported encrypted vault format version")
            salt = base64.b64decode(contents["salt"], validate=True)
            nonce = base64.b64decode(contents["nonce"], validate=True)
            ciphertext = base64.b64decode(contents["ciphertext"], validate=True)
            self._salt = salt
            key = self._key or self._unlock(salt)
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, self._associated_data)
            entries = json.loads(plaintext)
            if not isinstance(entries, dict) or not all(
                isinstance(name, str) and isinstance(value, str)
                for name, value in entries.items()
            ):
                raise VaultError("Encrypted vault contents are invalid")
            return entries
        except InvalidTag:
            self._key = None
            raise VaultError(
                "Incorrect vault unlock password or damaged vault file"
            ) from None
        except VaultError:
            raise
        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            KeyError,
            ValueError,
        ):
            raise VaultError("Encrypted vault file is invalid or unreadable") from None

    def _unlock(self, salt: bytes) -> bytes:
        password = getpass("Vault unlock password: ")
        if not password:
            raise VaultError("Vault unlock password must not be empty")
        self._key = _derive_key(password, salt)
        return self._key

    def _write_entries(self, entries: dict[str, str]) -> None:
        if self._salt is None:
            self._salt = os.urandom(16)
        if self._key is None:
            password = getpass("New vault unlock password: ")
            confirmation = getpass("Confirm vault unlock password: ")
            if not password or password != confirmation:
                raise VaultError("Vault passwords must be non-empty and match")
            self._key = _derive_key(password, self._salt)

        nonce = os.urandom(12)
        plaintext = json.dumps(entries, separators=(",", ":")).encode("utf-8")
        ciphertext = AESGCM(self._key).encrypt(nonce, plaintext, self._associated_data)
        contents = {
            "version": 1,
            "salt": base64.b64encode(self._salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._path.parent,
                prefix=f".{self._path.name}.",
                delete=False,
            ) as temporary_file:
                temporary_path = temporary_file.name
                os.chmod(temporary_path, 0o600)
                json.dump(contents, temporary_file, separators=(",", ":"))
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, self._path)
            os.chmod(self._path, 0o600)
        except OSError:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except OSError:
                    pass
            raise VaultError("Could not write encrypted vault file") from None


def _derive_key(password: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(
        password.encode("utf-8")
    )


class PasswordVault:
    """Resolve named vault entries through explicitly configured drivers."""

    def __init__(self, vaults: dict[str, VaultProfile]):
        self._vaults = vaults
        self._drivers: dict[str, VaultDriver] = {}

    def get(self, vault_name: str, key: str) -> str:
        driver = self._driver(vault_name)
        try:
            password = driver.get_password(key)
        except VaultError:
            raise
        except Exception:  # noqa: BLE001 - backends expose different error types
            raise VaultError(
                f"Could not read credential {key!r} from vault {vault_name!r}"
            ) from None
        if not password:
            raise VaultError(
                f"Credential {key!r} is missing or empty in vault {vault_name!r}"
            )
        return password

    def set(self, vault_name: str, key: str, password: str) -> None:
        if not key:
            raise VaultError("Vault credential key must not be empty")
        if not password:
            raise VaultError("Vault password must not be empty")
        driver = self._driver(vault_name)
        try:
            driver.set_password(key, password)
        except VaultError:
            raise
        except Exception:  # noqa: BLE001 - backends expose different error types
            raise VaultError(
                f"Could not store credential {key!r} in vault {vault_name!r}"
            ) from None

    def delete(self, vault_name: str, key: str) -> None:
        driver = self._driver(vault_name)
        try:
            driver.delete_password(key)
        except VaultError:
            raise
        except Exception:  # noqa: BLE001 - backends expose different error types
            raise VaultError(
                f"Could not delete credential {key!r} from vault {vault_name!r}"
            ) from None

    def _driver(self, name: str) -> VaultDriver:
        if name in self._drivers:
            return self._drivers[name]
        try:
            profile = self._vaults[name]
        except KeyError as exc:
            raise VaultError(f"Unknown password vault {name!r}") from exc

        try:
            service = profile.service or f"scarf:{name}"
            if profile.driver == "keyring":
                backend = _system_keyring_backend()
            else:
                if profile.path is None:
                    raise VaultError(f"Vault {name!r} requires a file path")
                if profile.driver == "plaintext-file" and os.name != "posix":
                    raise VaultError(
                        "The plaintext-file vault driver requires POSIX file "
                        "permissions; use keyring or encrypted-file on this platform"
                    )
                profile.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                if profile.driver == "plaintext-file":
                    backend = PlaintextKeyring()
                    backend.filename = str(profile.path)
                    driver: VaultDriver = KeyringDriver(
                        backend, service, private_file=profile.path
                    )
                elif profile.driver == "encrypted-file":
                    driver = EncryptedFileDriver(profile.path, service)
                else:
                    raise VaultError(f"Unknown driver {profile.driver!r}")
                self._drivers[name] = driver
                return driver
        except VaultError:
            raise
        except Exception:  # noqa: BLE001 - normalize backend initialization errors
            raise VaultError(f"Could not initialize vault {name!r}") from None

        driver = KeyringDriver(backend, service)
        self._drivers[name] = driver
        return driver


def _system_keyring_backend() -> Any:
    """Choose the best secure system backend without keyring's file fallback."""
    try:
        selected = keyring.get_keyring()
    except Exception:  # noqa: BLE001 - normalize keyring discovery errors
        raise VaultError("No usable system keychain backend is available") from None

    backends = getattr(selected, "backends", None)
    if backends is not None:
        secure_backends = [
            backend
            for backend in backends
            if backend.priority > 0
            and not type(backend).__module__.startswith("keyrings.alt.")
        ]
        if not secure_backends:
            raise VaultError("No usable system keychain backend is available")
        selected = max(secure_backends, key=lambda backend: backend.priority)

    if selected.priority <= 0 or type(selected).__module__.startswith("keyrings.alt."):
        raise VaultError("No usable system keychain backend is available")
    return selected
