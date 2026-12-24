import socket
from ipaddress import IPv4Address, IPv4Network
from typing import Any, cast

import asyncssh
import pytest

import scarf.scanner as scanner_module
from scarf.config import DeviceConnectionOptions
from scarf.device import PasswordHandler
from scarf.scanner import Network, Networks, ProbeResult, Scanner, SentinelDevice


def test_network_from_address_handles_ip_network_and_hostname(monkeypatch):
    resolved = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.8", 0))]
    monkeypatch.setattr(scanner_module.socket, "getaddrinfo", lambda *args: resolved)

    assert Network.from_address(IPv4Address("192.0.2.3")).netaddr == IPv4Network(
        "192.0.2.3/32"
    )
    assert Network.from_address("192.0.2.0/24").netaddr == IPv4Network("192.0.2.0/24")
    hostname = Network.from_address("switch.example.com")
    assert hostname.hostname == "switch.example.com"
    assert hostname.netaddr == IPv4Network("192.0.2.8/32")


def test_network_from_address_rejects_unsupported_address_type():
    with pytest.raises(TypeError, match="Unsupported target type: int"):
        Network.from_address(cast(Any, 123))


def test_networks_merges_host_ranges_and_preserves_boundary_semantics():
    networks = Networks.from_addresses(
        [
            "192.0.2.0/30",
            "192.0.2.3/32",
            "192.0.2.4/31",
            "2001:db8::/126",
            "2001:db8::4/127",
            "198.51.100.9/32",
            "2001:db8:1::1/128",
        ]
    )

    assert networks.host_count == 12
    assert [(item.version, item.count) for item in networks.root] == [
        (4, 5),
        (4, 1),
        (6, 5),
        (6, 1),
    ]


def test_scanner_enforces_max_hosts_limit():
    with pytest.raises(ValueError, match="Target ranges contain 2 hosts"):
        Scanner(["192.0.2.0/30"], auth=None, max_hosts=1)

    with pytest.raises(ValueError, match="max_hosts must be a positive integer"):
        Scanner(["192.0.2.10"], auth=None, max_hosts=0)


@pytest.mark.asyncio
async def test_check_ssh_records_key_and_closes_connection(monkeypatch):
    class FakeKey:
        def get_fingerprint(self):
            return "SHA256:server"

    class FakeConnection:
        closed = False

        def get_server_host_key(self):
            return FakeKey()

        def close(self):
            self.closed = True

        async def wait_closed(self):
            pass

    connection = FakeConnection()

    async def connect(target, **kwargs):
        assert target == "192.0.2.10"
        assert kwargs["known_hosts"] == b"\n"
        client = kwargs["client_factory"]()
        assert client.validate_host_public_key(target, target, 22, FakeKey())
        return connection

    monkeypatch.setattr(scanner_module.asyncssh, "connect", connect)
    result = await scanner_module._check_ssh(IPv4Address("192.0.2.10"))

    assert result == ProbeResult(IPv4Address("192.0.2.10"), True, "SHA256:server")
    assert connection.closed


@pytest.mark.asyncio
async def test_check_ssh_treats_authentication_failure_as_reachable(monkeypatch):
    class FakeKey:
        def get_fingerprint(self):
            return "SHA256:server"

    async def connect(target, **kwargs):
        client = kwargs["client_factory"]()
        client.validate_host_public_key(target, target, 22, FakeKey())
        raise asyncssh.PermissionDenied("authentication failed")

    monkeypatch.setattr(scanner_module.asyncssh, "connect", connect)
    result = await scanner_module._check_ssh(IPv4Address("192.0.2.10"))

    assert result == ProbeResult(IPv4Address("192.0.2.10"), True, "SHA256:server")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", [OSError("unreachable"), asyncssh.Error(1, "bad SSH")]
)
async def test_check_ssh_treats_connection_failures_as_unreachable(
    monkeypatch, failure
):
    async def connect(*args, **kwargs):
        raise failure

    monkeypatch.setattr(scanner_module.asyncssh, "connect", connect)
    result = await scanner_module._check_ssh(IPv4Address("192.0.2.10"))

    assert result == ProbeResult(IPv4Address("192.0.2.10"), False, None)


