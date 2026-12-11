import asyncio
import json
from importlib.metadata import version
from pathlib import Path

import asyncssh
import click
import rich
from ntc_templates.parse import parse_output as ntc_parse_output
from rich.console import Console

from scarf.device import AuthHandler, Device, DeviceError
from scarf.scanner import Scanner, SentinelDevice
from scarf.settings import Settings

console = Console(log_path=False)
settings = Settings()


@click.group()
@click.version_option(version("scarf"), "-v", "--version")
@click.option(
    "-t",
    "--target",
    multiple=True,
    default=(),
    help="Hostname, IP address or IP network to scan (may be repeated)",
)
@click.option(
    "--username",
    "-l",
    default=settings.username,
    show_default=True,
    help="SSH username",
)
@click.option(
    "--password",
    "-p",
    default=settings.password,
    show_default=False,
    help="SSH password",
)
@click.option(
    "--max-hosts",
    type=click.IntRange(min=1),
    default=settings.max_hosts,
    show_default=True,
    help="Maximum number of IP addresses to probe per target set",
)
@click.option(
    "--lock-dir",
    type=click.Path(file_okay=False, dir_okay=True, writable=True),
    default=settings.lock_dir,
    show_default=True,
    help="Directory to store per-device lock files",
)
@click.option(
    "--log-dir",
    type=click.Path(file_okay=False, dir_okay=True, writable=True),
    default=settings.log_dir,
    show_default=True,
    help="Directory to store log files",
)
@click.pass_context
def cli(ctx, target, username, password, max_hosts, log_dir, lock_dir) -> None:
    ctx.ensure_object(Settings)
    settings.username = username
    settings.password = password
    settings.max_hosts = max_hosts
    settings.log_dir = Path(log_dir)
    settings.targets = list(target)
    settings.lock_dir = Path(lock_dir)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    ctx.obj = settings


async def _dispatch_async(
    targets,
    auth: AuthHandler | tuple[str, str] | None,
    body,
    *,
    watch: bool = False,
    rate: float = 10,
    max_hosts: int = 65_536,
) -> None:
    scanner = Scanner(
        targets,
        auth=auth,
        max_hosts=max_hosts,
    )
    devices = scanner.scan(rate=rate) if watch else scanner.scan_once()
    pending: dict[str, Device] = {}
    active: dict[str, tuple[str | None, asyncio.Task[None]]] = {}
    condition = asyncio.Condition()
    closing = False

    async def _run_device(candidate: Device) -> None:
        console.log(f"[cyan]Found {candidate.target}, attempting connection...[/cyan]")
        try:
            await candidate.connect()
            console.log(f"[green]Connected to {candidate.target}[/green]")
            prefix = f"[dim]{candidate.target}[/dim] "
            await body(candidate, prefix)
        except (OSError, asyncssh.Error, DeviceError, TimeoutError) as exc:
            console.log(f"[yellow]Could not use {candidate.target}: {exc}[/yellow]")
        finally:
            await candidate.close()

    async def _worker() -> None:
        while True:
            async with condition:
                await condition.wait_for(
                    lambda: closing
                    or any(endpoint not in active for endpoint in pending)
                )
                if closing:
                    return
                endpoint = next(
                    endpoint for endpoint in pending if endpoint not in active
                )
                candidate = pending.pop(endpoint)
                command_task = asyncio.create_task(_run_device(candidate))
                active[endpoint] = (candidate.identity, command_task)
                condition.notify_all()

            try:
                await command_task
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                # The command was cancelled because its endpoint disappeared.
            finally:
                async with condition:
                    current = active.get(endpoint)
                    if current is not None and current[1] is command_task:
                        del active[endpoint]
                    condition.notify_all()

    workers = [asyncio.create_task(_worker()) for _ in range(8)]
    try:
        async for candidate in devices:
            if isinstance(candidate, SentinelDevice):
                console.log(f"[red]Lost {candidate.target}[/red]")
                async with condition:
                    queued = pending.get(candidate.target)
                    if queued is not None and queued.identity == candidate.identity:
                        del pending[candidate.target]
                    running = active.get(candidate.target)
                    if running is not None and running[0] == candidate.identity:
                        running[1].cancel()
                    condition.notify_all()
                continue
            async with condition:
                # Keep at most one not-yet-started command for each endpoint.
                # Repeated discoveries replace stale pending work instead of
                # blocking the watch scan on a full queue.
                pending[candidate.target] = candidate
                condition.notify_all()

        # A one-pass scan doesn't return until every discovered command has
        # finished. Watch mode normally runs until cancellation.
        async with condition:
            await condition.wait_for(lambda: not pending and not active)
            closing = True
            condition.notify_all()
        await asyncio.gather(*workers)
    except BaseException:
        # Cancellation/error stops workers; their finally blocks close any
        # connection which had already been opened.
        async with condition:
            pending.clear()
            for _, command_task in active.values():
                command_task.cancel()
            closing = True
            condition.notify_all()
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        raise


