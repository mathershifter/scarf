import asyncio
import socket
import time
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from ipaddress import (
    IPv4Address,
    IPv4Network,
    IPv6Address,
    IPv6Network,
    ip_network,
)

import asyncssh

from scarf.config import DeviceConnectionOptions, ProbeConnectionOptions
from scarf.device import (
    _EMPTY_KNOWN_HOSTS,
    AuthHandler,
    Device,
    HostKeyClient,
    KnownHosts,
)

AnyIPNetwork = IPv4Network | IPv6Network
AnyIPAddress = IPv4Address | IPv6Address
AnyHostAddress = AnyIPAddress | AnyIPNetwork | str


@dataclass(frozen=True)
class Network:
    netaddr: AnyIPNetwork
    hostname: str | None = None

    @classmethod
    def from_address(cls, addr: AnyHostAddress) -> "Network":
        hostname: str | None = None
        if isinstance(addr, (IPv4Network, IPv6Network)):
            network = addr
        elif isinstance(addr, (IPv4Address, IPv6Address)):
            network = ip_network(addr, strict=False)
        elif isinstance(addr, str):
            try:
                network = ip_network(addr, strict=False)
            except ValueError:
                hostname = addr
                resolved = socket.getaddrinfo(str(addr), None, socket.AF_INET)
                network = ip_network(resolved[0][4][0], strict=False)
        else:
            raise TypeError(f"Unsupported target type: {type(addr).__name__}")

        return cls(netaddr=network, hostname=hostname)


@dataclass(frozen=True)
class HostRange:
    version: int
    first: int
    last: int

    @property
    def count(self) -> int:
        return self.last - self.first + 1


@dataclass(frozen=True)
class Networks:
    root: list[HostRange]

    @classmethod
    def from_addresses(cls, addrs: Iterable[AnyHostAddress]) -> "Networks":
        networks = [Network.from_address(addr).netaddr for addr in addrs]
        # Convert each input network to the exact inclusive range returned by
        # its ``hosts()`` iterator before merging. Merging CIDRs first can
        # change boundary-address behavior for /31, /32, /127, and /128.
        intervals: dict[int, list[tuple[int, int]]] = {4: [], 6: []}
        for network in networks:
            first = int(network.network_address)
            last = int(network.broadcast_address)
            if isinstance(network, IPv4Network) and network.prefixlen < 31:
                first += 1
                last -= 1
            elif isinstance(network, IPv6Network) and network.prefixlen < 127:
                first += 1
            intervals[network.version].append((first, last))

        # Merge overlapping or adjacent host intervals to deduplicate targets
        # without materializing individual addresses.
        merged: list[HostRange] = []
        for version in (4, 6):
            ranges = sorted(intervals[version])
            family_ranges: list[HostRange] = []
            for first, last in ranges:
                if family_ranges and first <= family_ranges[-1].last + 1:
                    previous = family_ranges[-1]
                    family_ranges[-1] = HostRange(
                        version, previous.first, max(previous.last, last)
                    )
                else:
                    family_ranges.append(HostRange(version, first, last))
            merged.extend(family_ranges)

        return cls(root=merged)

    @property
    def host_count(self) -> int:
        return sum(host_range.count for host_range in self.root)


@dataclass(frozen=True)
class ProbeResult:
    endpoint: AnyIPAddress
    reachable: bool
    fingerprint: str | None


async def _check_ssh(
    ip: AnyIPAddress, timeout: float = 10.0, port: int = 22
) -> ProbeResult:
    """Probe one endpoint and record its SSH host-key identity."""
    client = HostKeyClient()
    conn: asyncssh.SSHClientConnection | None = None
    try:
        conn = await asyncio.wait_for(
            asyncssh.connect(
                str(ip),
                port=port,
                # An empty known-hosts data string lets the callback capture
                # the key without consulting known-hosts files.
                known_hosts=_EMPTY_KNOWN_HOSTS,
                client_factory=lambda: client,
            ),
            timeout=timeout,
        )
        key = conn.get_server_host_key()
        fingerprint = client.fingerprint
        if key is not None:
            fingerprint = key.get_fingerprint()
        return ProbeResult(ip, True, fingerprint)
    except asyncssh.PermissionDenied:
        # Authentication failure occurs after the SSH server has completed
        # key exchange. It still means the endpoint is reachable.
        return ProbeResult(ip, True, client.fingerprint)
    except (OSError, asyncssh.Error, TimeoutError, EOFError):
        # A bad endpoint, timeout, or SSH negotiation error only fails this
        # host. The caller can continue the current pass.
        return ProbeResult(ip, False, None)
    finally:
        if conn is not None:
            conn.close()
            with suppress(asyncssh.Error, OSError, TimeoutError, EOFError):
                await asyncio.wait_for(conn.wait_closed(), timeout=1.0)


class SentinelDevice(Device):
    """Presence-loss event yielded by a watch scan."""

    def __init__(self, target: str, identity: str | None = None):
        super().__init__(target, auth=None, identity=identity)


