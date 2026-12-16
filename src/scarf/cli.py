import asyncio
from importlib.metadata import version
from pathlib import Path

import click

from scarf.application import (
    CommandUsageError,
    run_command,
    scan_targets,
    show_info,
    stream_command,
)
from scarf.settings import Settings, configure_settings

defaults = Settings()


@click.group()
@click.version_option(version("scarf"), "-v", "--version")
@click.option(
    "-t",
    "--target",
    multiple=True,
    default=(),
    help="Hostname, IP address or IP network to scan (may be repeated)",
)
@click.option("--username", "-l", default=defaults.username, show_default=True, help="SSH username")
@click.option("--password", "-p", default=defaults.password, show_default=False, help="SSH password")
@click.option(
    "--max-hosts",
    type=click.IntRange(min=1),
    default=defaults.max_hosts,
    show_default=True,
    help="Maximum number of IP addresses to probe per target set",
)
@click.option(
    "--lock-dir",
    type=click.Path(file_okay=False, dir_okay=True, writable=True, path_type=Path),
    default=defaults.lock_dir,
    show_default=True,
    help="Directory to store per-device lock files",
)
@click.option(
    "--log-dir",
    type=click.Path(file_okay=False, dir_okay=True, writable=True, path_type=Path),
    default=defaults.log_dir,
    show_default=True,
    help="Directory to store log files",
)
@click.option(
    "--host-key-check/--no-host-key-check",
    default=defaults.verify_host_key,
    help="Enable or disable SSH host key verification",
)
@click.option(
    "--allow-ip-reuse/--no-allow-ip-reuse",
    default=defaults.allow_ip_reuse,
    help="Use known_hosts instead of the discovered key when connecting",
)
@click.pass_context
def cli(
    ctx,
    target,
    username,
    password,
    max_hosts,
    log_dir,
    lock_dir,
    host_key_check,
    allow_ip_reuse,
) -> None:
    ctx.obj = configure_settings(
        targets=target,
        username=username,
        password=password,
        max_hosts=max_hosts,
        log_dir=log_dir,
        lock_dir=lock_dir,
        verify_host_key=host_key_check,
        allow_ip_reuse=allow_ip_reuse,
    )


def _invoke(action) -> None:
    try:
        asyncio.run(action)
    except CommandUsageError as exc:
        raise click.UsageError(str(exc)) from exc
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
@click.option(
    "--watch", is_flag=True, help="Repeat discovery and run on new devices"
)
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
    type=click.Path(
        file_okay=False,
        dir_okay=True,
        exists=True,
        readable=True,
        path_type=Path,
    ),
    help="Custom TextFSM template directory containing an NTC-compatible index",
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
    """Run a command to completion on each discovered endpoint."""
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
    """Stream command output as it arrives from each discovered endpoint."""
    _invoke(stream_command(ctx.obj, command, watch=watch, rate=rate))


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
