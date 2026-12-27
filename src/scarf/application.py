import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from pathlib import Path

import asyncssh
import rich
from rich.console import Console

from scarf.device import AuthenticationFailure, Device, DeviceError, RunError
from scarf.scanner import Scanner, SentinelDevice
from scarf.settings import Settings

console = Console(log_path=False)


class CommandUsageError(ValueError):
    """A command option combination is invalid for the requested operation."""


def _scanner(settings: Settings, *, resolve_device_options: bool = True) -> Scanner:
    return Scanner(
        settings.scan_targets,
        auth=settings.auth,
        max_hosts=settings.max_hosts,
        known_hosts=() if settings.verify_host_key else None,
        allow_ip_reuse=settings.allow_ip_reuse,
        connection_options=(
            settings.connection_options if resolve_device_options else None
        ),
        probe_options=settings.probe_options,
    )


async def _direct_devices(settings: Settings) -> AsyncIterator[Device]:
    for target in settings.targets:
        options = settings.connection_options(target)
        yield Device(
            target,
            auth=options.auth,
            known_hosts=options.known_hosts,
            port=options.port,
            timeout=options.timeout,
        )


async def _until_authentication_failure(
    devices: AsyncIterator[Device], failure_event: asyncio.Event
) -> AsyncIterator[Device]:
    iterator = aiter(devices)

    async def next_device() -> Device:
        return await anext(iterator)

    while True:
        next_candidate = asyncio.create_task(next_device())
        auth_failure = asyncio.create_task(failure_event.wait())
        done, _ = await asyncio.wait(
            (next_candidate, auth_failure), return_when=asyncio.FIRST_COMPLETED
        )
        if auth_failure in done or failure_event.is_set():
            next_candidate.cancel()
            await asyncio.gather(next_candidate, return_exceptions=True)
            return
        auth_failure.cancel()
        await asyncio.gather(auth_failure, return_exceptions=True)
        try:
            yield next_candidate.result()
        except StopAsyncIteration:
            return


async def _dispatch(
    settings: Settings,
    body: Callable[[Device, str], Awaitable[None]],
    *,
    watch: bool = False,
    rate: float = 10,
) -> int:
    mode = settings.validate_target_mode(watch=watch)
    if mode == "target":
        devices = _direct_devices(settings)
    else:
        scanner = _scanner(settings)
        devices = scanner.scan(rate=rate) if watch else scanner.scan_once()
    pending: dict[str, Device] = {}
    active: dict[str, tuple[str | None, asyncio.Task[None]]] = {}
    condition = asyncio.Condition()
    authentication_failures: list[AuthenticationFailure] = []
    authentication_failure_event = asyncio.Event()
    closing = False
    discovered = 0

    async def run_device(candidate: Device) -> None:
        console.log(f"[cyan]Found {candidate.target}, attempting connection...[/cyan]")
        try:
            await candidate.connect()
            console.log(f"[green]Connected to {candidate.target}[/green]")
            prefix = f"[dim]{candidate.target}[/dim] "
            await body(candidate, prefix)
        except AuthenticationFailure as exc:
            authentication_failures.append(exc)
            authentication_failure_event.set()
            console.log(f"[yellow]Could not use {candidate.target}: {exc}[/yellow]")
        except (OSError, asyncssh.Error, DeviceError, TimeoutError) as exc:
            console.log(f"[yellow]Could not use {candidate.target}: {exc}[/yellow]")
        finally:
            await candidate.close()

    async def worker() -> None:
        while True:
            async with condition:
                await condition.wait_for(
                    lambda: (
                        closing or any(endpoint not in active for endpoint in pending)
                    )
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
                _tsk = asyncio.current_task()
                if _tsk and _tsk.cancelling():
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
        candidates = (
            _until_authentication_failure(devices, authentication_failure_event)
            if watch
            else devices
        )
        async for candidate in candidates:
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
        if authentication_failures:
            failed_targets = [
                target
                for failure in authentication_failures
                for target in failure.targets
            ]
            raise AuthenticationFailure(failed_targets)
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
    settings.validate_target_mode(scan_only=True)
    async for device in _scanner(settings, resolve_device_options=False).scan_once():
        rich.print(f"{device.target}\t{device.identity or 'unknown fingerprint'}")


async def scan_targets(settings: Settings, *, rate: float, watch: bool) -> None:
    settings.validate_target_mode(scan_only=True)
    scanner = _scanner(settings, resolve_device_options=False)
    devices = scanner.scan(rate=rate) if watch else scanner.scan_once()
    async for device in devices:
        if isinstance(device, SentinelDevice):
            console.log(f"[red]Lost {device.target}[/red]")
        else:
            identity = device.identity or "unknown fingerprint"
            console.log(f"[bold green]Found {device.target} ({identity})[/bold green]")


async def _dispatch_command(
    settings: Settings,
    body: Callable[[Device, str], Awaitable[None]],
    *,
    watch: bool,
    rate: float,
) -> None:
    if watch:
        console.log(
            "Watching for SSH-reachable devices; command will start when one is found."
        )
        await _dispatch(settings, body, watch=True, rate=rate)
        return

    discovered = await _dispatch(settings, body, watch=False, rate=rate)
    if discovered == 0:
        console.log(
            "[yellow]No SSH-reachable devices found; command was not run. "
            "Check the target configuration and SSH reachability.[/yellow]"
        )


async def run_command(
    settings: Settings,
    command: Sequence[str],
    *,
    watch: bool,
    rate: float,
    parse_output: bool,
    platform: str | None,
    template_dir: Path | Sequence[Path] | None,
) -> None:
    if parse_output and not platform:
        raise CommandUsageError("--platform is required when --parse is set")
    if not parse_output and (platform or template_dir):
        raise CommandUsageError("--platform and --template-dir require --parse")

    command_line = " ".join(command)

    async def run_on_device(device: Device, prefix: str) -> None:
        result = await device.run(command_line)
        stderr = result.stderr
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8")
        if parse_output:
            if result.exit_status != 0:
                raise RunError(
                    f"Command returned non-zero status: {result.exit_status} {stderr}"
                )
            assert platform is not None
            try:
                parsed_result = result.parse(
                    platform=platform, template_dir=template_dir
                )
            # ntc-templates may let raw index/template errors escape its wrapper.
            except Exception as exc:  # noqa: BLE001
                console.log(
                    f"[red]Could not parse {command_line!r} on {device.target}: {exc}[/red]"
                )
                return
            rich.print_json(parsed_result.to_parsed_json)
            return

        output = result.stdout
        if isinstance(output, bytes):
            output = output.decode("utf-8")
        for line in output.splitlines():
            rich.print(f"{prefix}{line}")
        if result.exit_status != 0:
            raise RunError(
                f"Command returned non-zero status: {result.exit_status} {stderr}"
            )

    await _dispatch_command(settings, run_on_device, watch=watch, rate=rate)


async def stream_command(
    settings: Settings,
    command: Sequence[str],
    *,
    watch: bool,
    rate: float,
) -> None:
    command_line = " ".join(command)

    async def stream_on_device(device: Device, prefix: str) -> None:
        async for line in device.stream(command_line):
            rich.print(f"{prefix}{line}")

    await _dispatch_command(settings, stream_on_device, watch=watch, rate=rate)
