import json
import stat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import ClassVar

import pytest
from click.testing import CliRunner

from scarf.cli import cli
from scarf.config import ConfigError, VaultProfile, load_config
from scarf.device import PasswordListHandler
from scarf.settings import configure_settings
from scarf.vault import (
    EncryptedFileDriver,
    PasswordVault,
    VaultError,
    _system_keyring_backend,
)


def write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def test_plaintext_file_vault_round_trips_and_limits_file_permissions(tmp_path):
    password_file = tmp_path / "vaults" / "lab.ini"
    vault = PasswordVault(
        {
            "lab": VaultProfile(driver="plaintext-file", path=password_file),
        }
    )

    vault.set("lab", "switch-a", "lab-secret")

    assert vault.get("lab", "switch-a") == "lab-secret"
    assert stat.S_IMODE(password_file.stat().st_mode) == 0o600
    password_file.chmod(0o644)
    vault.set("lab", "switch-a", "updated-secret")
    assert stat.S_IMODE(password_file.stat().st_mode) == 0o600
    password_file.chmod(0o644)
    assert vault.get("lab", "switch-a") == "updated-secret"
    assert stat.S_IMODE(password_file.stat().st_mode) == 0o600
    vault.delete("lab", "switch-a")
    with pytest.raises(VaultError, match="not found|missing"):
        vault.get("lab", "switch-a")


def test_encrypted_file_vault_round_trips_with_an_unlock_prompt(tmp_path, monkeypatch):
    password_file = tmp_path / "vaults" / "lab.enc"
    profile = VaultProfile(driver="encrypted-file", path=password_file)
    unlock_prompts = iter(("master", "master", "master"))
    monkeypatch.setattr("scarf.vault.getpass", lambda _prompt: next(unlock_prompts))

    writer = PasswordVault({"lab": profile})
    writer.set("lab", "switch-a", "lab-secret")
    reader = PasswordVault({"lab": profile})

    assert reader.get("lab", "switch-a") == "lab-secret"
    assert "lab-secret" not in password_file.read_text()
    assert stat.S_IMODE(password_file.stat().st_mode) == 0o600
    writer.delete("lab", "switch-a")
    with pytest.raises(VaultError, match="missing or empty"):
        writer.get("lab", "switch-a")


def test_encrypted_file_vault_rejects_wrong_unlock_password(tmp_path, monkeypatch):
    password_file = tmp_path / "vault.enc"
    driver = EncryptedFileDriver(password_file, "scarf:lab")
    monkeypatch.setattr(
        "scarf.vault.getpass",
        lambda _prompt: "correct" if not password_file.exists() else "wrong",
    )
    driver.set_password("switch-a", "lab-secret")

    with pytest.raises(VaultError, match="Incorrect vault unlock password"):
        EncryptedFileDriver(password_file, "scarf:lab").get_password("switch-a")


def test_encrypted_file_vault_serializes_concurrent_updates(tmp_path, monkeypatch):
    password_file = tmp_path / "vault.enc"
    monkeypatch.setattr("scarf.vault.getpass", lambda _prompt: "master")
    EncryptedFileDriver(password_file, "scarf:lab").set_password("base", "secret")

    def store(key):
        EncryptedFileDriver(password_file, "scarf:lab").set_password(key, key)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(store, "first"), executor.submit(store, "second")]
        for future in futures:
            future.result()

    reader = EncryptedFileDriver(password_file, "scarf:lab")
    assert reader.get_password("first") == "first"
    assert reader.get_password("second") == "second"


def test_plaintext_file_vault_rejects_non_posix_platforms(tmp_path, monkeypatch):
    monkeypatch.setattr("scarf.vault.os.name", "nt")
    vault = PasswordVault(
        {"lab": VaultProfile(driver="plaintext-file", path=tmp_path / "vault.ini")}
    )

    with pytest.raises(VaultError, match="requires POSIX file permissions"):
        vault.set("lab", "key", "secret")


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ("[]", "contents are invalid"),
        (json.dumps({"version": 2}), "Unsupported encrypted vault format"),
        (
            json.dumps({"version": 1, "salt": "!", "nonce": "", "ciphertext": ""}),
            "invalid or unreadable",
        ),
    ],
)
def test_encrypted_file_vault_rejects_invalid_files(tmp_path, contents, message):
    password_file = tmp_path / "vault.enc"
    password_file.write_text(contents)

    with pytest.raises(VaultError, match=message):
        EncryptedFileDriver(password_file, "scarf:lab").get_password("switch-a")


