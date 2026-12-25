from types import SimpleNamespace

import pytest

from scarf import device as device_module
from scarf.device import (
    AuthenticationFailure,
    Device,
    DeviceIdentityChanged,
    PasswordAttemptCache,
    PasswordListHandler,
    RunError,
    SessionError,
    StreamError,
)
from scarf.result import Result


class FakeHostKey:
    def __init__(self, fingerprint: str):
        self.fingerprint = fingerprint

    def get_fingerprint(self) -> str:
        return self.fingerprint


class FakeConnection:
    def __init__(self):
        self.closed = False

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        pass


@pytest.mark.asyncio
async def test_password_list_tries_in_order_and_caches_then_replaces_successful_index(
    monkeypatch,
):
    cache = PasswordAttemptCache()
    passwords = ("first", "second", "third")
    handler = PasswordListHandler("admin", passwords, "switch-a", cache)
    attempts = []
    accepted_password = "second"
    connection = FakeConnection()

    async def fake_connect(_target, **kwargs):
        attempts.append(kwargs["password"])
        assert kwargs["preferred_auth"] == ["password"]
        if kwargs["password"] != accepted_password:
            raise device_module.asyncssh.PermissionDenied("authentication failed")
        return connection

    monkeypatch.setattr("scarf.device.asyncssh.connect", fake_connect)

    await Device("switch-a", auth=handler).connect()
    assert attempts == ["first", "second"]
    assert cache.preferred_index("switch-a", passwords) == 1

    attempts.clear()
    await Device("switch-a", auth=handler).connect()
    assert attempts == ["second"]

    attempts.clear()
    accepted_password = "first"
    await Device("switch-a", auth=handler).connect()
    assert attempts == ["second", "first"]
    assert cache.preferred_index("switch-a", passwords) == 0


@pytest.mark.asyncio
async def test_password_list_raises_after_all_failures_and_resets_cache(monkeypatch):
    cache = PasswordAttemptCache()
    passwords = ("first", "second")
    cache.remember("switch-a", passwords, 1)
    handler = PasswordListHandler("admin", passwords, "switch-a", cache)
    attempts = []

    async def fake_connect(_target, **kwargs):
        attempts.append(kwargs["password"])
        raise device_module.asyncssh.PermissionDenied("authentication failed")

    monkeypatch.setattr("scarf.device.asyncssh.connect", fake_connect)

    with pytest.raises(AuthenticationFailure, match="switch-a"):
        await Device("switch-a", auth=handler).connect()

    assert attempts == ["second", "first"]
    assert cache.preferred_index("switch-a", passwords) is None


@pytest.mark.asyncio
async def test_single_password_authentication_failure_is_normalized(monkeypatch):
    async def fail_authentication(_target, **_kwargs):
        raise device_module.asyncssh.PermissionDenied("authentication failed")

    monkeypatch.setattr("scarf.device.asyncssh.connect", fail_authentication)

    with pytest.raises(AuthenticationFailure, match="SSH authentication failed"):
        await Device("switch-a", auth=("admin", "secret")).connect()


@pytest.mark.asyncio
async def test_direct_connection_does_not_record_fingerprint(monkeypatch):
    connection = FakeConnection()

    async def fake_connect(target, **kwargs):
        assert kwargs["known_hosts"] == ()
        assert kwargs["client_factory"] is None
        return connection

    monkeypatch.setattr("scarf.device.asyncssh.connect", fake_connect)
    device = Device("192.0.2.10", auth=("admin", "secret"))

    await device.connect()

    assert device.identity is None
    assert device.conn is connection
    await device.close()
    assert connection.closed


@pytest.mark.asyncio
async def test_connection_uses_configured_port(monkeypatch):
    connection = FakeConnection()

    async def fake_connect(target, **kwargs):
        assert target == "switch-a.lab"
        assert kwargs["port"] == 2222
        return connection

    monkeypatch.setattr("scarf.device.asyncssh.connect", fake_connect)
    device = Device("switch-a.lab", port=2222)

    await device.connect()

    await device.close()


@pytest.mark.asyncio
async def test_connection_verifies_supplied_fingerprint(monkeypatch):
    fingerprint = "SHA256:host-key"
    connection = FakeConnection()

    async def fake_connect(target, **kwargs):
        assert kwargs["known_hosts"] == b"\n"
        client = kwargs["client_factory"]()
        assert client.validate_host_public_key(
            target, target, 22, FakeHostKey(fingerprint)
        )
        return connection

    monkeypatch.setattr("scarf.device.asyncssh.connect", fake_connect)
    device = Device("192.0.2.10", identity=fingerprint)

    await device.connect()

    assert device.identity == fingerprint
    await device.close()


