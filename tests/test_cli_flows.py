import runpy
import sys

import click
import pytest
from click.testing import CliRunner

import scarf.cli as cli_module
from scarf.application import CommandUsageError
from scarf.device import AuthenticationFailure
from scarf.settings import TargetConfigurationError


@pytest.mark.parametrize(
    ("error", "expected", "message"),
    [
        (
            CommandUsageError("bad command options"),
            click.UsageError,
            "bad command options",
        ),
        (
            TargetConfigurationError("bad targets"),
            click.UsageError,
            "bad targets",
        ),
        (ValueError("bad value"), click.ClickException, "bad value"),
    ],
)
def test_invoke_converts_operation_errors(monkeypatch, error, expected, message):
    def raise_error(action):
        raise error

    monkeypatch.setattr(cli_module.asyncio, "run", raise_error)

    with pytest.raises(expected, match=message):
        cli_module._invoke(None)


def test_invoke_handles_keyboard_interrupt(monkeypatch):
    output = []

    def interrupt(action):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli_module.asyncio, "run", interrupt)
    monkeypatch.setattr(cli_module.click, "echo", output.append)

    cli_module._invoke(None)

    assert output == ["\nInterrupted."]


def test_cli_uses_exit_code_255_for_authentication_failures(monkeypatch):
    async def fail_authentication(*_args, **_kwargs):
        raise AuthenticationFailure("switch-a.lab")

    monkeypatch.setattr(cli_module, "configure_settings", lambda **_kwargs: object())
    monkeypatch.setattr(cli_module, "run_command", fail_authentication)
    result = CliRunner().invoke(
        cli_module.cli,
        ["--target", "switch-a.lab", "run", "show", "version"],
    )

    assert result.exit_code == 255
    assert "SSH authentication failed for switch-a.lab" in result.output


@pytest.mark.parametrize(
    "arguments",
    [
        ["info"],
        ["scan", "--once"],
        ["run", "show", "version"],
        ["stream", "--", "tail", "-f", "log"],
    ],
)
def test_cli_routes_commands_to_async_operations(monkeypatch, arguments):
    received = []

    def action(*args, **kwargs):
        received.append((args, kwargs))

        async def complete():
            return None

        return complete()

    for name in ("show_info", "scan_targets", "run_command", "stream_command"):
        monkeypatch.setattr(cli_module, name, action)
    monkeypatch.setattr(cli_module, "configure_settings", lambda **kwargs: "settings")

    def capture(coroutine):
        coroutine.close()
        received.append("invoked")

    monkeypatch.setattr(cli_module, "_invoke", capture)
    result = CliRunner().invoke(
        cli_module.cli,
        ["--target", "edge-sw.lab", "--log-dir", ".", *arguments],
    )

    assert result.exit_code == 0, result.output
    assert received[-1] == "invoked"
    assert len(received) == 2


def test_main_invokes_click_group(monkeypatch):
    called = []
    monkeypatch.setattr(cli_module, "cli", lambda: called.append(True))

    cli_module.main()

    assert called == [True]


def test_module_entry_point_runs_cli(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["scarf", "--help"])

    with pytest.raises(SystemExit) as raised:
        runpy.run_path(cli_module.__file__, run_name="__main__")

    assert raised.value.code == 0
