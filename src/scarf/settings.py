import os
from collections.abc import Iterable
from pathlib import Path
from tempfile import gettempdir
from typing import Any, Literal

from pydantic import Field, PrivateAttr, model_validator
from pydantic_settings import BaseSettings

from scarf.config import (
    ConfigError,
    ConnectionProfile,
    DeviceConnectionOptions,
    JumpConfigurationNotSupported,
    PasswordConfig,
    PasswordSource,
    ProbeConnectionOptions,
    ScarfConfig,
    VaultPasswordRef,
    load_config,
)
from scarf.device import (
    AuthHandler,
    PasswordAttemptCache,
    PasswordListHandler,
    PublicKeyHandler,
)
from scarf.vault import PasswordVault

_base_dir = Path(__file__).parent.parent.resolve()


class TargetConfigurationError(ValueError):
    """The configured direct targets and scan ranges don't fit the operation."""


class Settings(BaseSettings):
    targets: list[str] = Field(validation_alias="SCARF_TARGETS", default=[])
    scan_targets: list[str] = Field(validation_alias="SCARF_SCAN", default=[])
    base_dir: Path = Field(validation_alias="SCARF_BASE_DIR", default=_base_dir)
    username: str = Field(validation_alias="SCARF_SSH_USERNAME", default="admin")
    password: str = Field(
        validation_alias="SCARF_SSH_PASSWORD", default="password", repr=False
    )
    max_hosts: int = Field(validation_alias="SCARF_MAX_HOSTS", default=65_536)
    verify_host_key: bool = Field(
        validation_alias="SCARF_VERIFY_HOST_KEY", default=True
    )
    allow_ip_reuse: bool = Field(validation_alias="SCARF_ALLOW_IP_REUSE", default=False)
    log_dir: Path = Field(validation_alias="SCARF_LOG_DIR", default=Path.cwd())
    lock_dir: Path = Field(
        validation_alias="SCARF_LOCK_DIR", default=Path(gettempdir()) / "scarf_locks"
    )
    _connection_config: ScarfConfig = PrivateAttr(default_factory=ScarfConfig.empty)
    _password_vault: PasswordVault = PrivateAttr(
        default_factory=lambda: PasswordVault({})
    )
    _password_attempt_cache: PasswordAttemptCache = PrivateAttr(
        default_factory=PasswordAttemptCache
    )
    _cli_overrides: set[str] = PrivateAttr(default_factory=set)
    _environment_overrides: set[str] = PrivateAttr(default_factory=set)

    @model_validator(mode="after")
    def validate_target_selection(self) -> "Settings":
        if self.targets and self.scan_targets:
            raise TargetConfigurationError("Use either --target or --scan, not both")
        return self

    def validate_target_mode(
        self,
        *,
        scan_only: bool = False,
        watch: bool = False,
    ) -> Literal["target", "scan"]:
        """Validate target selection and return the selected execution mode."""
        if scan_only:
            if self.targets:
                raise TargetConfigurationError(
                    "Use --scan for discovery commands, not --target"
                )
            if not self.scan_targets:
                raise TargetConfigurationError("Provide at least one --scan range")
            return "scan"

        if not self.targets and not self.scan_targets:
            raise TargetConfigurationError("Provide a --target host or a --scan range")

        if watch and self.targets:
            raise TargetConfigurationError("--watch requires --scan, not --target")

        return "target" if self.targets else "scan"

    @property
    def auth(self) -> tuple[str, str] | None:
        if self.username and self.password:
            return (self.username, self.password)
        return None

    def probe_options(self, target: str) -> ProbeConnectionOptions:
        """Resolve discovery settings without looking up target credentials."""
        profile = self._connection_profile(target)
        return ProbeConnectionOptions(
            port=profile.port or 22,
            timeout=profile.timeout or 10.0,
        )

    def connection_options(self, target: str) -> DeviceConnectionOptions:
        """Resolve a target's connection options from config and CLI settings."""
        profile = self._connection_profile(target)

        username = self.username
        if (
            profile.username is not None
            and "username" not in self._cli_overrides
            and "username" not in self._environment_overrides
        ):
            username = profile.username

        password_is_explicit = (
            "password" in self._cli_overrides
            or "password" in self._environment_overrides
        )
        auth: AuthHandler | tuple[str, str] | None
        if password_is_explicit:
            auth = (username, self.password) if username and self.password else None
        elif profile.password is not None:
            if isinstance(profile.password, list):
                passwords = tuple(
                    self._resolve_password_source(source, target)
                    for source in profile.password
                )
                auth = (
                    PasswordListHandler(
                        username,
                        passwords,
                        target,
                        self._password_attempt_cache,
                    )
                    if username
                    else None
                )
            else:
                password = self._resolve_password_source(profile.password, target)
                auth = (username, password) if username else None
        elif profile.identity_file is not None:
            auth = PublicKeyHandler(
                username=username,
                client_keys=[str(profile.identity_file)],
            )
        else:
            auth = (username, self.password) if username and self.password else None

        if "verify_host_key" in self._cli_overrides or (
            "verify_host_key" in self._environment_overrides
        ):
            verify_host_key = self.verify_host_key
        elif profile.verify_host_key is not None:
            verify_host_key = profile.verify_host_key
        elif profile.known_hosts is not None:
            verify_host_key = True
        else:
            verify_host_key = self.verify_host_key

        known_hosts = (
            profile.known_hosts
            if profile.known_hosts is not None
            else (() if verify_host_key else None)
        )
        if not verify_host_key:
            known_hosts = None

        if "allow_ip_reuse" in self._cli_overrides or (
            "allow_ip_reuse" in self._environment_overrides
        ):
            allow_ip_reuse = self.allow_ip_reuse
        elif profile.allow_ip_reuse is not None:
            allow_ip_reuse = profile.allow_ip_reuse
        else:
            allow_ip_reuse = self.allow_ip_reuse

        return DeviceConnectionOptions(
            auth=auth,
            port=profile.port or 22,
            timeout=profile.timeout or 10.0,
            known_hosts=known_hosts,
            allow_ip_reuse=allow_ip_reuse,
        )

    def _connection_profile(self, target: str) -> ConnectionProfile:
        profile = self._connection_config.connection_for(target)
        if profile.jump is not None:
            self._connection_config.jump_for(profile.jump)
            raise JumpConfigurationNotSupported(
                f"Target {target!r} selects jump profile {profile.jump!r}, but "
                "jump-box tunneling is not implemented yet"
            )
        return profile

    def _resolve_password_source(self, source: PasswordSource, target: str) -> str:
        if isinstance(source, VaultPasswordRef):
            return self._password_vault.get(source.vault, source.key)
        if isinstance(source, PasswordConfig):
            password = source.value
            environment_password = (
                os.environ.get(source.env) if source.env is not None else None
            )
            if environment_password:
                password = environment_password
            elif password is None and source.env is not None:
                raise ConfigError(
                    f"Environment variable {source.env} is required by "
                    f"the connection profile for {target!r}"
                )
            if password is None:
                raise ConfigError(
                    f"Password value is required by the connection profile for "
                    f"{target!r}"
                )
            return password
        if isinstance(source, str):
            return source
        raise TypeError(f"Unsupported password source: {type(source).__name__}")

    def set_vault_password(self, vault: str, key: str, password: str) -> None:
        """Store a password in the configured vault."""
        self._password_vault.set(vault, key, password)

    def delete_vault_password(self, vault: str, key: str) -> None:
        """Delete a password from the configured vault."""
        self._password_vault.delete(vault, key)


