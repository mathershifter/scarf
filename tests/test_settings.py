import pytest
from click.testing import CliRunner
from pydantic import ValidationError

from scarf.cli import cli
from scarf.settings import Settings, TargetConfigurationError


def make_settings(targets, scan_targets):
    return Settings(SCARF_TARGETS=targets, SCARF_SCAN=scan_targets)


@pytest.mark.parametrize(
    ("targets", "scan_targets", "mode"),
    [
        (["edge-sw.lab"], [], "target"),
        ([], ["192.0.2.0/24"], "scan"),
    ],
)
def test_validate_target_mode_selects_configured_mode(targets, scan_targets, mode):
    settings = make_settings(targets, scan_targets)

    assert settings.validate_target_mode() == mode


@pytest.mark.parametrize(
    ("targets", "scan_targets", "kwargs", "message"),
    [
        ([], [], {}, "Provide a --target host or a --scan range"),
        (
            ["edge-sw.lab"],
            ["192.0.2.0/24"],
            {},
            "Use either --target or --scan, not both",
        ),
        (
            ["edge-sw.lab"],
            [],
            {"scan_only": True},
            "Use --scan for discovery commands, not --target",
        ),
        (
            [],
            [],
            {"scan_only": True},
            "Provide at least one --scan range",
        ),
        (
            ["edge-sw.lab"],
            [],
            {"watch": True},
            "--watch requires --scan, not --target",
        ),
    ],
)
def test_validate_target_mode_rejects_invalid_configuration(
    targets, scan_targets, kwargs, message
):
    if targets and scan_targets:
        with pytest.raises(ValidationError, match=message):
            make_settings(targets, scan_targets)
        return

    settings = make_settings(targets, scan_targets)

    with pytest.raises(TargetConfigurationError, match=message):
        settings.validate_target_mode(**kwargs)


def test_configure_settings_validates_explicit_modes_on_creation(tmp_path):
    from scarf.settings import configure_settings

    with pytest.raises(ValidationError, match="Use either --target or --scan"):
        configure_settings(
            targets=["edge-sw.lab"],
            scan_targets=["192.0.2.0/24"],
            username="admin",
            password="password",
            max_hosts=65_536,
            log_dir=tmp_path / "logs",
            lock_dir=tmp_path / "locks",
            cwd=tmp_path,
            home=tmp_path / "home",
        )


def test_validate_scan_only_returns_scan_mode():
    settings = make_settings([], ["192.0.2.0/24"])

    assert settings.validate_target_mode(scan_only=True) == "scan"


def test_auth_is_none_without_a_complete_username_password_pair():
    settings = Settings(SCARF_SSH_USERNAME="admin", SCARF_SSH_PASSWORD="")

    assert settings.auth is None


def test_configure_settings_applies_explicit_values_and_creates_directories(tmp_path):
    from scarf.settings import configure_settings

    logs = tmp_path / "logs"
    locks = tmp_path / "locks"
    settings = configure_settings(
        targets=["edge-sw.lab"],
        username="operator",
        password="secret",
        max_hosts=42,
        log_dir=logs,
        lock_dir=locks,
        verify_host_key=False,
        allow_ip_reuse=True,
        cwd=tmp_path,
        home=tmp_path / "home",
    )

    assert settings.targets == ["edge-sw.lab"]
    assert settings.auth == ("operator", "secret")
    assert settings.max_hosts == 42
    assert settings.verify_host_key is False
    assert settings.allow_ip_reuse is True
    assert settings.log_dir == logs
    assert settings.lock_dir == locks
    assert logs.is_dir()


def test_cli_reports_conflicting_environment_targets_as_usage_error(tmp_path):
    result = CliRunner().invoke(
        cli,
        ["run", "show", "version"],
        env={
            "HOME": str(tmp_path),
            "SCARF_TARGETS": '["edge-sw.lab"]',
            "SCARF_SCAN": '["192.0.2.0/24"]',
        },
    )

    assert result.exit_code == 2
    assert "Use either --target or --scan, not both" in result.output
