import asyncio
from importlib.metadata import version
from pathlib import Path

import click
from pydantic import ValidationError

from scarf.application import (
    CommandUsageError,
    run_command,
    scan_targets,
    show_info,
    stream_command,
)
from scarf.config import ConfigError
from scarf.device import AuthenticationFailure
from scarf.settings import TargetConfigurationError, configure_settings
from scarf.vault import VaultError


class AuthenticationClickException(click.ClickException):
    """Report SSH authentication failures with the conventional exit code."""

    exit_code = 255


@click.group()
@click.version_option(version("scarf"), "-v", "--version")
@click.option(
    "-t",
    "--target",
    multiple=True,
    default=(),
    help="Connect directly to this hostname or host address (may be repeated)",
)
@click.option(
    "-s",
    "--scan",
    "scan_targets",
    multiple=True,
    default=(),
    help="Scan this IP address or network for SSH devices (may be repeated)",
)
@click.option("--username", "-l", default=None, help="SSH username")
@click.option("--password", "-p", default=None, show_default=False, help="SSH password")
@click.option(
    "--max-hosts",
    type=click.IntRange(min=1),
    default=None,
    help="Maximum number of IP addresses to probe per target set",
)
@click.option(
    "--lock-dir",
    type=click.Path(file_okay=False, dir_okay=True, writable=True, path_type=Path),
    default=None,
    help="Directory to store per-device lock files",
)
@click.option(
    "--log-dir",
    type=click.Path(file_okay=False, dir_okay=True, writable=True, path_type=Path),
    default=None,
    help="Directory to store log files",
)
@click.option(
    "--host-key-check/--no-host-key-check",
    default=None,
    help="Enable or disable SSH host key verification",
)
@click.option(
    "--allow-ip-reuse/--no-allow-ip-reuse",
    default=None,
    help="Use known_hosts instead of the discovered key when connecting",
)
@click.pass_context
def cli(
    ctx,
    target,
    scan_targets,
    username,
    password,
    max_hosts,
    log_dir,
    lock_dir,
    host_key_check,
    allow_ip_reuse,
) -> None:
    try:
        ctx.obj = configure_settings(
            targets=target,
            scan_targets=scan_targets,
            username=username,
            password=password,
            max_hosts=max_hosts,
            log_dir=log_dir,
            lock_dir=lock_dir,
            verify_host_key=host_key_check,
            allow_ip_reuse=allow_ip_reuse,
        )
    except ValidationError as exc:
        detail = exc.errors()[0].get("ctx", {}).get("error")
        message = str(detail) if detail is not None else str(exc)
        raise click.UsageError(message) from exc
    except ConfigError as exc:
        raise click.UsageError(str(exc)) from exc


def _invoke(action) -> None:
    try:
        asyncio.run(action)
    except CommandUsageError as exc:
        raise click.UsageError(str(exc)) from exc
    except TargetConfigurationError as exc:
        raise click.UsageError(str(exc)) from exc
    except AuthenticationFailure as exc:
        raise AuthenticationClickException(str(exc)) from exc
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    except KeyboardInterrupt:
        click.echo("\nInterrupted.")


@cli.command()
@click.pass_context
def info(ctx) -> None:
    """Print endpoint and SSH fingerprint information in one pass."""
    _invoke(show_info(ctx.obj))


@cli.command()
@click.option(
    "-r",
    "--rate",
    type=click.FloatRange(min=0),
    default=10,
    show_default=True,
    help="Seconds between watch passes",
)
@click.option(
    "--watch/--once",
    "watch",
    default=True,
    help="Keep watching or run one scan pass (default: watch)",
)
@click.pass_context
def scan(ctx, rate, watch) -> None:
    """Print SSH-reachable endpoints once or watch for presence changes."""
    _invoke(scan_targets(ctx.obj, rate=rate, watch=watch))


@cli.command()
@click.argument("command", nargs=-1, required=True)
@click.option("--watch", is_flag=True, help="Repeat discovery and run on new devices")
@click.option(
    "--parse",
    "parse_output",
    is_flag=True,
    help="Parse command output with an NTC TextFSM template",
)
@click.option(
    "--platform",
    help="NTC platform name, such as arista_eos (required with --parse)",
)
@click.option(
    "--template-dir",
    multiple=True,
    type=click.Path(
        file_okay=False,
        dir_okay=True,
        exists=True,
        readable=True,
        path_type=Path,
    ),
    help=(
        "Custom TextFSM template directory with an NTC index; may be repeated "
        "in lookup order before bundled templates"
    ),
)
@click.option(
    "-r",
    "--rate",
    type=click.FloatRange(min=0),
    default=10,
    show_default=True,
    help="Seconds between watch passes",
)
@click.pass_context
def run(ctx, command, watch, parse_output, platform, template_dir, rate) -> None:
    """Run a command to completion on each target."""
    _invoke(
        run_command(
            ctx.obj,
            command,
            watch=watch,
            rate=rate,
            parse_output=parse_output,
            platform=platform,
            template_dir=template_dir,
        )
    )


@cli.command()
@click.argument("command", nargs=-1, required=True)
@click.option(
    "--watch", is_flag=True, help="Repeat discovery and stream on new devices"
)
@click.option(
    "-r",
    "--rate",
    type=click.FloatRange(min=0),
    default=10,
    show_default=True,
    help="Seconds between watch passes",
)
@click.pass_context
def stream(ctx, command, watch, rate) -> None:
    """Stream command output as it arrives from each target."""
    _invoke(stream_command(ctx.obj, command, watch=watch, rate=rate))


@cli.group()
def vault() -> None:
    """Manage passwords in configured vaults."""


@vault.command("set")
@click.argument("vault_name")
@click.argument("key")
@click.pass_context
def vault_set(ctx, vault_name: str, key: str) -> None:
    """Store a password in a configured vault."""
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    try:
        ctx.obj.set_vault_password(vault_name, key, password)
    except VaultError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Stored credential {key!r} in vault {vault_name!r}.")


@vault.command("delete")
@click.argument("vault_name")
@click.argument("key")
@click.pass_context
def vault_delete(ctx, vault_name: str, key: str) -> None:
    """Delete a password from a configured vault."""
    if not click.confirm(f"Delete credential {key!r} from vault {vault_name!r}?"):
        raise click.Abort
    try:
        ctx.obj.delete_vault_password(vault_name, key)
    except VaultError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Deleted credential {key!r} from vault {vault_name!r}.")


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
