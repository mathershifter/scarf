from collections.abc import Iterable
from pathlib import Path
from tempfile import gettempdir

from pydantic import Field
from pydantic_settings import BaseSettings

_base_dir = Path(__file__).parent.parent.resolve()
class Settings(BaseSettings):
    targets: list[str] = Field(validation_alias="SCARF_TARGETS", default=[])
    base_dir: Path = Field(validation_alias="SCARF_BASE_DIR", default=_base_dir)
    username: str = Field(validation_alias="SCARF_SSH_USERNAME", default="admin")
    password: str = Field(validation_alias="SCARF_SSH_PASSWORD", default="password")
    max_hosts: int = Field(validation_alias="SCARF_MAX_HOSTS", default=65_536)
    verify_host_key: bool = Field(validation_alias="SCARF_VERIFY_HOST_KEY", default=True)
    allow_ip_reuse: bool = Field(validation_alias="SCARF_ALLOW_IP_REUSE", default=False)
    log_dir: Path = Field(validation_alias="SCARF_LOG_DIR", default=Path.cwd())
    lock_dir: Path = Field(validation_alias="SCARF_LOCK_DIR", default=Path(gettempdir()) / "scarf_locks")


    @property
    def auth(self) -> tuple[str, str] | None:
        if self.username and self.password:
            return (self.username, self.password)
        return None


def configure_settings(
    *,
    targets: Iterable[str],
    username: str,
    password: str,
    max_hosts: int,
    log_dir: Path,
    lock_dir: Path,
    verify_host_key: bool | None = None,
    allow_ip_reuse: bool | None = None,
) -> Settings:
    settings = Settings()
    selected_targets = list(targets)
    if selected_targets:
        settings.targets = selected_targets
    settings.username = username
    settings.password = password
    settings.max_hosts = max_hosts
    if verify_host_key is not None:
        settings.verify_host_key = verify_host_key
    if allow_ip_reuse is not None:
        settings.allow_ip_reuse = allow_ip_reuse
    settings.log_dir = log_dir
    settings.lock_dir = lock_dir
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    return settings
