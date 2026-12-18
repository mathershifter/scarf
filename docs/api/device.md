# Device API

`Device` is an asynchronous SSH connection for running commands. It is
exported from the package root:

```python
import asyncio

from scarf import Device


async def read_version():
    async with Device("switch-a.example.com", auth=("admin", "secret")) as device:
        result = await device.run("show version")
        if result.exit_status != 0:
            raise RuntimeError(result.stderr)
        return result.stdout


asyncio.run(read_version())
```

The async context manager connects on entry and closes the SSH connection on
exit. `auth` may be omitted to use AsyncSSH's default username and
authentication methods, or supplied as an `(username, password)` tuple.
Direct connections use AsyncSSH's configured known-hosts file by default.
Pass `known_hosts=None` to disable host-key validation or provide a custom
known-hosts path.

## Scanner-backed connections

Use `Scanner` when you want to discover endpoints rather than connect to a
known host. It yields unconnected `Device` objects with the host-key
fingerprint observed during probing:

```python
import asyncio

from scarf.scanner import Scanner


async def scan_versions():
    scanner = Scanner(["192.0.2.0/24"], auth=("admin", "secret"))
    async for device in scanner.scan_once():
        async with device:
            result = await device.run("show version")
            print(device.target, result.stdout)


asyncio.run(scan_versions())
```

By default, `Device` verifies a scanner-supplied fingerprint before
authentication. `Scanner(allow_ip_reuse=True)` uses known-hosts validation
instead, allowing a different trusted device to appear at a reused address.

## Command results and streaming

`Device.run(command)` returns a `Result` containing target, optional SSH
identity, command, exit status, stdout, and stderr. The result exposes
`to_json`. Call `result.parse(platform=...)` to return a `ParsedResult` with
TextFSM records; use `to_parsed_dict` or `to_parsed_json` for parsed output.

`Device.stream(command)` is an async iterator of output lines and raises
`StreamError` if the command exits non-zero. `send_command()` is a convenience
that returns stdout and raises `RunError` on non-zero status.
