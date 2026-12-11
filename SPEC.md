# Scarf — Project Specification

## 1. Purpose and scope

Scarf discovers SSH servers on supplied IP addresses and network ranges, then
runs arbitrary shell commands on devices it can authenticate to. It supports a
one-pass scan and an ongoing watch mode for lab and bench-test environments,
where devices may appear and reuse IP addresses.

Command output is raw by default. A caller can opt into TextFSM parsing with an
NTC template by specifying the platform and command. Scarf does not identify a
network operating system or select a template from the SSH fingerprint.

The current tool is for SSH discovery, command execution, and optional command
output parsing. Platform drivers and their collection models have been removed.
Network mapping is planned for a later phase.

## 2. Runtime architecture

```text
Click CLI (src/scarf/cli.py)
       │ translates options and invokes application services
       ▼
Application services (src/scarf/application.py)
       ├── Scanner (src/scarf/scanner.py): probe and track endpoints
       ├── Device  (src/scarf/device.py): pin SSH identity, connect, run/stream
       └── NTC TextFSM: optionally parse command output

Settings (src/scarf/settings.py): CLI and environment configuration
```

The CLI registers commands and options. The application module owns scanning,
command dispatch, output handling, and TextFSM parsing. `Device` is independent
of platform-specific drivers.

## 3. CLI

The installed entry point is `scarf.cli:cli`.

### Global options

Global options go before the subcommand.

| Option | Environment variable | Default | Description |
|---|---|---|---|
| `-t`, `--target` | `SCARF_TARGETS` | empty | Hostname, IP address, or CIDR range; may be repeated |
| `-l`, `--username` | `SCARF_SSH_USERNAME` | `admin` | SSH username |
| `-p`, `--password` | `SCARF_SSH_PASSWORD` | `password` | SSH password |
| `--max-hosts` | `SCARF_MAX_HOSTS` | `65536` | Maximum unique addresses in the target set |
| `--lock-dir` | `SCARF_LOCK_DIR` | `$TMPDIR/scarf_locks` | Per-device lock directory setting |
| `--log-dir` | `SCARF_LOG_DIR` | current directory | Log directory setting |

If `--target` is omitted, `SCARF_TARGETS` is used. Explicit CLI targets replace
the environment target list. `SCARF_BASE_DIR` is also accepted by `Settings`.

The lock and log directory options are retained in settings. Current CLI
commands do not acquire device locks or write persistent application logs.

### `scarf info`

Probes the target set once and prints each reachable endpoint and its SSH host
key fingerprint. It does not authenticate or collect platform data.

### `scarf scan`

Prints discovered endpoints and presence changes.

- Default mode watches continuously.
- `--once` probes the target set one time.
- `-r`, `--rate` sets the minimum start-to-start interval in seconds between
  watch passes (default `10`). A slow pass can make the actual interval longer.

Examples:

```sh
scarf --target 192.0.2.0/24 scan --once
scarf --target 192.0.2.0/24 scan --watch --rate 2
```

### `scarf run <command...>`

Connects to each discovered endpoint, then runs the command. By default it scans
once. `--watch` keeps discovering devices and runs the command when a new
endpoint identity appears. Command execution is concurrent with discovery, with
eight command workers. Pending work is coalesced per IP address.

Raw command output is the default. `--parse --platform <name>` parses the full
command output using the NTC TextFSM template matching that platform and
command. The `--platform` value is required with `--parse` and must match an
entry in the selected NTC template index. `--template-dir` may point to a
custom directory containing templates and an NTC-compatible `index` file.
`--platform` and `--template-dir` are only accepted with `--parse`.

Parsed output is JSON containing the target, SSH fingerprint, platform,
command, and the list of TextFSM records. If no matching template exists, Scarf
reports a parse error for that device and continues processing other devices.

Examples:

```sh
scarf --target 192.0.2.0/24 run show version
scarf --target 192.0.2.0/24 run --watch show version
scarf --target 192.0.2.0/24 run --parse --platform arista_eos show version
```

The command arguments are joined with spaces before being sent to the remote
shell and before template lookup.

## 4. Target expansion and host limits

