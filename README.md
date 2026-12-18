# Scarf

Scarf scans lab subnets for SSH servers or connects directly to a supplied host,
tracks scanned devices by SSH host-key fingerprint, and runs arbitrary commands.
Requires Python 3.12 or newer; install dependencies with `uv sync`.

See the [user quickstart](docs/quickstart/user.md),
[command tutorial](docs/tutorials/commands.md),
[Python API reference](docs/api/device.md),
[development quickstart](docs/quickstart/development.md), and
[contributing guide](docs/contributing.md).

```sh
# Probe the range once
scarf --scan 192.0.2.0/24 scan --once

# Watch for new or lost devices
scarf --scan 192.0.2.0/24 scan --watch --rate 2

# Connect directly to a host without scanning
scarf --target switch-a.example.com run show version

# Stream output as it arrives
scarf --target 192.0.2.10 stream show logging

# Keep watching and run the command on newly discovered devices
scarf --scan 192.0.2.0/24 run --watch show version

# Keep watching and stream from newly discovered devices
scarf --scan 192.0.2.0/24 stream --watch show logging
```

`run` waits for each command to finish and prints its captured output. Add
`--parse --platform` to parse it with a matching NTC TextFSM template:

```sh
scarf --target 192.0.2.10 run --parse --platform arista_eos show version
```

Use `--target` for one or more hostnames or host addresses. Scarf connects
directly without scanning, and output keeps each value exactly as supplied.
Use `--scan` for IP addresses or networks that Scarf should probe. The
`scan` and `info` subcommands require `--scan`; `--watch` is available only
with `--scan`. Choose one of `--target` or `--scan` per invocation.

If neither option is given, Scarf loads `SCARF_TARGETS` and `SCARF_SCAN` from
the environment. Set only one; if both contain values, Scarf reports a usage
error. Supplying one CLI option selects that mode and overrides the environment
target selection.

`stream` prints output lines as they arrive, which suits long-running commands
such as watching logs. `--parse` is available with `run` only and is intended
for finite output.

Use `--template-dir` to supply a custom directory containing TextFSM templates
and an NTC-compatible `index`. Scarf requires an explicit platform and does not
infer one from the SSH fingerprint.

Global options include `--target` and `--scan` (both repeatable), `--username`,
`--password`, `--max-hosts` (default `65536`), `--lock-dir`, and `--log-dir`,
`--host-key-check/--no-host-key-check` (enabled by default), and
`--allow-ip-reuse/--no-allow-ip-reuse` (disabled by default). Direct `Device`
connections check AsyncSSH's configured known-hosts file by default. The CLI
uses each scanner-discovered fingerprint for the connection check.
`--no-host-key-check` disables host-key validation;
`--allow-ip-reuse` checks against known hosts instead of pinning the key found
during the probe. Settings can also be provided with `SCARF_TARGETS` for direct
hosts, `SCARF_SCAN` for scan ranges, `SCARF_SSH_USERNAME`,
`SCARF_SSH_PASSWORD`, `SCARF_MAX_HOSTS`, `SCARF_VERIFY_HOST_KEY`, and
`SCARF_ALLOW_IP_REUSE`. `SCARF_BASE_DIR`, `SCARF_LOG_DIR`, and `SCARF_LOCK_DIR`
are also accepted by `Settings`.

`SCARF_TARGETS` is a JSON list of direct hosts:

```sh
export SCARF_TARGETS='["switch-a.example.com", "192.0.2.10"]'
scarf run show version
```

`SCARF_SCAN` is a JSON list:

```sh
export SCARF_SCAN='["192.0.2.0/24", "198.51.100.0/24"]'
scarf scan --once
```

Watch mode tracks an endpoint by IP address and SSH host-key fingerprint. A
changed fingerprint at a reused IP is reported as a new device, and an endpoint
is reported lost after three consecutive unsuccessful scan passes.

`Device.run()` returns a `Result` with the exit status, stdout, stderr,
target, identity, and command. Parsing returns a `ParsedResult`:

```python
from scarf import Device, ParsedResult, Result


async def main():
    async with Device("192.0.2.10", auth=("admin", "password")) as device:
        result: Result = await device.run("show version")
        parsed: ParsedResult = result.parse(platform="arista_eos")
        print(parsed.to_parsed_dict)
```

When `identity` is omitted, a direct connection checks the key against
AsyncSSH's configured known-hosts file and leaves `Device.identity` unset. Pass
`known_hosts=None` to disable that check or provide a known-hosts path. The
scanner passes the discovered fingerprint as `identity`. Omit `auth` to use
AsyncSSH's default username and authentication methods.