class Scanner:
    """Probe targets and yield devices identified by their SSH host keys.

    Set ``allow_ip_reuse`` to verify a connection against known hosts rather
    than requiring the key observed during its preceding probe.
    """

    def __init__(
        self,
        networks: Iterable[AnyHostAddress],
        auth: AuthHandler | tuple[str, str] | None,
        *,
        concurrency: int = 100,
        timeout: float = 10.0,
        max_hosts: int = 65_536,
        known_hosts: KnownHosts = (),
        allow_ip_reuse: bool = False,
        connection_options: Callable[[str], DeviceConnectionOptions] | None = None,
        probe_options: Callable[[str], ProbeConnectionOptions] | None = None,
    ):
        self._netaddrs = Networks.from_addresses(networks)
        self._auth = auth
        self._concurrency = max(1, concurrency)
        self._timeout = timeout
        self._known_hosts = known_hosts
        self._allow_ip_reuse = allow_ip_reuse
        self._connection_options = connection_options
        self._probe_options = probe_options
        if max_hosts < 1:
            raise ValueError("max_hosts must be a positive integer")
        if self._netaddrs.host_count > max_hosts:
            raise ValueError(
                f"Target ranges contain {self._netaddrs.host_count:,} hosts, exceeding "
                f"the limit of {max_hosts:,}. Narrow the target ranges or increase "
                "--max-hosts."
            )

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def _hosts(self) -> AsyncIterator[AnyIPAddress]:
        for host_range in self._netaddrs.root:
            address_type = IPv4Address if host_range.version == 4 else IPv6Address
            for address in range(host_range.first, host_range.last + 1):
                yield address_type(address)

    async def _probes(self) -> AsyncIterator[ProbeResult]:
        """Probe hosts in fixed-size batches to cap per-pass memory use."""
        hosts = self._hosts()
        while True:
            batch: list[tuple[AnyIPAddress, ProbeConnectionOptions]] = []
            for _ in range(self._concurrency):
                try:
                    host = await anext(hosts)
                except StopAsyncIteration:
                    break
                if self._probe_options is not None:
                    options = self._probe_options(str(host))
                elif self._connection_options is not None:
                    connection = self._connection_options(str(host))
                    options = ProbeConnectionOptions(
                        port=connection.port,
                        timeout=connection.timeout,
                    )
                else:
                    options = ProbeConnectionOptions(
                        port=22,
                        timeout=self._timeout,
                    )
                batch.append((host, options))
            if not batch:
                return

            results = await asyncio.gather(
                *(
                    _check_ssh(host, timeout=options.timeout, port=options.port)
                    for host, options in batch
                )
            )
            for result in results:
                yield result

    def _device_for(self, result: ProbeResult) -> Device:
        options = (
            self._connection_options(str(result.endpoint))
            if self._connection_options is not None
            else DeviceConnectionOptions(
                auth=self._auth,
                port=22,
                timeout=self._timeout,
                known_hosts=self._known_hosts,
                allow_ip_reuse=self._allow_ip_reuse,
            )
        )
        return Device(
            str(result.endpoint),
            auth=options.auth,
            identity=result.fingerprint,
            known_hosts=options.known_hosts,
            verify_identity=not options.allow_ip_reuse,
            port=options.port,
            timeout=options.timeout,
        )

    async def scan_once(self) -> AsyncIterator[Device]:
        """Yield SSH-reachable endpoints from one bounded-memory pass."""
        for_probe = self._probes()
        async for result in for_probe:
            if result.reachable:
                yield self._device_for(result)

    async def scan(
        self, rate: float = 10, count: int | None = None
    ) -> AsyncIterator[Device]:
        """Watch targets indefinitely, yielding new identities and lost endpoints.

        ``count`` limits the number of complete passes. Each endpoint is tracked
        separately for presence, while the SSH host-key fingerprint is carried
        as the device identity. Reusing an address with a different key yields
        a new device.
        """
        presence: dict[str, str | None] = {}
        failures: dict[str, int] = {}
        iterations = 0

        while count is None or iterations < count:
            started = time.monotonic()
            async for result in self._probes():
                endpoint = str(result.endpoint)
                if result.reachable:
                    previous = presence.get(endpoint)
                    if endpoint not in presence:
                        presence[endpoint] = result.fingerprint
                        yield self._device_for(result)
                    elif previous != result.fingerprint:
                        # The old endpoint identity disappeared and the new
                        # SSH key identifies a different device at this IP.
                        yield SentinelDevice(endpoint, previous)
                        presence[endpoint] = result.fingerprint
                        yield self._device_for(result)
                    failures.pop(endpoint, None)
                elif endpoint in presence:
                    failures[endpoint] = failures.get(endpoint, 0) + 1
                    if failures[endpoint] >= 3:
                        identity = presence.pop(endpoint)
                        failures.pop(endpoint, None)
                        yield SentinelDevice(endpoint, identity)

            iterations += 1
            sleep_time = rate - (time.monotonic() - started)
            if sleep_time > 0 and (count is None or iterations < count):
                await asyncio.sleep(sleep_time)
