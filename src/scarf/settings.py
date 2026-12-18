from collections.abc import Iterable
from pathlib import Path
from tempfile import gettempdir
from typing import Any, Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings

_base_dir = Path(__file__).parent.parent.resolve()


class TargetConfigurationError(ValueError):
    """The configured direct targets and scan ranges don't fit the operation."""


class Settings(BaseSettings):
    targets: list[str] = Field(validation_alias="SCARF_TARGETS", default=[])
    scan_targets: list[str] = Field(validation_alias="SCARF_SCAN", default=[])
    base_dir: Path = Field(validation_alias="SCARF_BASE_DIR", default=_base_dir)
    username: str = Field(validation_alias="SCARF_SSH_USERNAME", default="admin")
    password: str = Field(validation_alias="SCARF_SSH_PASSWORD", default="password")
    max_hosts: int = Field(validation_alias="SCARF_MAX_HOSTS", default=65_536)
    verify_host_key: bool = Field(validation_alias="SCARF_VERIFY_HOST_KEY", default=True)
    allow_ip_reuse: bool = Field(validation_alias="SCARF_ALLOW_IP_REUSE", default=False)
    log_dir: Path = Field(validation_alias="SCARF_LOG_DIR", default=Path.cwd())
    lock_dir: Path = Field(validation_alias="SCARF_LOCK_DIR", default=Path(gettempdir()) / "scarf_locks")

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
            raise TargetConfigurationError(
                "Provide a --target host or a --scan range"
            )

        if watch and self.targets:
            raise TargetConfigurationError("--watch requires --scan, not --target")

        return "target" if self.targets else "scan"

    @property
    def auth(self) -> tuple[str, str] | None:
        if self.username and self.password:
            return (self.username, self.password)
        return None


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
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    return settings