def test_encrypted_file_vault_rejects_invalid_decrypted_entries(tmp_path, monkeypatch):
    password_file = tmp_path / "vault.enc"
    password_file.write_text(
        json.dumps(
            {
                "version": 1,
                "salt": "c2FsdA==",
                "nonce": "bm9uY2U=",
                "ciphertext": "Y2lwaGVydGV4dA==",
            }
        )
    )
    monkeypatch.setattr("scarf.vault.getpass", lambda _prompt: "master")
    monkeypatch.setattr("scarf.vault.AESGCM.decrypt", lambda *_args: b"[]")

    with pytest.raises(VaultError, match="contents are invalid"):
        EncryptedFileDriver(password_file, "scarf:lab").get_password("switch-a")


def test_encrypted_file_vault_rejects_empty_unlock_password(tmp_path, monkeypatch):
    password_file = tmp_path / "vault.enc"
    responses = iter(("master", "master"))
    monkeypatch.setattr("scarf.vault.getpass", lambda _prompt: next(responses))
    EncryptedFileDriver(password_file, "scarf:lab").set_password("key", "secret")
    monkeypatch.setattr("scarf.vault.getpass", lambda _prompt: "")

    with pytest.raises(VaultError, match="unlock password must not be empty"):
        EncryptedFileDriver(password_file, "scarf:lab").get_password("key")


def test_encrypted_file_vault_rejects_mismatched_unlock_passwords(
    tmp_path, monkeypatch
):
    responses = iter(("master", "different"))
    monkeypatch.setattr("scarf.vault.getpass", lambda _prompt: next(responses))
    driver = EncryptedFileDriver(tmp_path / "vault.enc", "scarf:lab")

    with pytest.raises(VaultError, match="must be non-empty and match"):
        driver.set_password("switch-a", "lab-secret")

    assert not (tmp_path / "vault.enc").exists()


def test_encrypted_file_vault_cleans_temporary_file_after_write_failure(
    tmp_path, monkeypatch
):
    responses = iter(("master", "master"))
    monkeypatch.setattr("scarf.vault.getpass", lambda _prompt: next(responses))

    def fail_replace(_source, _destination):
        raise OSError("simulated write failure")

    monkeypatch.setattr("scarf.vault.os.replace", fail_replace)
    driver = EncryptedFileDriver(tmp_path / "vault.enc", "scarf:lab")

    with pytest.raises(VaultError, match="Could not write encrypted vault"):
        driver.set_password("switch-a", "lab-secret")

    assert not (tmp_path / "vault.enc").exists()
    assert list(tmp_path.glob(".vault.enc.*")) == []


def test_keyring_driver_chooses_secure_backend_without_alt_fallback(monkeypatch):
    class SecureBackend:
        __module__ = "keyring.backends.fake"
        priority = 5

    class PlaintextBackend:
        __module__ = "keyrings.alt.file"
        priority = 100

    class ChainedBackend:
        backends: ClassVar[list[object]] = [PlaintextBackend(), SecureBackend()]

    monkeypatch.setattr("scarf.vault.keyring.get_keyring", lambda: ChainedBackend())

    assert isinstance(_system_keyring_backend(), SecureBackend)


def test_keyring_driver_errors_if_only_alt_backend_is_available(monkeypatch):
    class PlaintextBackend:
        __module__ = "keyrings.alt.file"
        priority = 100

    class ChainedBackend:
        backends: ClassVar[list[object]] = [PlaintextBackend()]

    monkeypatch.setattr("scarf.vault.keyring.get_keyring", lambda: ChainedBackend())

    with pytest.raises(VaultError, match="No usable system keychain"):
        _system_keyring_backend()


def test_system_keyring_adapter_stores_entries_under_the_configured_service(
    monkeypatch,
):
    class MemoryBackend:
        priority = 5

        def __init__(self):
            self.entries: dict[tuple[str, str], str] = {}

        def get_password(self, service, username):
            return self.entries.get((service, username))

        def set_password(self, service, username, password):
            self.entries[(service, username)] = password

        def delete_password(self, service, username):
            del self.entries[(service, username)]

    backend = MemoryBackend()
    monkeypatch.setattr("scarf.vault.keyring.get_keyring", lambda: backend)
    vault = PasswordVault(
        {"lab": VaultProfile(driver="keyring", service="custom-service")}
    )

    vault.set("lab", "switch-a", "lab-secret")

    assert backend.entries == {("custom-service", "switch-a"): "lab-secret"}
    assert vault.get("lab", "switch-a") == "lab-secret"
    vault.delete("lab", "switch-a")
    with pytest.raises(VaultError, match="Could not delete credential"):
        vault.delete("lab", "switch-a")


def test_vault_rejects_empty_keys_passwords_and_unknown_names():
    vault = PasswordVault({})

    with pytest.raises(VaultError, match="key must not be empty"):
        vault.set("missing", "", "secret")
    with pytest.raises(VaultError, match="password must not be empty"):
        vault.set("missing", "key", "")
    with pytest.raises(VaultError, match="Unknown password vault"):
        vault.get("missing", "key")


