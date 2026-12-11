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

# Keep watching and run the command on newly discovered devices
scarf --target 192.0.2.0/24 run --watch show version
```

Command output is raw by default. Add `--parse --platform` to parse it with a
matching NTC TextFSM template:

```sh
scarf --target 192.0.2.0/24 run --parse --platform arista_eos show version
```

Use `--template-dir` to supply a custom directory containing TextFSM templates
and an NTC-compatible `index`. Scarf requires an explicit platform and does not
infer one from the SSH fingerprint.

Global options include `--target` (repeatable), `--username`, `--password`, and
`--max-hosts` (default `65536`). Settings can also be provided with
`SCARF_TARGETS`, `SCARF_SSH_USERNAME`, `SCARF_SSH_PASSWORD`, and
`SCARF_MAX_HOSTS`. A changed SSH host-key fingerprint at a reused IP is treated
as a new device.

`SCARF_TARGETS` is a JSON list:

```sh
export SCARF_TARGETS='["192.0.2.0/24", "192.0.2.10"]'
scarf scan --once
```

Watch mode tracks an endpoint by IP address and SSH host-key fingerprint. A
changed fingerprint at a reused IP is reported as a new device, and an endpoint
is reported lost after three consecutive unsuccessful scan passes.