def _dispatch(
    targets,
    auth: AuthHandler | tuple[str, str] | None,
    body,
    *,
    watch: bool = False,
    rate: float = 10,
    max_hosts: int = 65_536,
) -> None:
    async def run():
        await _dispatch_async(
            targets,
            auth,
            body,
            watch=watch,
            rate=rate,
            max_hosts=max_hosts,
        )

    try:
        asyncio.run(run())
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    except KeyboardInterrupt:
        console.log("\n[yellow]Interrupted.[/yellow]")


@cli.command()
@click.pass_context
def info(ctx):
    """Print endpoint and SSH fingerprint information in one pass."""

    async def run():
        scanner = Scanner(
            ctx.obj.targets,
            auth=ctx.obj.auth,
            max_hosts=ctx.obj.max_hosts,
        )
        async for device in scanner.scan_once():
            rich.print(f"{device.target}\t{device.identity or 'unknown fingerprint'}")

    try:
        asyncio.run(run())
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc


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
def scan(ctx, rate, watch):
    """Print SSH-reachable endpoints once or watch for presence changes."""

    async def run():
        scanner = Scanner(
            ctx.obj.targets,
            auth=ctx.obj.auth,
            max_hosts=ctx.obj.max_hosts,
        )
        devices = scanner.scan(rate=rate) if watch else scanner.scan_once()
        async for device in devices:
            if isinstance(device, SentinelDevice):
                console.log(f"[red]Lost {device.target}[/red]")
            else:
                identity = device.identity or "unknown fingerprint"
                console.log(
                    f"[bold green]Found {device.target} ({identity})[/bold green]"
                )

    try:
        asyncio.run(run())
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    except KeyboardInterrupt:
        console.log("\n[yellow]Interrupted.[/yellow]")


@cli.command()
@click.argument("command", nargs=-1, required=True)
@click.option("--watch", is_flag=True, help="Repeat discovery and run on new devices")
@click.option("--parse", "parse_output", is_flag=True, help="Parse command output with an NTC TextFSM template")
@click.option("--platform", help="NTC platform name, such as arista_eos (required with --parse)")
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
def run(ctx, command, watch, parse_output, platform, template_dir, rate):
    """Execute an arbitrary shell command on each discovered endpoint."""
    if parse_output and not platform:
        raise click.UsageError("--platform is required when --parse is set")
    if not parse_output and (platform or template_dir):
        raise click.UsageError("--platform and --template-dir require --parse")

    async def body(device: Device, prefix: str) -> None:
        command_line = " ".join(command)
        if parse_output:
            lines = [line async for line in device.stream(command_line)]
            try:
                records = ntc_parse_output(
                    platform=platform,
                    command=command_line,
                    data="\n".join(lines),
                    template_dir=str(template_dir) if template_dir else None,
                )
            # ntc-templates wraps command/template matching failures, but raw
            # index and template-loading errors can escape from its setup code.
            except Exception as exc:  # noqa: BLE001
                console.log(
                    f"[red]Could not parse {command_line!r} on {device.target}: {exc}[/red]"
                )
                return

            result = {
                "target": device.target,
                "identity": device.identity,
                "platform": platform,
                "command": command_line,
                "results": records,
            }
            rich.print_json(json.dumps(result))
            return

        async for line in device.stream(command_line):
            rich.print(f"{prefix}{line}")

    _dispatch(
        ctx.obj.targets,
        auth=ctx.obj.auth,
        body=body,
        watch=watch,
        rate=rate,
        max_hosts=ctx.obj.max_hosts,
    )


def main():
    try:
        cli()
    except KeyboardInterrupt:
        console.log("\n[yellow]Interrupted.[/yellow]")


if __name__ == "__main__":
    main()
