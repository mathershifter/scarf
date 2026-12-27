"""TOML configuration loading and per-target connection matching."""

from __future__ import annotations

import fnmatch
import ipaddress
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from scarf.device import AuthHandler, KnownHosts


class ConfigError(ValueError):
    """A Scarf configuration file is invalid or cannot be applied."""


class JumpConfigurationNotSupported(ConfigError):
    """A target selects a jump profile before tunneling is implemented."""


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PasswordConfig(_ConfigModel):
    """A password value with an optional environment-variable override."""

    value: StrictStr | None = Field(default=None, min_length=1, repr=False)
    env: StrictStr | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_source(self) -> PasswordConfig:
        if self.value is None and self.env is None:
            raise ValueError("set at least one of value or env")
        return self


class VaultPasswordRef(_ConfigModel):
    """Reference a password stored in a named vault."""

    vault: StrictStr = Field(min_length=1)
    key: StrictStr = Field(min_length=1)


class VaultProfile(_ConfigModel):
    """Select a secret-storage driver and its settings."""

    driver: Literal["keyring", "plaintext-file", "encrypted-file"]
    path: Path | None = None
    service: StrictStr | None = Field(default=None, min_length=1)

    @field_validator("path", mode="before")
    @classmethod
    def validate_path(cls, value: Any) -> Any:
        if value is not None and not isinstance(value, (str, Path)):
            raise ValueError("must be a path string")
        return value

    @model_validator(mode="after")
    def validate_driver_options(self) -> VaultProfile:
        if self.driver == "keyring" and self.path is not None:
            raise ValueError("path is only valid for file-based vault drivers")
        if self.driver != "keyring" and self.path is None:
            raise ValueError("file-based vault drivers require path")
        return self


type PasswordSource = StrictStr | PasswordConfig | VaultPasswordRef
type PasswordSetting = PasswordSource | list[PasswordSource] | None


class ConnectionProfile(_ConfigModel):
    username: StrictStr | None = Field(default=None, min_length=1)
    password: PasswordSetting = Field(default=None, repr=False)
    identity_file: Path | None = None
    port: StrictInt | None = Field(default=None, ge=1, le=65_535)
    timeout: float | None = Field(default=None, gt=0)
    known_hosts: Path | None = None
    verify_host_key: StrictBool | None = None
    allow_ip_reuse: StrictBool | None = None
    jump: StrictStr | None = Field(default=None, min_length=1)

    @field_validator("identity_file", "known_hosts", mode="before")
    @classmethod
    def validate_path(cls, value: Any) -> Any:
        if value is not None and not isinstance(value, (str, Path)):
            raise ValueError("must be a path string")
        return value

    @field_validator("timeout", mode="before")
    @classmethod
    def validate_timeout_number(cls, value: Any) -> Any:
        if value is not None and (
            not isinstance(value, (int, float)) or isinstance(value, bool)
        ):
            raise ValueError("must be a positive number")
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: Any) -> Any:
        return _validate_password_setting(value)

    @model_validator(mode="after")
    def validate_auth_choice(self) -> ConnectionProfile:
        if self.identity_file is not None and self.password is not None:
            raise ValueError("identity_file cannot be combined with password")
        return self


class JumpProfileFragment(_ConfigModel):
    """Partially specified jump profile, for config file overlays."""

    host: StrictStr | None = Field(default=None, min_length=1)
    username: StrictStr | None = Field(default=None, min_length=1)
    password: PasswordSetting = Field(default=None, repr=False)
    identity_file: Path | None = None
    port: StrictInt | None = Field(default=None, ge=1, le=65_535)
    known_hosts: Path | None = None

    @field_validator("identity_file", "known_hosts", mode="before")
    @classmethod
    def validate_path(cls, value: Any) -> Any:
        if value is not None and not isinstance(value, (str, Path)):
            raise ValueError("must be a path string")
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: Any) -> Any:
        return _validate_password_setting(value)


