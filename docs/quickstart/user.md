# User quickstart

Scarf needs Python 3.12 or newer. Install the project with `uv sync`, then
choose direct connection with `--target` or host discovery with `--scan`.

## Connect directly

Direct targets are hostnames or IP addresses. Scarf does not probe them first;
SSH host-key verification uses AsyncSSH's configured known-hosts file by
default.

```sh
scarf --target switch-a.example.com run show version
scarf --target switch-a.example.com stream show logging
```

`run` collects output until the command finishes. `stream` prints lines as they
arrive, which is useful for long-running commands.

## Discover devices

Use `--scan` for IP addresses or CIDR ranges. Scarf checks the SSH host key
during discovery, then uses that fingerprint when connecting to a discovered
device.

```sh
scarf --scan 192.0.2.0/24 scan --once
scarf --scan 192.0.2.0/24 run show version
scarf --scan 192.0.2.0/24 stream --watch show logging
```

`--watch` is available with `run` and `stream` only in scan mode. `--target`
and `--scan` cannot be combined. `SCARF_TARGETS` and `SCARF_SCAN` can provide
the same selections as JSON lists; set only one of them.

## Parse command output

For finite output, `run --parse` uses an NTC TextFSM template:

```sh
scarf --target switch-a.example.com run --parse --platform arista_eos show version
```

Use `--template-dir` to provide custom templates and an NTC-compatible `index`.
See the [full CLI description](../../SPEC.md#3-cli) for options and
configuration details.
