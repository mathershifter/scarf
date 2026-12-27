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
known-hosts path. `Device.connect()` raises `AuthenticationFailure` when the
SSH server rejects authentication; the Scarf CLI exits with status `255` for
these failures.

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
See the [Scanner API reference](scanner.md) for constructor options and watch
events.

## Command results and streaming

`Device.run(command)` returns a `Result` containing target, optional SSH
identity, command, exit status, stdout, and stderr. The result exposes
`to_json`. Call `result.parse(platform=...)` to return a `ParsedResult` with
TextFSM records; use `to_parsed_dict` or `to_parsed_json` for parsed output.
Pass `template_dir=Path(...)` or a sequence of paths to search custom NTC
template directories. To parse with a specific TextFSM file without an index,
pass its path as `template=Path(...)` instead. `template` and `template_dir`
cannot be used together.

Each custom directory must have a top-level `index` with the NTC header
`Template, Hostname, Platform, Command`. The `Template` field names a template
file in that directory. For example:

```text
templates/site/
├── index
└── arista_eos_show_version.textfsm
```

```csv
Template, Hostname, Platform, Command
arista_eos_show_version.textfsm, .*, arista_eos, show version
```

Custom directories are searched in the order supplied. If an index has no row
for the requested platform and command, lookup continues to the next directory
and then to the bundled NTC templates. Errors loading an index or parsing a
matched template propagate; they do not trigger fallback. For example:

```python
from pathlib import Path

parsed = result.parse(
    platform="arista_eos",
    template_dir=[Path("templates/site"), Path("templates/team")],
)
```

For a standalone template file, the `index` is not needed:

```python
from pathlib import Path


parsed = result.parse(
    template=Path("templates/version.textfsm"),
)
```

`platform` is optional with a specific template. If supplied, it is recorded
on the returned `ParsedResult` but does not select the template; otherwise,
`ParsedResult.platform` is `None`. Index lookup through `template_dir` or
bundled NTC templates still requires `platform`. The supplied file is parsed
directly as TextFSM, and its field names become lowercase result keys. File
and TextFSM template errors propagate to the caller.

`Device.stream(command)` is an async iterator of output lines and raises
`StreamError` if the command exits non-zero. `send_command()` is a convenience
that returns stdout and raises `RunError` on non-zero status.

## Copy files with SCP

`Device.copy(src, dest, ...)` copies one local path or a sequence of local
paths to a path on the connected device. It is an async iterator. Each
`CopyProgress` event reports the source, destination, bytes copied, and total
bytes for a file. Progress events are snapshots: pending updates are
coalesced, so intermediate progress events may be skipped. `CopyFailure`
events report per-file errors through their `error` attribute. Failure events
are never discarded and are delivered in FIFO order; a failure can discard
pending progress. Transfer `OSError` and AsyncSSH errors are wrapped in
`CopyError`.

The optional `preserve`, `recurse`, and `check_names` arguments are passed to
AsyncSSH's SCP operation. Use `recurse=True` to copy directories. These event
classes and `CopyError` are available from `scarf.device`.

`Device.copy_quiet(src, dest, ...)` consumes the same events and returns a
`(progress, failures)` tuple. `progress` is the last `CopyProgress` event
received, or `None`; because progress is coalesced, it may not represent every
update. `failures` is a list of `CopyFailure` objects for per-file errors. If
the transfer raises `CopyError`, `copy_quiet()` catches it and adds it to the
list as `CopyFailure(error=...)`, so inspect the list instead of catching
`CopyError` around this method.

```python
import asyncio

from scarf import Device


async def copy_with_summary():
    async with Device("switch-a.example.com", auth=("admin", "secret")) as device:
        progress, failures = await device.copy_quiet("config.txt", "/tmp/config.txt")
        if progress is not None:
            print(f"Copied {progress.copied}/{progress.total} bytes")
        for failure in failures:
            print(f"Copy failed: {failure.error}")


asyncio.run(copy_with_summary())
```

```python
import asyncio

from scarf import Device
from scarf.device import CopyError, CopyFailure, CopyProgress


async def copy_config():
    async with Device("switch-a.example.com", auth=("admin", "secret")) as device:
        try:
            async for event in device.copy("config.txt", "/tmp/config.txt"):
                if isinstance(event, CopyProgress):
                    print(f"{event.src}: {event.copied}/{event.total} bytes")
                elif isinstance(event, CopyFailure):
                    print(f"Copy failed: {event.error}")
        except CopyError as exc:
            print(f"SCP transfer failed: {exc}")


asyncio.run(copy_config())
```
