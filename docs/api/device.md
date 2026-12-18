# Device API

`Device` is an async SSH connection that can run or stream commands. It is
available from the package root:

```python
from scarf import Device


async def collect():
    async with Device("switch-a.example.com", auth=("admin", "secret")) as device:
        result = await device.run("show version")
        if result.exit_status:
            raise RuntimeError(result.stderr)
        return result.stdout
```

The async context manager opens the connection and closes it when the block
exits. `auth` may be omitted to use AsyncSSH's default username and
authentication methods. Direct connections check AsyncSSH's configured
known-hosts file by default; use `known_hosts=None` to disable checking or pass
a custom known-hosts path.

## Discovery-backed connections

For subnet discovery, `Scanner` yields `Device` objects with the fingerprint
seen during probing. The fingerprint is checked during connection by default.
The CLI's `--allow-ip-reuse` and the scanner's `allow_ip_reuse=True` option use
known-hosts validation instead, which permits a different trusted key at a
reused IP address.

```python
from scarf.scanner import Scanner


async def scan_and_run():
    scanner = Scanner(["192.0.2.0/24"], auth=("admin", "secret"))
    async for device in scanner.scan_once():
        async with device:
            result = await device.run("show version")
            print(device.target, result.stdout)
```

`Device.run(command)` returns a `Result` with target, optional identity,
command, exit status, stdout, and stderr. `result.parse(platform=...)` returns a
`ParsedResult`. `Device.stream(command)` is an async iterator of output lines
and raises `StreamError` for non-zero command exit status.