def test_vault_normalizes_keyring_backend_errors(monkeypatch):
    class BrokenBackend:
        priority = 5

        def get_password(self, _service, _username):
            raise RuntimeError("backend failure")

        def set_password(self, _service, _username, _password):
            raise RuntimeError("backend failure")

        def delete_password(self, _service, _username):
            raise RuntimeError("backend failure")

    monkeypatch.setattr("scarf.vault.keyring.get_keyring", BrokenBackend)
    vault = PasswordVault({"lab": VaultProfile(driver="keyring")})

    with pytest.raises(VaultError, match="Could not read credential"):
        vault.get("lab", "key")
    with pytest.raises(VaultError, match="Could not store credential"):
        vault.set("lab", "key", "secret")
    with pytest.raises(VaultError, match="Could not delete credential"):
        vault.delete("lab", "key")


def test_connection_password_is_resolved_from_vault_reference(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "project"
    write(
        home / ".scarf" / "config.toml",
        "[vaults.lab]\n"
        'driver = "plaintext-file"\n'
        'path = "vaults/lab.ini"\n'
        '[hosts."switch-a.lab"]\n'
        'username = "lab-admin"\n'
        'password = { vault = "lab", key = "switch-a" }\n',
    )
    for name in (
        "SCARF_SSH_USERNAME",
        "SCARF_SSH_PASSWORD",
        "SCARF_VERIFY_HOST_KEY",
        "SCARF_ALLOW_IP_REUSE",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = configure_settings(targets=["switch-a.lab"], cwd=project, home=home)
    settings.set_vault_password("lab", "switch-a", "lab-secret")

    assert settings.connection_options("switch-a.lab").auth == (
        "lab-admin",
        "lab-secret",
    )


def test_password_list_resolves_vault_references(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "project"
    write(
        home / ".scarf" / "config.toml",
        "[vaults.lab]\n"
        'driver = "plaintext-file"\n'
        'path = "vaults/lab.ini"\n'
        '[hosts."switch-a.lab"]\n'
        'username = "lab-admin"\n'
        'password = [{ vault = "lab", key = "switch-a" }, "fallback"]\n',
    )
    for name in (
        "SCARF_SSH_USERNAME",
        "SCARF_SSH_PASSWORD",
        "SCARF_VERIFY_HOST_KEY",
        "SCARF_ALLOW_IP_REUSE",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = configure_settings(targets=["switch-a.lab"], cwd=project, home=home)
    settings.set_vault_password("lab", "switch-a", "vault-secret")
    auth = settings.connection_options("switch-a.lab").auth

    assert isinstance(auth, PasswordListHandler)
    assert auth.passwords == ("vault-secret", "fallback")


def test_unknown_vault_reference_fails_config_loading(tmp_path):
    project = tmp_path / "project"
    write(
        project / ".scarf",
        '[hosts."switch-a.lab"]\npassword = { vault = "missing", key = "switch-a" }\n',
    )

    with pytest.raises(ConfigError, match="unknown password vault 'missing'"):
        load_config(cwd=project, home=tmp_path / "home")


def test_unknown_vault_reference_in_password_list_fails_config_loading(tmp_path):
    project = tmp_path / "project"
    write(
        project / ".scarf",
        '[hosts."switch-a.lab"]\n'
        'password = ["first", { vault = "missing", key = "switch-a" }]\n',
    )

    with pytest.raises(ConfigError, match="unknown password vault 'missing'"):
        load_config(cwd=project, home=tmp_path / "home")


def test_vault_set_command_prompts_without_echoing_password(tmp_path, monkeypatch):
    home = tmp_path / "home"
    write(
        home / ".scarf" / "config.toml",
        '[vaults.lab]\ndriver = "plaintext-file"\npath = "vault.ini"\n',
    )
    monkeypatch.setenv("HOME", str(home))
    runner = CliRunner()

    result = runner.invoke(
        cli, ["vault", "set", "lab", "switch-a"], input="secret\nsecret\n"
    )

    assert result.exit_code == 0, result.output
    assert "secret" not in result.output
    assert (home / ".scarf" / "vault.ini").is_file()


def test_vault_delete_command_confirms_before_removing_password(tmp_path, monkeypatch):
    home = tmp_path / "home"
    write(
        home / ".scarf" / "config.toml",
        '[vaults.lab]\ndriver = "plaintext-file"\npath = "vault.ini"\n',
    )
    monkeypatch.setenv("HOME", str(home))
    runner = CliRunner()
    stored = runner.invoke(
        cli, ["vault", "set", "lab", "switch-a"], input="secret\nsecret\n"
    )
    assert stored.exit_code == 0, stored.output

    cancelled = runner.invoke(cli, ["vault", "delete", "lab", "switch-a"], input="n\n")
    assert cancelled.exit_code == 1

    deleted = runner.invoke(cli, ["vault", "delete", "lab", "switch-a"], input="y\n")
    assert deleted.exit_code == 0, deleted.output
    assert "Deleted credential 'switch-a'" in deleted.output
