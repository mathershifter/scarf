# Scarf — Project Specification

## 1. Purpose and scope

Scarf discovers SSH servers on supplied IP addresses and network ranges, then
runs arbitrary shell commands on devices it can authenticate to. It supports a
one-pass scan and an ongoing watch mode for lab and bench-test environments,
where devices may appear and reuse IP addresses.

`run` captures command output, while `stream` prints lines as they arrive. A
caller can opt into TextFSM parsing with an NTC template through `run` by
specifying the platform and command. Scarf does not identify a network
operating system or select a template from the SSH fingerprint.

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
       ├── Device  (src/scarf/device.py): optionally verify identity, run/stream
       └── NTC TextFSM: optionally parse command output

Settings (src/scarf/settings.py): CLI and environment configuration
```

The CLI registers commands and options. The application module owns scanning,
command dispatch, and output handling. `Result` handles TextFSM parsing.
`Device` is independent of platform-specific drivers.

## 3. CLI

The installed entry point is `scarf.cli:cli`.

### Global options

Global options go before the subcommand.

| Option | Environment variable | Default | Description |
|---|---|---|---|
| `-v`, `--version` | — | — | Show the installed version and exit |
| `-t`, `--target` | `SCARF_TARGETS` | empty | Direct hostname or host address; may be repeated |
| `-s`, `--scan` | `SCARF_SCAN` | empty | IP address or network to scan; may be repeated |
| `-l`, `--username` | `SCARF_SSH_USERNAME` | `admin` | SSH username |
| `-p`, `--password` | `SCARF_SSH_PASSWORD` | `password` | SSH password |
| `--max-hosts` | `SCARF_MAX_HOSTS` | `65536` | Maximum unique addresses in the target set |
| `--lock-dir` | `SCARF_LOCK_DIR` | `$TMPDIR/scarf_locks` | Per-device lock directory setting |
| `--log-dir` | `SCARF_LOG_DIR` | current directory | Log directory setting |
| `--host-key-check` / `--no-host-key-check` | `SCARF_VERIFY_HOST_KEY` | enabled | Enable or disable SSH host-key verification |
| `--allow-ip-reuse` / `--no-allow-ip-reuse` | `SCARF_ALLOW_IP_REUSE` | disabled | Use known hosts instead of the probe fingerprint when connecting |

`--target` connects directly to the supplied hostnames or addresses, without
running the scanner. The original `--target` string is used in output.
`--scan` gives IP addresses or networks to the scanner. Explicit CLI values
replace the environment target selection and select that mode. If neither is
supplied, Scarf loads `SCARF_TARGETS` and `SCARF_SCAN` from the environment. If
both contain values, the CLI reports a usage error. The options are mutually
exclusive. `SCARF_BASE_DIR` is also accepted by `Settings`.

The lock and log directory options are retained in settings. Current CLI
commands do not acquire device locks or write persistent application logs.

### TOML connection configuration

Scarf loads user settings from `~/.scarf/config.toml` and searches from the
current directory toward the user's home directory for the nearest `.scarf`
project file. The project file overlays the user settings. Explicit CLI values
override environment values, which override TOML settings, which override
built-in defaults.

The TOML file supports `[defaults]`, `[hosts."pattern"]`,
`[networks."CIDR"]`, `[jumps.name]`, and `[vaults.name]` tables. Connection fields are
`username`, `password`, `password_env` (compatibility), `identity_file`,
`port`, `timeout`, `known_hosts`, `verify_host_key`, `allow_ip_reuse`, and
`jump`. Host patterns use shell-style wildcards. Network profiles match target IP addresses; broader
matching networks apply before narrower networks, followed by matching host
profiles.
For equal-specificity host patterns, names are applied in sorted order.

`password` accepts a plain string, a table with `value` and `env`, a vault
reference with `vault` and `key`, or a list of those sources. For a value/env
table, a non-empty `env` value overrides `value`; `value` is the fallback. An
env-only table requires the named environment variable to be set. The former
top-level `password_env` field remains accepted for compatibility, but cannot
be combined with a password list; new configs should put `env` under
`password`. A vault reference selects a configured `[vaults.name]` driver. If
neither password setting nor `identity_file` is configured,
Scarf uses `SCARF_SSH_PASSWORD` or its built-in default. `identity_file` cannot
be combined with a password setting. Plain-text passwords are stored in the
config file, so project config files containing them should not be committed.
For password lists, Scarf tries entries in order. After an entry succeeds, its
index is cached in memory per target for the current process and tried first
on later connections. If that cached entry fails authentication, Scarf clears
the cache and tries the remaining entries in their configured order. If all
entries fail, Scarf raises an authentication error and the CLI exits with
status 255.
Relative identity and known-hosts paths are based on the file which defines
them. Scarf reads known-hosts files and does not persist discovered
fingerprints. A scanned device is pinned to the fingerprint found
during that scan unless `allow_ip_reuse` selects known-hosts verification or
`verify_host_key = false` disables host-key checks. A user-local known-hosts
file can be selected with `known_hosts = "known_hosts"` in the home config;
relative paths there resolve under `~/.scarf/`.

Configured password sources are resolved when a command connects to a device.
Discovery-only `scan` and `info` commands use profile ports and timeouts without
requiring target credentials.

Jump profiles accept a host, port, username, key path, password string,
`value`/`env` table, vault reference, and known-hosts path. A
connection profile may select one with `jump = "name"`. This configuration is validated, but
selecting a jump profile currently produces an unsupported-feature error;
Scarf does not yet tunnel target connections through it. See the
[user quickstart](docs/quickstart/user.md) for a TOML example.

Vault drivers are `keyring`, `plaintext-file`, and `encrypted-file`. The
`keyring` driver selects the highest-priority secure backend without using its
plaintext-file fallback. The `plaintext-file` driver is POSIX-only, uses
`keyrings.alt`, and sets user-only file permissions. The `encrypted-file`
driver uses AES-GCM with a Scrypt-derived key, prompts for its unlock password,
and serializes updates across processes. File drivers require a `path` relative
to the config file when not absolute. `scarf vault set
<vault> <key>` stores a value through a hidden prompt, and `scarf vault delete
<vault> <key>` removes it after confirmation.

### `scarf info`

Probes the target set once and prints each reachable endpoint and its SSH host
key fingerprint. It does not run commands or collect platform data. This
command requires `--scan`.

### `scarf scan`

Prints discovered endpoints and presence changes.

This command requires `--scan`.

- Default mode watches continuously.
- `--once` probes the target set one time.
- `-r`, `--rate` sets the minimum start-to-start interval in seconds between
  watch passes (default `10`). A slow pass can make the actual interval longer.

Examples:

```sh
uv run scarf --scan 192.0.2.0/24 scan --once
uv run scarf --scan 192.0.2.0/24 scan --watch --rate 2
```

### `scarf run <command...>`

With `--target`, connects directly to each supplied host and prints its
captured stdout. The output target is the exact string supplied to `--target`.
With `--scan`, it scans the supplied ranges once and runs the command on each
discovered endpoint. `--watch` keeps scanning and runs the command when a new
endpoint identity appears. Scanned command execution is concurrent with
discovery, with eight command workers. Pending work is coalesced per IP address.
`--watch` is only valid with `--scan`.
With `--watch`, `-r`, `--rate` sets the minimum interval between the start of
scan passes (default `10` seconds); a slow pass can make the actual interval
longer.

`--parse --platform <name>` parses the captured output using the NTC TextFSM
template matching that platform and command. Parsing is intended for finite
output commands. The `--platform` value is required with `--parse` and must
match an entry in an NTC template index found in lookup order.
`--template-dir` may point to a custom directory containing templates and an
NTC-compatible `index` file;
repeat the option to supply multiple directories.
`--platform` and `--template-dir` are only accepted with `--parse`.

Custom directories are searched in the order supplied, followed by bundled NTC
templates. Lookup advances only when an index has no entry matching the
requested platform and command. Index, configuration, and matched-template
errors do not trigger fallback. `Result.parse(template_dir=...)` accepts one
`Path` or a sequence of paths with the same lookup order.

Parsed output is JSON containing the target, optional SSH fingerprint,
platform, command, and the list of TextFSM records. If no index, including the
bundled index, has a matching entry, Scarf reports a parse error for that device
and continues processing other devices. CLI parsing errors are reported per
device; the Python API propagates template and configuration errors.

Examples:

```sh
uv run scarf --target switch-a.example.com run show version
uv run scarf --scan 192.0.2.0/24 run show version
uv run scarf --scan 192.0.2.0/24 run --watch show version
uv run scarf --target 192.0.2.10 run --parse --platform arista_eos show version
```

### `scarf stream <command...>`

With `--target`, connects directly to each supplied host and prints command
output lines as they arrive, using the supplied target string in output. With
`--scan`, scans the supplied ranges once and streams from each discovered
endpoint. `--watch` keeps scanning and starts the command when a new endpoint
identity appears. It uses the same concurrent discovery and per-IP
pending-work behavior as `run`. `--watch` is only valid with `--scan`.
With `--watch`, `-r`, `--rate` sets the minimum interval between the start of
scan passes (default `10` seconds); a slow pass can make the actual interval
longer.

Examples:

```sh
uv run scarf --target switch-a.example.com stream show logging
uv run scarf --scan 192.0.2.0/24 stream show logging
uv run scarf --scan 192.0.2.0/24 stream --watch show logging
```

Both commands join their arguments with spaces before sending them to the
remote shell. The `run` command also uses the joined command for template
lookup.

## 4. Target expansion and host limits

`--scan` accepts IPv4 or IPv6 addresses and CIDR networks. Scanner API callers
may also pass hostnames; these resolve through the local resolver using IPv4
results, and Scarf scans the first returned IPv4 address. `--target` accepts
hostnames and host addresses and connects directly without scanning. AsyncSSH
resolves hostnames during connection. The literal `--target` value is retained
in command output and results.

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
response still means an SSH server is reachable. The probe is for reachability
and key identification; command connections use the configured credentials.

During SSH key exchange, the scanner records the server host-key fingerprint
and accepts the key for discovery. A scanner-created `Device` receives that
fingerprint and requires the same key before sending user authentication when
host-key checks are enabled.
Directly constructed `Device` instances without an `identity` validate the key
against AsyncSSH's configured known-hosts file and leave `Device.identity`
unset. The fingerprint is used by the scanner to identify devices across watch
passes; changing it at a reused IP is treated as a new identity.

`Scanner(allow_ip_reuse=True)` skips the fingerprint pin between probing and
connecting, and instead checks the connecting key against known hosts. This
permits a different, already trusted server to appear at an IP after the probe.
`known_hosts=None` disables host-key validation; the CLI exposes this as
`--no-host-key-check`.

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
See the [Scanner API reference](docs/api/scanner.md) for constructor options
and usage examples.

- `scan_once()` is an async iterator for one complete probe pass. It yields
  unconnected `Device` instances; the caller connects before running commands.
- `scan(rate=10, count=None)` is an async iterator for continuous watch mode.
  `count` can limit the number of passes for callers using the API directly.
- `concurrency`, `timeout`, and `max_hosts` can be set when constructing a
  `Scanner`; defaults are 100 probes, 10 seconds, and 65,536 unique addresses.
- `allow_ip_reuse=True` uses the configured known-hosts file instead of pinning
  the fingerprint observed during the probe.

The CLI dispatch in `src/scarf/application.py` uses eight workers for device
commands. A lost event removes matching pending work and cancels a matching
active command. One-pass command execution waits for all discovered devices to
finish; watch mode keeps probing while commands run.

## 7. SSH device operations

`Device` is defined in `src/scarf/device.py`.

- `connect()` checks a supplied `identity` before authentication. Without an
  identity, it checks AsyncSSH's configured known-hosts file. Pass
  `known_hosts=None` to disable host-key verification or a path to use a
  specific known-hosts file.
- Set `verify_identity=False` to use known hosts instead of a supplied scanner
  fingerprint. `Scanner(allow_ip_reuse=True)` uses this mode.
- `stream(command)` yields output lines and raises `StreamError` on non-zero
  command exit status.
- `run(command)` returns a `Result` with target, identity, command,
  exit status, stdout, and stderr.
- `copy(src, dest, ...)` copies one or more local paths to the connected device
  with SCP. Progress snapshots are coalesced, so intermediate `CopyProgress`
  events may be skipped. Per-file `CopyFailure` events are retained in FIFO
  order and can replace pending progress; transfer-level errors raise
  `CopyError`.
- `copy_quiet(src, dest, ...)` consumes those events and returns
  `(CopyProgress | None, list[CopyFailure])`: the latest delivered progress
  snapshot and per-file failures. A transfer-level `CopyError` is added to the
  failures list as `CopyFailure(error=...)`.
- `send_command()` returns stdout and raises `RunError` on non-zero status.
- `close()` closes the SSH connection; async context-manager use also closes it.
- `context()` and `_prefixed()` can prefix commands with a remote working
  directory.

The copy event classes and `CopyError` are defined in `src/scarf/device.py`.
`Device.copy()` accepts AsyncSSH's `preserve`, `recurse`, and `check_names`
options. See the [Device API reference](docs/api/device.md#copy-files-with-scp)
for an example.

`Device` is exported from `scarf`, so callers can use
`from scarf import Device`. `auth` may be omitted to use AsyncSSH's default
username and authentication methods, or set to an `(username, password)` tuple.
When a scanner-supplied `identity` is present, it takes precedence over
`known_hosts` unless host-key checking is disabled with `known_hosts=None`.

Command execution uses the credentials supplied through CLI options or
environment variables. The scanner probe itself is only used to detect SSH
reachability and identify the server key.

## 8. TextFSM templates

The public `Result` model is available from `scarf` and defined in
`src/scarf/result.py`. `Device.run()` returns this model with the target, SSH
fingerprint, command, exit status, stdout, and stderr. Calling
`result.parse(platform=...)` uses `ntc_templates.parse.parse_output()` with the
explicit platform, command, and captured stdout, returning a copy with parsed
records. The `to_json` property serializes the full result. The
`to_parsed_dict` and `to_parsed_json` properties provide the CLI's parsed output
shape. The CLI uses the same model for `run --parse` output.
For a directly constructed `Device` without an `identity`, the result's
`identity` field is `None`.

`ntc-templates` supplies its template index and bundled templates as the final
lookup source. Each custom directory must contain a top-level `index` with the
NTC header `Template, Hostname, Platform, Command`; each row references a
template file in that directory. Custom directories are checked in supplied
order. A directory is skipped only when its index lacks an entry for the
requested platform and command; other index, configuration, or template errors
propagate from `Result.parse()` and do not trigger fallback.

Python callers may pass `template=Path(...)` to `Result.parse()` to parse with
one TextFSM file directly, without an index. The `template` and `template_dir`
arguments are mutually exclusive. `platform` may be omitted in this mode; if
provided, it is included in the result but does not select the template. The
returned `ParsedResult.platform` is `None` when omitted. Indexed parsing still
requires `platform`. File and TextFSM template errors propagate.

The parser is opt-in and does not affect raw command execution. Scarf does not
infer an operating system from the SSH key or run platform-specific detection
commands.

## 9. Configuration and dependencies

Settings are managed by the `pydantic-settings` `Settings` model. The project
requires Python 3.12 or newer and uses `uv` for dependency management. Runtime
dependencies include `asyncssh`, `cryptography`, Click, `ntc-templates`,
`textfsm`, Rich, and `pydantic-settings`.

Development commands from a worktree:

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest --cov=scarf --cov-report=term-missing --cov-report=xml --cov-fail-under=90
uv build
```

The suite must maintain at least 90% total line coverage. The GitHub Actions
quality workflow runs the same commands on pushes and pull requests.

See the [development quickstart](docs/quickstart/development.md) and
[contributing guide](docs/contributing.md) for more context.

## 10. Planned phase 2

Phase 2 will add network mapping using BGP, IGP adjacencies, ARP, IPv6
neighboring/routing information, and LLDP. These mapping capabilities are not
part of the current scanner and command execution path.
