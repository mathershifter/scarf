import pytest

from scarf.device import Device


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
