import asyncio

import pytest

from scarf import application
from scarf.device import AuthenticationFailure
from scarf.result import Result
from scarf.settings import Settings, TargetConfigurationError


class FakeDevice:
    def __init__(
        self, target: str, auth=None, known_hosts=(), port=22, timeout=10, **kwargs
    ):
        self.target = target
        self.identity = None
        self.auth = auth
        self.known_hosts = known_hosts
        self.port = port
        self.timeout = timeout
        self.commands: list[str] = []

    async def connect(self):
        pass

    async def close(self):
        pass

    async def run(self, command: str) -> Result:
        self.commands.append(command)
        return Result(
            target=self.target,
            identity=self.identity,
            command=command,
            exit_status=0,
            stdout="version output\n",
            stderr="",
        )

    async def stream(self, command: str):
        self.commands.append(command)
        yield "streamed output"


def make_settings(*, targets, scan_targets):
    return Settings(SCARF_TARGETS=targets, SCARF_SCAN=scan_targets)


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["edge-sw.lab", "192.0.2.10"])
async def test_run_uses_direct_device_and_preserves_target(monkeypatch, target):
    created = []
    printed = []

    def make_device(*args, **kwargs):
        device = FakeDevice(*args, **kwargs)
        created.append(device)
        return device

    def unexpected_scanner(*args, **kwargs):
        pytest.fail("direct --target should not construct a Scanner")

    monkeypatch.setattr(application, "Device", make_device)
    monkeypatch.setattr(application, "Scanner", unexpected_scanner)
    monkeypatch.setattr(application.rich, "print", printed.append)

    settings = make_settings(targets=[target], scan_targets=[])
    await application.run_command(
        settings,
        ("show", "version"),
        watch=False,
        rate=10,
        parse_output=False,
        platform=None,
        template_dir=None,
    )

    assert len(created) == 1
    assert created[0].target == target
    assert created[0].commands == ["show version"]
    assert printed == [f"[dim]{target}[/dim] version output"]


@pytest.mark.asyncio
async def test_dispatch_raises_after_any_device_authentication_failure(monkeypatch):
    class AuthenticationFailedDevice(FakeDevice):
        async def connect(self):
            raise AuthenticationFailure(self.target)

    monkeypatch.setattr(
        application,
        "Device",
        lambda *args, **kwargs: AuthenticationFailedDevice(*args, **kwargs),
    )

    with pytest.raises(AuthenticationFailure, match="edge-sw.lab"):
        await application.run_command(
            make_settings(targets=["edge-sw.lab"], scan_targets=[]),
            ("show", "version"),
            watch=False,
            rate=10,
            parse_output=False,
            platform=None,
            template_dir=None,
        )


@pytest.mark.asyncio
async def test_watch_device_stream_stops_on_authentication_failure():
    candidate = FakeDevice("edge-sw.lab")
    failure_event = asyncio.Event()
    waiting_for_next = asyncio.Event()

    async def device_stream():
        yield candidate
        waiting_for_next.set()
        await asyncio.Event().wait()

    async def consume():
        return [
            device
            async for device in application._until_authentication_failure(
                device_stream(), failure_event
            )
        ]

    task = asyncio.create_task(consume())
    await waiting_for_next.wait()
    failure_event.set()

    assert await asyncio.wait_for(task, timeout=1) == [candidate]


@pytest.mark.asyncio
async def test_run_with_scan_targets_uses_scanner(monkeypatch):
    scanned_targets = []
    printed = []
    device = FakeDevice("192.0.2.10")

    class FakeScanner:
        def __init__(self, targets, auth, **kwargs):
            scanned_targets.extend(targets)

        async def scan_once(self):
            yield device

    def unexpected_device(*args, **kwargs):
        pytest.fail("--scan should obtain devices from Scanner")

    monkeypatch.setattr(application, "Scanner", FakeScanner)
    monkeypatch.setattr(application, "Device", unexpected_device)
    monkeypatch.setattr(application.rich, "print", printed.append)

    settings = make_settings(targets=[], scan_targets=["192.0.2.0/24"])
    await application.run_command(
        settings,
        ("show", "version"),
        watch=False,
        rate=10,
        parse_output=False,
        platform=None,
        template_dir=None,
    )

    assert scanned_targets == ["192.0.2.0/24"]
    assert printed == ["[dim]192.0.2.10[/dim] version output"]


@pytest.mark.asyncio
@pytest.mark.parametrize("parse_output", [False, True])
async def test_run_decodes_byte_stderr_on_failure(monkeypatch, parse_output):
    messages = []

    class FailedDevice(FakeDevice):
        async def run(self, command: str) -> Result:
            return Result(
                target=self.target,
                identity=self.identity,
                command=command,
                exit_status=1,
                stdout="",
                stderr=b"permission denied",
            )

    monkeypatch.setattr(
        application,
        "Device",
        lambda *args, **kwargs: FailedDevice(*args, **kwargs),
    )
    monkeypatch.setattr(application.console, "log", messages.append)

    await application.run_command(
        make_settings(targets=["edge-sw.lab"], scan_targets=[]),
        ("show", "version"),
        watch=False,
        rate=10,
        parse_output=parse_output,
        platform="cisco_ios" if parse_output else None,
        template_dir=None,
    )

    assert any(
        "Command returned non-zero status: 1 permission denied" in message
        for message in messages
    )


@pytest.mark.asyncio
async def test_stream_uses_direct_target_without_scanner(monkeypatch):
    target = "edge-sw.lab"
    created = []
    printed = []

    def make_device(*args, **kwargs):
        device = FakeDevice(*args, **kwargs)
        created.append(device)
        return device

    def unexpected_scanner(*args, **kwargs):
        pytest.fail("direct --target should not construct a Scanner")

    monkeypatch.setattr(application, "Device", make_device)
    monkeypatch.setattr(application, "Scanner", unexpected_scanner)
    monkeypatch.setattr(application.rich, "print", printed.append)

    settings = make_settings(targets=[target], scan_targets=[])
    await application.stream_command(
        settings, ("show", "logging"), watch=False, rate=10
    )

    assert len(created) == 1
    assert created[0].target == target
    assert created[0].commands == ["show logging"]
    assert printed == [f"[dim]{target}[/dim] streamed output"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("targets", "scan_targets", "message"),
    [
        ([], [], "Provide a --target host or a --scan range"),
    ],
)
async def test_dispatch_rejects_missing_targets(targets, scan_targets, message):
    async def body(device, prefix):
        pass

    settings = make_settings(targets=targets, scan_targets=scan_targets)

    with pytest.raises(TargetConfigurationError, match=message):
        await application._dispatch(settings, body)
