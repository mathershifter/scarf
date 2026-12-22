# Scanner API

`Scanner` probes IP addresses and networks for SSH endpoints, records their
host-key fingerprints, and yields unconnected `Device` objects. It is available
from `scarf.scanner`.

## One-pass scans

```python
import asyncio

from scarf.scanner import Scanner


async def scan_versions():
    scanner = Scanner(["192.0.2.0/24"], auth=("admin", "secret"))
    async for device in scanner.scan_once():
        async with device:
            result = await device.run("show version")
            print(device.target, device.identity, result.stdout)


asyncio.run(scan_versions())
```

`scan_once()` yields each reachable endpoint once. Returned devices are not
connected; use `async with device` or call `connect()` before running a command.
The scanner pins the fingerprint observed during probing when the device later
connects, unless `allow_ip_reuse=True`.

## Watch scans

```python
import asyncio

from scarf.scanner import Scanner, SentinelDevice


async def watch_devices():
    scanner = Scanner(["192.0.2.0/24"], auth=("admin", "secret"))
    async for event in scanner.scan(rate=5):
        if isinstance(event, SentinelDevice):
            print("Lost", event.target, event.identity)
        else:
            print("Found", event.target, event.identity)


asyncio.run(watch_devices())
```

`scan(rate=10, count=None)` watches continuously by default. `rate` is the
minimum interval between the start of probe passes; a slow pass makes the
actual interval longer. `count` limits the number of complete passes for API
callers. `scan()` yields a device when an endpoint first appears, a
`SentinelDevice` when it disappears or changes identity, and a new device after
an identity change.

An endpoint is marked lost after three consecutive failed probe rounds. A
successful probe resets its failure count. Reusing an IP with a different
fingerprint yields a loss event for the previous identity followed by a new
device event.

## Constructor options

```python
scanner = Scanner(
    ["192.0.2.0/24"],
    auth=("admin", "secret"),
    concurrency=100,
    timeout=10.0,
    max_hosts=65_536,
    known_hosts=(),
    allow_ip_reuse=False,
)
```

- `networks` accepts IPv4 or IPv6 addresses and CIDR networks. Hostnames are
  also accepted by Python API callers; Scarf resolves the first IPv4 address.
- `auth` accepts an `(username, password)` tuple, an `AuthHandler`, or `None`.
- `concurrency` is the maximum number of simultaneous probes.
- `timeout` is the SSH probe timeout in seconds.
- `max_hosts` limits the number of unique addresses after overlapping ranges
  are deduplicated. The default is 65,536.
- `known_hosts` is passed to devices created by the scanner. When
  `allow_ip_reuse=True`, its default delegates to AsyncSSH's configured
  known-hosts source instead of pinning the probe fingerprint.
- `allow_ip_reuse=True` validates a connection against `known_hosts` instead
  of pinning the fingerprint seen during probing. Pass `known_hosts=None` to
  disable host-key validation.

The scanner sends probe connections to port 22. A server that completes key
exchange but rejects authentication is still considered reachable. See the
[Device API](device.md) for connection and command usage.
