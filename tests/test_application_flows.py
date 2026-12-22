import asyncio

import pytest

from scarf import application
from scarf.result import ParsedResult, Result
from scarf.scanner import SentinelDevice
from scarf.settings import Settings


def make_settings(*, targets=(), scan_targets=("192.0.2.0/24",)):
    return Settings(SCARF_TARGETS=targets, SCARF_SCAN=scan_targets)


class FakeDevice:
    def __init__(self, target, identity=None):
        self.target = target
        self.identity = identity
        self.closed = False

    async def connect(self):
        pass

    async def close(self):
        self.closed = True

    async def run(self, command):
        return Result(
            target=self.target,
            identity=self.identity,
            command=command,
            exit_status=0,
            stdout="raw output",
            stderr="",
        )

    async def stream(self, command):
        yield "unused"


@pytest.mark.asyncio
async def test_show_info_prints_discovered_fingerprint_or_fallback(monkeypatch):
    devices = [FakeDevice("192.0.2.10"), FakeDevice("192.0.2.11", "SHA256:key")]
    printed = []

    class FakeScanner:
        def __init__(self, *args, **kwargs):
            pass

        async def scan_once(self):
            for device in devices:
                yield device

    monkeypatch.setattr(application, "Scanner", FakeScanner)
    monkeypatch.setattr(application.rich, "print", printed.append)

    await application.show_info(make_settings())

    assert printed == [
        "192.0.2.10\tunknown fingerprint",
        "192.0.2.11\tSHA256:key",
    ]


@pytest.mark.asyncio
async def test_scan_targets_prints_found_and_lost_events(monkeypatch):
    devices = [FakeDevice("192.0.2.10", "SHA256:key"), SentinelDevice("192.0.2.11")]
    messages = []

    class FakeScanner:
        def __init__(self, *args, **kwargs):
            pass

        async def scan_once(self):
            for device in devices:
                yield device

    monkeypatch.setattr(application, "Scanner", FakeScanner)
    monkeypatch.setattr(application.console, "log", messages.append)

    await application.scan_targets(make_settings(), rate=0, watch=False)

    assert any("Found 192.0.2.10 (SHA256:key)" in message for message in messages)
    assert any("Lost 192.0.2.11" in message for message in messages)


@pytest.mark.asyncio
async def test_run_parses_and_prints_result(monkeypatch):
    parsed = ParsedResult(
        target="edge-sw.lab",
        identity="SHA256:key",
        command="show version",
        exit_status=0,
        stdout="raw output",
        stderr="",
        platform="cisco_ios",
        results=[{"version": "1.0"}],
    )
    printed = []

    def parse_result(self, *, platform, template_dir=None):
        assert platform == "cisco_ios"
        assert template_dir is None
        return parsed

    async def devices(settings):
        yield FakeDevice("edge-sw.lab", "SHA256:key")

    class FakeScanner:
        def __init__(self, *args, **kwargs):
            pass

        async def scan_once(self):
            async for device in devices(None):
                yield device

    monkeypatch.setattr(application, "Scanner", FakeScanner)
    monkeypatch.setattr(Result, "parse", parse_result)
    monkeypatch.setattr(application.rich, "print_json", printed.append)

    await application.run_command(
        make_settings(),
        ("show", "version"),
        watch=False,
        rate=10,
        parse_output=True,
        platform="cisco_ios",
        template_dir=None,
    )

    assert printed == [parsed.to_parsed_json]


@pytest.mark.asyncio
async def test_run_logs_parse_failure_and_rejects_invalid_option_pairs(monkeypatch):
    messages = []

    class ParseFailureDevice(FakeDevice):
        async def run(self, command):
            return Result(
                target=self.target,
                identity=self.identity,
                command=command,
                exit_status=0,
                stdout="raw output",
                stderr="",
            )

    async def devices(settings):
        yield ParseFailureDevice("edge-sw.lab", "SHA256:key")

    class FakeScanner:
        def __init__(self, *args, **kwargs):
            pass

        async def scan_once(self):
            async for device in devices(None):
                yield device

    def fail_parse(self, *, platform, template_dir=None):
        raise RuntimeError("invalid template index")

    monkeypatch.setattr(application, "Scanner", FakeScanner)
    monkeypatch.setattr(Result, "parse", fail_parse)
    monkeypatch.setattr(application.console, "log", messages.append)

    await application.run_command(
        make_settings(),
        ("show", "version"),
        watch=False,
        rate=10,
        parse_output=True,
        platform="cisco_ios",
        template_dir=None,
    )

    assert any("Could not parse" in message for message in messages)

    with pytest.raises(application.CommandUsageError, match="--platform is required"):
        await application.run_command(
            make_settings(),
            ("show", "version"),
            watch=False,
            rate=10,
            parse_output=True,
            platform=None,
            template_dir=None,
        )

    with pytest.raises(application.CommandUsageError, match="require --parse"):
        await application.run_command(
            make_settings(),
            ("show", "version"),
            watch=False,
            rate=10,
            parse_output=False,
            platform="cisco_ios",
            template_dir=None,
        )


@pytest.mark.asyncio
async def test_dispatch_cancels_active_device_when_scanner_reports_loss(monkeypatch):
    started = asyncio.Event()
    device = FakeDevice("192.0.2.10", "SHA256:key")
    messages = []

    class FakeScanner:
        def __init__(self, *args, **kwargs):
            pass

        async def scan_once(self):
            yield device
            await started.wait()
            yield SentinelDevice(device.target, device.identity)

    async def body(candidate, prefix):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(application, "Scanner", FakeScanner)
    monkeypatch.setattr(application.console, "log", messages.append)

    discovered = await application._dispatch(make_settings(), body)

    assert discovered == 1
    assert device.closed
    assert any("Lost 192.0.2.10" in message for message in messages)


@pytest.mark.asyncio
async def test_dispatch_cleans_up_workers_when_scanner_raises(monkeypatch):
    started = asyncio.Event()
    device = FakeDevice("192.0.2.10")

    class FakeScanner:
        def __init__(self, *args, **kwargs):
            pass

        async def scan_once(self):
            yield device
            await started.wait()
            raise RuntimeError("scan failed")

    async def body(candidate, prefix):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(application, "Scanner", FakeScanner)

    with pytest.raises(RuntimeError, match="scan failed"):
        await application._dispatch(make_settings(), body)

    assert device.closed