@pytest.mark.asyncio
async def test_connection_rejects_mismatched_fingerprint(monkeypatch):
    async def fake_connect(target, **kwargs):
        assert kwargs["known_hosts"] == b"\n"
        client = kwargs["client_factory"]()
        assert not client.validate_host_public_key(
            target, target, 22, FakeHostKey("SHA256:unexpected")
        )
        raise RuntimeError("host key rejected")

    monkeypatch.setattr("scarf.device.asyncssh.connect", fake_connect)
    device = Device("192.0.2.10", identity="SHA256:expected")

    with pytest.raises(RuntimeError, match="host key rejected"):
        await device.connect()

    assert device.identity == "SHA256:expected"


@pytest.mark.asyncio
async def test_known_hosts_none_disables_host_key_verification(monkeypatch):
    connection = FakeConnection()

    async def fake_connect(target, **kwargs):
        assert kwargs["known_hosts"] is None
        assert kwargs["client_factory"] is None
        return connection

    monkeypatch.setattr("scarf.device.asyncssh.connect", fake_connect)
    device = Device("192.0.2.10", known_hosts=None)

    await device.connect()

    assert device.identity is None
    await device.close()


@pytest.mark.asyncio
async def test_send_command_decodes_byte_stderr(monkeypatch):
    device = Device("192.0.2.10")

    async def failed_run(command: str) -> Result:
        return Result(
            target=device.target,
            identity=None,
            command=command,
            exit_status=1,
            stdout="",
            stderr=b"permission denied",
        )

    monkeypatch.setattr(device, "run", failed_run)

    with pytest.raises(RunError, match="permission denied"):
        await device.send_command("show version")


@pytest.mark.asyncio
async def test_connect_closes_connection_when_identity_does_not_match(monkeypatch):
    connection = FakeConnection()

    class UnexpectedKey(FakeHostKey):
        pass

    async def fake_connect(target, **kwargs):
        client = kwargs["client_factory"]()
        assert not client.validate_host_public_key(
            target, target, 22, UnexpectedKey("SHA256:unexpected")
        )
        return connection

    monkeypatch.setattr("scarf.device.asyncssh.connect", fake_connect)
    device = Device("192.0.2.10", identity="SHA256:expected")

    with pytest.raises(DeviceIdentityChanged, match="does not match"):
        await device.connect()

    assert device._conn is None
    assert connection.closed


@pytest.mark.asyncio
async def test_context_restores_workspace_and_prefixed_command():
    device = Device("192.0.2.10", context="/var/tmp/device workspace")

    assert (
        device._prefixed("show version")
        == "cd '/var/tmp/device workspace' && show version"
    )
    async with device.context("/tmp/alternate"):
        assert device._prefixed("pwd") == "cd /tmp/alternate && pwd"
    assert device._prefixed("pwd") == "cd '/var/tmp/device workspace' && pwd"


@pytest.mark.asyncio
async def test_run_decodes_streams_and_raises_for_closed_session():
    class CommandConnection:
        async def run(self, command):
            assert command == "cd /srv && show version"
            return SimpleNamespace(
                stdout=b"version output\n",
                stderr=b"",
                exit_status=0,
            )

    device = Device("192.0.2.10", context="/srv")
    device._conn = CommandConnection()

    result = await device.run("show version")

    assert result.command == "show version"
    assert result.stdout == "version output\n"
    assert result.stderr == ""

    class ClosedConnection:
        async def run(self, command):
            return SimpleNamespace(stdout=None, stderr=None, exit_status=None)

    device._conn = ClosedConnection()
    with pytest.raises(SessionError, match="connection closed"):
        await device.run("show version")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exit_status", "expected_error"),
    [(0, None), (1, StreamError)],
)
async def test_stream_decodes_lines_and_reports_failed_process(
    exit_status, expected_error
):
    class FakeProcess:
        stdout = _async_lines([b"first\n", "second\n"])

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def wait(self):
            return SimpleNamespace(exit_status=exit_status, stderr=b"permission denied")

    class ProcessConnection:
        def create_process(self, command):
            assert command == "cd /srv && tail -f log"
            return FakeProcess()

    device = Device("192.0.2.10", context="/srv")
    device._conn = ProcessConnection()

    if expected_error is None:
        assert [line async for line in device.stream("tail -f log")] == [
            "first",
            "second",
        ]
    else:
        with pytest.raises(expected_error, match="permission denied"):
            _ = [line async for line in device.stream("tail -f log")]


async def _async_lines(lines):
    for line in lines:
        yield line


@pytest.mark.asyncio
async def test_stream_command_uses_device_context():
    device = Device("192.0.2.10")
    received = []

    async def stream(command):
        received.append(command)
        yield "output"

    device._context = "/srv"
    device.stream = stream

    assert [line async for line in device.stream_command("tail log")] == ["output"]
    assert received == ["tail log"]