class JumpProfile(_ConfigModel):
    host: StrictStr = Field(min_length=1)
    username: StrictStr | None = Field(default=None, min_length=1)
    password: PasswordSetting = Field(default=None, repr=False)
    identity_file: Path | None = None
    port: StrictInt = Field(default=22, ge=1, le=65_535)
    known_hosts: Path | None = None

    @field_validator("identity_file", "known_hosts", mode="before")
    @classmethod
    def validate_path(cls, value: Any) -> Any:
        if value is not None and not isinstance(value, (str, Path)):
            raise ValueError("must be a path string")
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: Any) -> Any:
        return _validate_password_setting(value)

    @model_validator(mode="after")
    def validate_auth_choice(self) -> JumpProfile:
        if self.identity_file is not None and self.password is not None:
            raise ValueError("identity_file cannot be combined with password")
        return self


class ScarfConfigFile(_ConfigModel):
    """Validated shape of one user or project TOML file."""

    version: StrictInt = 1
    defaults: ConnectionProfile = Field(default_factory=ConnectionProfile)
    hosts: dict[StrictStr, ConnectionProfile] = Field(default_factory=dict)
    networks: dict[StrictStr, ConnectionProfile] = Field(default_factory=dict)
    jumps: dict[StrictStr, JumpProfileFragment] = Field(default_factory=dict)
    vaults: dict[StrictStr, VaultProfile] = Field(default_factory=dict)

    @field_validator("version")
    @classmethod
    def validate_version(cls, value: int) -> int:
        if value != 1:
            raise ValueError(f"unsupported Scarf config version: {value}")
        return value


@dataclass(frozen=True)
class DeviceConnectionOptions:
    auth: AuthHandler | tuple[str, str] | None = dataclass_field(repr=False)
    port: int
    timeout: float
    known_hosts: KnownHosts
    allow_ip_reuse: bool


@dataclass(frozen=True)
class ProbeConnectionOptions:
    port: int
    timeout: float


class ScarfConfig(_ConfigModel):
    """Merged user and project configuration."""

    defaults: ConnectionProfile = Field(default_factory=ConnectionProfile)
    hosts: dict[str, ConnectionProfile] = Field(default_factory=dict)
    networks: tuple[
        tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ConnectionProfile], ...
    ] = ()
    jumps: dict[str, JumpProfile] = Field(default_factory=dict)
    vaults: dict[str, VaultProfile] = Field(default_factory=dict)

    @classmethod
    def empty(cls) -> ScarfConfig:
        return cls()

    def connection_for(self, target: str) -> ConnectionProfile:
        """Resolve defaults, matching networks, then matching host patterns."""
        selected = self.defaults
        try:
            address = ipaddress.ip_address(target)
        except ValueError:
            address = None

        if address is not None:
            matching_networks = [
                (network, profile)
                for network, profile in self.networks
                if address in network
            ]
            matching_networks.sort(key=lambda item: item[0].prefixlen)
            for _, profile in matching_networks:
                selected = _overlay_profile(selected, profile)

        target_lower = target.lower()
        matching_hosts = [
            (pattern, profile)
            for pattern, profile in self.hosts.items()
            if fnmatch.fnmatchcase(target_lower, pattern.lower())
        ]
        matching_hosts.sort(
            key=lambda item: (
                sum(char not in "*?[]" for char in item[0]),
                item[0].lower(),
            )
        )
        for _, profile in matching_hosts:
            selected = _overlay_profile(selected, profile)
        return selected

    def jump_for(self, name: str) -> JumpProfile:
        try:
            return self.jumps[name]
        except KeyError as exc:
            raise ConfigError(f"Unknown jump profile {name!r}") from exc


def load_config(*, cwd: Path | None = None, home: Path | None = None) -> ScarfConfig:
    """Load ~/.scarf/config.toml and the nearest project .scarf file.

    The project file is found by walking from ``cwd`` toward ``home``. It is
    merged over the user configuration, with the project values taking
    precedence for duplicate settings and profile fields.
    """
    current_dir = (cwd or Path.cwd()).expanduser().resolve()
    home_dir = (home or Path.home()).expanduser().resolve()
    merged: dict[str, Any] = {
        "version": 1,
        "defaults": {},
        "hosts": {},
        "networks": {},
        "jumps": {},
        "vaults": {},
    }

    user_file = home_dir / ".scarf" / "config.toml"
    if user_file.is_file():
        _merge_config(merged, _read_file(user_file))

    project_file = _find_project_config(current_dir, home_dir)
    if project_file is not None:
        _merge_config(merged, _read_file(project_file))

    return _validate_config(merged)


