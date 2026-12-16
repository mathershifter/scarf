# Scarf

Scarf finds SSH servers on lab subnets, tracks devices by SSH host-key
fingerprint, and runs arbitrary commands on devices it can authenticate to.
Requires Python 3.12 or newer; install dependencies with `uv sync`.

```sh
# Probe the range once
scarf --target 192.0.2.0/24 scan --once

# Watch for new or lost devices
scarf --target 192.0.2.0/24 scan --watch --rate 2

# Run a command once on each discovered device
scarf --target 192.0.2.0/24 run show version

# Stream output as it arrives
scarf --target 192.0.2.0/24 stream show logging

# Keep watching and run the command on newly discovered devices
scarf --target 192.0.2.0/24 run --watch show version

# Keep watching and stream from newly discovered devices
scarf --target 192.0.2.0/24 stream --watch show logging
```

`run` waits for each command to finish and prints its captured output. Add
`--parse --platform` to parse it with a matching NTC TextFSM template:

```sh
scarf --target 192.0.2.0/24 run --parse --platform arista_eos show version
```

`stream` prints output lines as they arrive, which suits long-running commands
such as watching logs. `--parse` is available with `run` only and is intended
for finite output.

Use `--template-dir` to supply a custom directory containing TextFSM templates
and an NTC-compatible `index`. Scarf requires an explicit platform and does not
infer one from the SSH fingerprint.

Global options include `--target` (repeatable), `--username`, `--password`,
`--max-hosts` (default `65536`), `--no-host-key-check`, and
`--allow-ip-reuse`. By default, direct `Device` connections check AsyncSSH's
configured known-hosts file. The CLI uses each scanner-discovered fingerprint
for the connection check. `--no-host-key-check` disables that check;
`--allow-ip-reuse` checks against known hosts instead of pinning the key found
during the probe. Settings can also be provided with `SCARF_TARGETS`,
`SCARF_SSH_USERNAME`, `SCARF_SSH_PASSWORD`, `SCARF_MAX_HOSTS`,
`SCARF_VERIFY_HOST_KEY`, and `SCARF_ALLOW_IP_REUSE`.

`SCARF_TARGETS` is a JSON list:

```sh
export SCARF_TARGETS='["192.0.2.0/24", "192.0.2.10"]'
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