def configure_settings(
    *,
    targets: Iterable[str],
    scan_targets: Iterable[str] = (),
    username: str | None = None,
    password: str | None = None,
    max_hosts: int | None = None,
    log_dir: Path | None = None,
    lock_dir: Path | None = None,
    verify_host_key: bool | None = None,
    allow_ip_reuse: bool | None = None,
    cwd: Path | None = None,
    home: Path | None = None,
) -> Settings:
    selected_targets = list(targets)
    selected_scan_targets = list(scan_targets)
    settings_values: dict[str, Any] = {}
    if username is not None:
        settings_values["SCARF_SSH_USERNAME"] = username
    if password is not None:
        settings_values["SCARF_SSH_PASSWORD"] = password
    if max_hosts is not None:
        settings_values["SCARF_MAX_HOSTS"] = max_hosts
    if log_dir is not None:
        settings_values["SCARF_LOG_DIR"] = log_dir
    if lock_dir is not None:
        settings_values["SCARF_LOCK_DIR"] = lock_dir
    if selected_targets or selected_scan_targets:
        settings_values["SCARF_TARGETS"] = selected_targets
        settings_values["SCARF_SCAN"] = selected_scan_targets
    if verify_host_key is not None:
        settings_values["SCARF_VERIFY_HOST_KEY"] = verify_host_key
    if allow_ip_reuse is not None:
        settings_values["SCARF_ALLOW_IP_REUSE"] = allow_ip_reuse

    settings = Settings(**settings_values)
    settings._connection_config = load_config(cwd=cwd, home=home)
    settings._password_vault = PasswordVault(settings._connection_config.vaults)
    settings._cli_overrides = {
        name
        for name, value in {
            "username": username,
            "password": password,
            "verify_host_key": verify_host_key,
            "allow_ip_reuse": allow_ip_reuse,
        }.items()
        if value is not None
    }
    settings._environment_overrides = {
        name
        for name, variable in {
            "username": "SCARF_SSH_USERNAME",
            "password": "SCARF_SSH_PASSWORD",
            "verify_host_key": "SCARF_VERIFY_HOST_KEY",
            "allow_ip_reuse": "SCARF_ALLOW_IP_REUSE",
        }.items()
        if variable in os.environ
    }
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    return settings
