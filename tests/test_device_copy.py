import asyncio

import pytest

import scarf.device as device_module
from scarf.device import CopyError, CopyFailure, CopyProgress, Device


def connected_device():
    device = Device("192.0.2.10")
    device._conn = object() # type: ignore
    return device


@pytest.mark.asyncio
async def test_copy_forwards_options_and_reports_progress(monkeypatch):
    device = connected_device()
    received = {}

    async def fake_scp(src, dest, **kwargs):
        received.update(src=src, dest=dest, **kwargs)
        kwargs["progress_handler"]("local.txt", "remote.txt", 4, 12)

    monkeypatch.setattr(device_module.asyncssh, "scp", fake_scp)

    events = [
        event
        async for event in device.copy(
            "local.txt",
            "remote.txt",
            preserve=True,
            recurse=True,
            check_names=False,
        )
    ]

    assert received["src"] == "local.txt"
    assert received["dest"] == (device.conn, "remote.txt")
    assert received["preserve"] is True
    assert received["recurse"] is True
    assert received["check_names"] is False
    assert callable(received["progress_handler"])
    assert callable(received["error_handler"])
    assert events == [CopyProgress("local.txt", "remote.txt", 4, 12)]


@pytest.mark.asyncio
async def test_copy_coalesces_burst_of_progress_callbacks(monkeypatch):
    device = connected_device()

    async def fake_scp(src, dest, **kwargs):
        for copied in (1, 4, 9):
            kwargs["progress_handler"]("local.txt", "remote.txt", copied, 10)

    monkeypatch.setattr(device_module.asyncssh, "scp", fake_scp)

    events = [event async for event in device.copy("local.txt", "remote.txt")]

    assert events == [CopyProgress("local.txt", "remote.txt", 9, 10)]


@pytest.mark.asyncio
async def test_copy_yields_callback_failures(monkeypatch):
    device = connected_device()
    failure = OSError("permission denied")

    async def fake_scp(src, dest, **kwargs):
        kwargs["error_handler"](failure)

    monkeypatch.setattr(device_module.asyncssh, "scp", fake_scp)

    events = [event async for event in device.copy("local.txt", "remote.txt")]

    assert events == [CopyFailure(failure)]


@pytest.mark.asyncio
async def test_copy_retains_multiple_callback_failures_in_order(monkeypatch):
    device = connected_device()
    failures = [
        OSError("first failure"),
        OSError("second failure"),
        OSError("third failure"),
    ]

    async def fake_scp(src, dest, **kwargs):
        for failure in failures:
            kwargs["error_handler"](failure)

    monkeypatch.setattr(device_module.asyncssh, "scp", fake_scp)

    events = [event async for event in device.copy("local.txt", "remote.txt")]

    assert events == [CopyFailure(failure) for failure in failures]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        OSError("local file error"),
        device_module.asyncssh.Error(1, "SCP protocol error"),
    ],
)
async def test_copy_wraps_transfer_errors(monkeypatch, error):
    device = connected_device()

    async def fake_scp(src, dest, **kwargs):
        raise error

    monkeypatch.setattr(device_module.asyncssh, "scp", fake_scp)

    with pytest.raises(CopyError) as raised:
        _ = [event async for event in device.copy("local.txt", "remote.txt")]

    assert raised.value.__cause__ is error


@pytest.mark.asyncio
async def test_copy_cancels_transfer_when_iterator_is_closed(monkeypatch):
    device = connected_device()
    cancelled = asyncio.Event()

    async def fake_scp(src, dest, **kwargs):
        kwargs["progress_handler"]("local.txt", "remote.txt", 0, 1)
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr(device_module.asyncssh, "scp", fake_scp)

    events = device.copy("local.txt", "remote.txt")
    progress = await anext(events)
    assert progress == CopyProgress("local.txt", "remote.txt", 0, 1)

    await events.aclose()

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_copy_quiet_keeps_latest_progress_and_all_file_failures(monkeypatch):
    device = connected_device()
    first_progress = CopyProgress("a.txt", "remote/a.txt", 1, 10)
    latest_progress = CopyProgress("b.txt", "remote/b.txt", 8, 10)
    first_failure = CopyFailure(OSError("first file failed"))
    second_failure = CopyFailure(OSError("second file failed"))

    async def fake_copy(src, dest, preserve, recurse, check_names):
        yield first_progress
        yield first_failure
        yield latest_progress
        yield second_failure

    monkeypatch.setattr(device, "copy", fake_copy)

    progress, failures = await device.copy_quiet(["a.txt", "b.txt"], "remote/")

    assert progress == latest_progress
    assert failures == [first_failure, second_failure]


@pytest.mark.asyncio
async def test_copy_quiet_converts_transfer_copy_error_to_failure(monkeypatch):
    device = connected_device()
    progress = CopyProgress("a.txt", "remote/a.txt", 5, 10)
    transfer_error = CopyError(OSError("connection lost"))

    async def fake_copy(src, dest, preserve, recurse, check_names):
        yield progress
        raise transfer_error

    monkeypatch.setattr(device, "copy", fake_copy)

    latest_progress, failures = await device.copy_quiet("a.txt", "remote/a.txt")

    assert latest_progress == progress
    assert failures == [CopyFailure(transfer_error)]