@pytest.mark.asyncio
async def test_probes_are_batched_and_scan_once_yields_reachable_hosts(monkeypatch):
    checked = []

    async def check_ssh(address, timeout, port):
        checked.append((str(address), timeout, port))
        return ProbeResult(address, str(address).endswith(".2"), "SHA256:host")

    monkeypatch.setattr(scanner_module, "_check_ssh", check_ssh)
    scanner = Scanner(["192.0.2.0/30"], auth=("admin", "secret"), concurrency=1)
    devices = [device async for device in scanner.scan_once()]

    assert [device.target for device in devices] == ["192.0.2.2"]
    assert devices[0].identity == "SHA256:host"
    assert checked == [("192.0.2.1", 10.0, 22), ("192.0.2.2", 10.0, 22)]


@pytest.mark.asyncio
async def test_scanner_uses_per_network_connection_options(monkeypatch):
    checked = []

    async def check_ssh(address, timeout, port):
        checked.append((str(address), timeout, port))
        return ProbeResult(address, True, "SHA256:host")

    monkeypatch.setattr(scanner_module, "_check_ssh", check_ssh)
    options = DeviceConnectionOptions(
        auth=("lab-user", "secret"),
        port=2202,
        timeout=3.5,
        known_hosts=(),
        allow_ip_reuse=False,
    )
    scanner = Scanner(
        ["192.0.2.10"],
        auth=None,
        connection_options=lambda target: options,
    )

    devices = [device async for device in scanner.scan_once()]

    assert checked == [("192.0.2.10", 3.5, 2202)]
    assert isinstance(devices[0]._auth, PasswordHandler)
    assert devices[0]._auth.username == "lab-user"
    assert devices[0]._port == 2202
    assert devices[0]._timeout == 3.5


@pytest.mark.asyncio
async def test_scan_yields_identity_changes_and_three_failure_loss_events(monkeypatch):
    endpoint = IPv4Address("192.0.2.10")
    passes = iter(
        [
            [ProbeResult(endpoint, True, "SHA256:first")],
            [ProbeResult(endpoint, True, "SHA256:first")],
            [ProbeResult(endpoint, True, "SHA256:second")],
            [ProbeResult(endpoint, False, None)],
            [ProbeResult(endpoint, False, None)],
            [ProbeResult(endpoint, False, None)],
        ]
    )

    async def probes():
        for result in next(passes):
            yield result

    scanner = Scanner(["192.0.2.10"], auth=None)
    monkeypatch.setattr(scanner, "_probes", probes)
    events = [event async for event in scanner.scan(rate=0, count=6)]

    assert [type(event) for event in events] == [
        scanner_module.Device,
        SentinelDevice,
        scanner_module.Device,
        SentinelDevice,
    ]
    assert [event.identity for event in events] == [
        "SHA256:first",
        "SHA256:first",
        "SHA256:second",
        "SHA256:second",
    ]


@pytest.mark.asyncio
async def test_scan_sleeps_between_passes(monkeypatch):
    passes = iter([[ProbeResult(IPv4Address("192.0.2.10"), False, None)]] * 2)
    slept = []

    async def fake_probes():
        for result in next(passes):
            yield result

    async def fake_sleep(delay):
        slept.append(delay)

    scanner = Scanner(["192.0.2.10"], auth=None)
    monkeypatch.setattr(scanner, "_probes", fake_probes)
    monkeypatch.setattr(scanner_module.asyncio, "sleep", fake_sleep)

    assert [item async for item in scanner.scan(rate=1, count=2)] == []
    assert len(slept) == 1
    assert 0 < slept[0] <= 1
