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
        )


def test_cli_reports_conflicting_environment_targets_as_usage_error():
    result = CliRunner().invoke(
        cli,
        ["run", "show", "version"],
        env={
            "SCARF_TARGETS": '["edge-sw.lab"]',
            "SCARF_SCAN": '["192.0.2.0/24"]',
        },
    )

    assert result.exit_code == 2
    assert "Use either --target or --scan, not both" in result.output
