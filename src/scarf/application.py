import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import asyncssh
import rich
from ntc_templates.parse import parse_output as ntc_parse_output
from rich.console import Console

from scarf.device import Device, DeviceError
from scarf.scanner import Scanner, SentinelDevice
from scarf.settings import Settings

console = Console(log_path=False)


class CommandUsageError(ValueError):
    """A command option combination is invalid for the requested operation."""


async def _dispatch(
    settings: Settings,
    body: Callable[[Device, str], Awaitable[None]],
    *,
    watch: bool = False,
    rate: float = 10,
) -> int:
    scanner = Scanner(
        settings.targets,
        auth=settings.auth,
        max_hosts=settings.max_hosts,
    )
    devices = scanner.scan(rate=rate) if watch else scanner.scan_once()
    pending: dict[str, Device] = {}
    active: dict[str, tuple[str | None, asyncio.Task[None]]] = {}
    condition = asyncio.Condition()
    closing = False
    discovered = 0

    async def run_device(candidate: Device) -> None:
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

    async def worker() -> None:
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
                command_task = asyncio.create_task(run_device(candidate))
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

    workers = [asyncio.create_task(worker()) for _ in range(8)]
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

            discovered += 1
            async with condition:
                # Keep at most one not-yet-started command per endpoint.
                pending[candidate.target] = candidate
                condition.notify_all()

        # A one-pass scan waits for its commands; watch mode runs until canceled.
        async with condition:
            await condition.wait_for(lambda: not pending and not active)
            closing = True
            condition.notify_all()
        await asyncio.gather(*workers)
        return discovered
    except BaseException:
        async with condition:
            pending.clear()
            for _, command_task in active.values():
                command_task.cancel()
            closing = True
            condition.notify_all()
        for worker_task in workers:
            worker_task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        raise


async def show_info(settings: Settings) -> None:
    scanner = Scanner(
        settings.targets,
        auth=settings.auth,
        max_hosts=settings.max_hosts,
    )
    async for device in scanner.scan_once():
        rich.print(f"{device.target}\t{device.identity or 'unknown fingerprint'}")


async def scan_targets(settings: Settings, *, rate: float, watch: bool) -> None:
    scanner = Scanner(
        settings.targets,
        auth=settings.auth,
        max_hosts=settings.max_hosts,
    )
    devices = scanner.scan(rate=rate) if watch else scanner.scan_once()
    async for device in devices:
        if isinstance(device, SentinelDevice):
            console.log(f"[red]Lost {device.target}[/red]")
        else:
            identity = device.identity or "unknown fingerprint"
            console.log(f"[bold green]Found {device.target} ({identity})[/bold green]")


async def run_command(
    settings: Settings,
    command: Sequence[str],
    *,
    watch: bool,
    rate: float,
    parse_output: bool,
    platform: str | None,
    template_dir: Path | None,
) -> None:
    if parse_output and not platform:
        raise CommandUsageError("--platform is required when --parse is set")
    if not parse_output and (platform or template_dir):
        raise CommandUsageError("--platform and --template-dir require --parse")

    command_line = " ".join(command)

    async def body(device: Device, prefix: str) -> None:
        if parse_output:
            lines = [line async for line in device.stream(command_line)]
            try:
                records = ntc_parse_output(
                    platform=platform,
                    command=command_line,
                    data="\n".join(lines),
                    template_dir=str(template_dir) if template_dir else None,
                )
            # ntc-templates may let raw index/template errors escape its wrapper.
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

    if watch:
        console.log(
            "Watching for SSH-reachable devices; command will run when one is found."
        )
        await _dispatch(settings, body, watch=True, rate=rate)
        return

    discovered = await _dispatch(settings, body, watch=False, rate=rate)
    if discovered == 0:
        console.log(
            "[yellow]No SSH-reachable devices found; command was not run. "
            "Check the target configuration and SSH reachability.[/yellow]"
        )