Targets may be IPv4 or IPv6 addresses, IPv4 or IPv6 CIDR networks, or
hostnames. Hostnames are resolved through the local resolver using IPv4
results, and Scarf scans the first returned IPv4 address. Direct IPv6 addresses
and CIDR ranges are supported.

The scanner converts each network to the addresses returned by Python's
`ipaddress` `hosts()` semantics, then merges overlapping or adjacent address
intervals. This prevents duplicate probes while preserving valid boundary
addresses in `/31`, `/32`, `/127`, and `/128` ranges. The maximum applies to the
unique addresses after deduplication. The default is 65,536; increase it with
`--max-hosts` or `SCARF_MAX_HOSTS` when needed.

## 5. SSH discovery and identity

Each probe attempts an SSH connection to port 22 with a 10-second timeout.
Probes run in batches of at most 100 endpoints. A timeout, network error, or
SSH protocol error fails only that endpoint's probe. An SSH `PermissionDenied`
response still means an SSH server is reachable; successful authentication is
handled later when Scarf runs a command.

During SSH key exchange, Scarf records the server host-key fingerprint. The
probe accepts the key for discovery. Before sending user authentication during
`Device.connect()`, Scarf requires the server to present the same fingerprint.
The fingerprint identifies the SSH server key; changing the key is treated as
a new identity.

The watch scanner tracks endpoint presence by IP and identity by fingerprint:

1. A reachable endpoint is yielded when first observed.
2. A different fingerprint at the same IP yields a lost event for the previous
   identity followed by a new device event.
3. Three consecutive failed probe rounds mark an endpoint lost. A later
   response at that IP is treated as a new arrival.
4. A successful probe resets its consecutive failure count.

The fingerprint is the scanner's device identifier. A device using the same
host key will appear as the same identity after reconnecting; rotating a host
key causes it to appear as a new identity.

## 6. Scanner API

`Scanner` is defined in `src/scarf/scanner.py`.

- `scan_once()` is an async iterator for one complete probe pass. It yields
  unconnected `Device` instances; the caller connects before running commands.
- `scan(rate=10, count=None)` is an async iterator for continuous watch mode.
  `count` can limit the number of passes for callers using the API directly.
- `concurrency`, `timeout`, and `max_hosts` can be set when constructing a
  `Scanner`; defaults are 100 probes, 10 seconds, and 65,536 unique addresses.

The CLI dispatch in `src/scarf/application.py` uses eight workers for device
commands. A lost event removes matching pending work and cancels a matching
active command. One-pass command execution waits for all discovered devices to
finish; watch mode keeps probing while commands run.

## 7. SSH device operations

`Device` is defined in `src/scarf/device.py`.

- `connect()` pins the discovered SSH fingerprint before authentication.
- `run(command)` returns exit status, standard output, and standard error.
- `stream(command)` yields output lines and raises `StreamError` on non-zero
  command exit status.
- `send_command()` raises `RunError` on non-zero status.
- `close()` closes the SSH connection; async context-manager use also closes it.
- `context()` and `_prefixed()` can prefix commands with a remote working
  directory.

Command execution uses the credentials supplied through CLI options or
environment variables. The scanner probe itself is only used to detect SSH
reachability and identify the server key.

## 8. TextFSM templates

The parser uses `ntc_templates.parse.parse_output()` with the explicit
`platform`, command, and captured output. `ntc-templates` supplies its template
index and bundled templates; custom directories must provide an NTC-compatible
index. Template availability is determined by the installed index. For a
platform or command without a bundled template, supply a custom template
directory.

The parser is opt-in and does not affect raw command execution. Scarf does not
infer an operating system from the SSH key or run platform-specific detection
commands.

## 9. Configuration and dependencies

Settings are managed by the `pydantic-settings` `Settings` model. The project
requires Python 3.12 or newer and uses `uv` for dependency management. Runtime
dependencies include `asyncssh`, Click, `ntc-templates`, `textfsm`, Rich, and
`pydantic-settings`.

Development commands from a worktree:

```sh
uv sync
uv run ruff check .
uv run pytest
```

## 10. Planned phase 2

Phase 2 will add network mapping using BGP, IGP adjacencies, ARP, IPv6
neighboring/routing information, and LLDP. These mapping capabilities are not
part of the current scanner and command execution path.