def _find_project_config(cwd: Path, home: Path) -> Path | None:
    try:
        cwd.relative_to(home)
        inside_home = True
    except ValueError:
        inside_home = False

    current = cwd
    while True:
        if inside_home and current == home:
            break
        candidate = current / ".scarf"
        if candidate.exists():
            if not candidate.is_file():
                raise ConfigError(f"Project config {candidate} must be a file")
            return candidate
        if current.parent == current:
            break
        if inside_home and not current.parent.is_relative_to(home):
            break
        current = current.parent
    return None


def _read_file(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as config_file:
            contents = tomllib.load(config_file)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Could not read Scarf config {path}: {exc}") from exc

    try:
        contents = _normalize_legacy_password_env(contents)
        parsed = ScarfConfigFile.model_validate(_normalize_paths(contents, path.parent))
    except ValidationError as exc:
        raise ConfigError(
            f"Invalid Scarf config {path}: {_validation_summary(exc)}"
        ) from None
    return parsed.model_dump(exclude_unset=True)


def _normalize_legacy_password_env(contents: dict[str, Any]) -> dict[str, Any]:
    """Convert the former sibling password_env option into password.env."""
    normalized = dict(contents)
    profiles: list[Any] = []
    defaults = normalized.get("defaults")
    if isinstance(defaults, dict):
        profiles.append(defaults)
    for section in ("hosts", "networks", "jumps"):
        entries = normalized.get(section)
        if isinstance(entries, dict):
            profiles.extend(
                profile for profile in entries.values() if isinstance(profile, dict)
            )

    for profile in profiles:
        if "password_env" not in profile:
            continue
        env = profile.pop("password_env")
        password = profile.get("password")
        if isinstance(password, dict):
            if "env" in password:
                raise ConfigError("Use password.env or legacy password_env, not both")
            password = dict(password)
            password["env"] = env
        elif isinstance(password, list):
            raise ConfigError(
                "Legacy password_env cannot be combined with a password list; "
                "set env on each password entry instead"
            )
        elif isinstance(password, str):
            password = {"value": password, "env": env}
        elif password is None:
            password = {"env": env}
        else:
            password = {"value": password, "env": env}
        profile["password"] = password
    return normalized


def _normalize_paths(value: Any, base: Path) -> Any:
    if isinstance(value, dict):
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if key in {"identity_file", "known_hosts", "path"} and isinstance(
                item, str
            ):
                try:
                    candidate = Path(item).expanduser()
                except RuntimeError as exc:
                    raise ConfigError(f"Invalid path {item!r}: {exc}") from exc
                normalized[key] = (
                    candidate
                    if candidate.is_absolute()
                    else (base / candidate).resolve()
                )
            else:
                normalized[key] = _normalize_paths(item, base)
        return normalized
    if isinstance(value, list):
        return [_normalize_paths(item, base) for item in value]
    return value


def _merge_config(destination: dict[str, Any], incoming: dict[str, Any]) -> None:
    version = incoming.get("version", 1)
    if version != 1:
        raise ConfigError(f"Unsupported Scarf config version: {version!r}")
    _merge_profile(destination["defaults"], incoming.get("defaults", {}))
    for section in ("hosts", "networks", "jumps"):
        for name, profile in incoming.get(section, {}).items():
            _merge_profile(destination[section].setdefault(name, {}), profile)
    destination["vaults"].update(incoming.get("vaults", {}))


def _merge_profile(destination: dict[str, Any], incoming: dict[str, Any]) -> None:
    """Overlay one profile, replacing inherited authentication choices."""
    if "identity_file" in incoming:
        destination.pop("password", None)
    elif "password" in incoming:
        destination.pop("identity_file", None)
    destination.update(incoming)


def _validate_config(raw: dict[str, Any]) -> ScarfConfig:
    try:
        defaults = ConnectionProfile.model_validate(raw["defaults"])
        hosts = {
            pattern: ConnectionProfile.model_validate(profile)
            for pattern, profile in raw["hosts"].items()
        }
        parsed_networks = []
        for network_name, profile in raw["networks"].items():
            if "/" not in network_name:
                raise ConfigError(
                    f"Network profile {network_name!r} must use CIDR notation"
                )
            try:
                network = ipaddress.ip_network(network_name, strict=False)
            except ValueError as exc:
                raise ConfigError(
                    f"Invalid network profile {network_name!r}: {exc}"
                ) from exc
            parsed_networks.append((network, ConnectionProfile.model_validate(profile)))
        networks = tuple(parsed_networks)
        jumps = {
            name: JumpProfile.model_validate(profile)
            for name, profile in raw["jumps"].items()
        }
        vaults = {
            name: VaultProfile.model_validate(profile)
            for name, profile in raw["vaults"].items()
        }
    except ValidationError as exc:
        raise ConfigError(
            f"Invalid merged Scarf configuration: {_validation_summary(exc)}"
        ) from None

    if any(not pattern for pattern in hosts):
        raise ConfigError("Host profile patterns must not be empty")

    for profile_name, profile in _all_connection_profiles(defaults, hosts, networks):
        if profile.jump is not None and profile.jump not in jumps:
            raise ConfigError(
                f"{profile_name} refers to unknown jump profile {profile.jump!r}"
            )
        _validate_password_vault(profile_name, profile.password, vaults)

    for name, profile in jumps.items():
        _validate_password_vault(f"jumps.{name}", profile.password, vaults)

    return ScarfConfig(
        defaults=defaults,
        hosts=hosts,
        networks=networks,
        jumps=jumps,
        vaults=vaults,
    )


def _validate_password_vault(
    profile_name: str,
    password: PasswordSetting,
    vaults: dict[str, VaultProfile],
) -> None:
    sources = password if isinstance(password, list) else [password]
    for source in sources:
        if isinstance(source, VaultPasswordRef) and source.vault not in vaults:
            raise ConfigError(
                f"{profile_name} refers to unknown password vault {source.vault!r}"
            )


def _validate_password_setting(value: Any) -> Any:
    if isinstance(value, str) and not value:
        raise ValueError("must not be empty")
    if isinstance(value, list):
        if not value:
            raise ValueError("must contain at least one password source")
        if any(isinstance(source, str) and not source for source in value):
            raise ValueError("password sources must not be empty")
    return value


def _validation_summary(exc: ValidationError) -> str:
    messages: list[str] = []
    for error in exc.errors(include_url=False):
        location = tuple(str(item) for item in error["loc"])
        field = ".".join(location)
        if error["type"] == "extra_forbidden":
            key = location[-1] if location else "<unknown>"
            if len(location) == 1:
                messages.append(f"Unknown top-level config key {key!r}")
            else:
                messages.append(f"Unknown key {key!r} in {'.'.join(location[:-1])}")
        elif error["type"] == "missing":
            messages.append(f"{field} is required")
        else:
            messages.append(f"{field}: {error['msg']}")
    return "; ".join(messages)


def _all_connection_profiles(
    defaults: ConnectionProfile,
    hosts: dict[str, ConnectionProfile],
    networks: tuple[
        tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ConnectionProfile], ...
    ],
) -> Iterator[tuple[str, ConnectionProfile]]:
    yield "defaults", defaults
    yield from ((f"hosts.{name}", profile) for name, profile in hosts.items())
    yield from ((f"networks.{network}", profile) for network, profile in networks)


def _overlay_profile(
    base: ConnectionProfile, overlay: ConnectionProfile
) -> ConnectionProfile:
    updates = overlay.model_dump(exclude_unset=True)
    values = base.model_dump(exclude_unset=True)
    if "identity_file" in updates:
        values.pop("password", None)
    elif "password" in updates:
        values.pop("identity_file", None)
    values.update(updates)
    return ConnectionProfile.model_validate(values)
