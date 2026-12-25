# User quickstart

Scarf requires Python 3.12 or newer. From a project checkout, install the
locked environment with `uv sync --locked` and invoke the CLI with
`uv run scarf`. Select direct connection with `--target` or network discovery
with `--scan`.

## Connect to named hosts

`--target` accepts hostnames and IP addresses. Scarf connects directly without
probing first and uses AsyncSSH's configured known-hosts file for host-key
verification by default.

```sh
uv run scarf --target switch-a.example.com run show version
uv run scarf --target switch-a.example.com stream show logging
```

`run` collects the command output until it exits. `stream` prints lines as they
arrive, which is useful for long-running commands.

## Discover devices on a network

`--scan` accepts IPv4 or IPv6 addresses and CIDR networks. Scarf probes each
address and checks the discovered host-key fingerprint when it connects to a
device.

```sh
uv run scarf --scan 192.0.2.0/24 scan --once
uv run scarf --scan 192.0.2.0/24 run show version
uv run scarf --scan 192.0.2.0/24 stream --watch show logging
```

`--watch` is available for `run` and `stream` only with `--scan`. `scan` and
`info` also require `--scan`. Choose either `--target` or `--scan` for an
invocation.

## Configure host and network profiles

Scarf reads user defaults from `~/.scarf/config.toml`. It also searches upward
from the current directory for the nearest project `.scarf` file, stopping at
your home directory. The project file overrides matching user settings. Within
a config, network profiles apply from the broadest matching network to the
narrowest; matching host patterns apply afterward, with more specific patterns
overriding general ones. Environment variables and explicit CLI options take
priority over TOML values.

Both files use TOML. For example, a project `.scarf` file can contain:

```toml
version = 1

[defaults]
username = "operator"
timeout = 8

[hosts."*.lab.example"]
port = 2222
identity_file = "~/.ssh/lab_ed25519"
known_hosts = "~/.scarf/known_hosts"

[networks."192.0.2.0/24"]
username = "lab-admin"
password = { env = "SCARF_LAB_PASSWORD" }
allow_ip_reuse = true

[hosts."legacy.lab.example"]
username = "lab-admin"
password = { value = "lab-password", env = "SCARF_LEGACY_PASSWORD" }

[jumps.lab]
host = "bastion.example.net"
username = "jump-user"
identity_file = "~/.ssh/bastion_ed25519"
known_hosts = "~/.scarf/known_hosts"
```

To try multiple password sources, set `password` to an array. Entries are
tried in order; each can be a string, a `{ value, env }` table, or a vault
reference:

```toml
[hosts."switch-a.lab.example"]
username = "lab-admin"
password = ["current-lab-password", { env = "SCARF_OLD_LAB_PASSWORD" }]
```

Scarf caches the successful entry index per target in memory for the current
process and tries it first on later connections. If it fails authentication,
Scarf clears the cache and tries the remaining entries in configured order.
When all entries fail, the CLI exits with status `255`. Use an array of
env-only or vault-reference entries to keep passwords out of TOML.

To use a user-local trust file for direct targets, put `known_hosts =
"known_hosts"` under `[defaults]` in `~/.scarf/config.toml`; this resolves to
`~/.scarf/known_hosts`. Scarf reads the file but does not add scanned keys to
it automatically.

Supported connection fields are `username`, `password`, `password_env`,
`identity_file`, `port`, `timeout`, `known_hosts`, `verify_host_key`,
`allow_ip_reuse`, and `jump`. `password` accepts a plain string, a table with
`value` and `env` fields, a vault reference, or a list of those sources. `env`
names an environment variable and overrides `value` when non-empty; otherwise
Scarf falls back to `value`. An `env`-only table requires that variable to be
set. The former top-level `password_env` field remains accepted for
compatibility and cannot be combined with a password list; new configs should
put `env` under `password`. If neither password setting nor `identity_file` is
set, Scarf uses `SCARF_SSH_PASSWORD` or its built-in default. `identity_file` cannot be
combined with a password setting. Plain-text password values are stored in the
TOML file, so avoid putting them in project config files that may be committed.
Relative key and known-hosts paths are relative to the file which defines them.
Scarf reads known-hosts files but does not add keys to them. Scanned devices
are pinned to the fingerprint observed during that scan, unless
`allow_ip_reuse` selects known-hosts verification or
`verify_host_key = false` disables host-key checks.

Scarf resolves configured password sources when connecting to a device for
`run` or `stream`. Discovery-only `scan` and `info` commands use the profile's
port and timeout without requiring target credentials.

Jump profiles are parsed and validated so they can be used by the upcoming
jump-box support. A profile that sets `jump = "lab"` currently fails with a
clear error; Scarf does not yet tunnel through jump boxes.

## Store passwords in a vault

Define vault drivers in `~/.scarf/config.toml`, then reference an entry from a
connection profile:

```toml
[vaults.lab]
driver = "keyring"

[hosts."switch-a.lab.example"]
username = "lab-admin"
password = { vault = "lab", key = "switch-a" }
```

The `keyring` driver selects the highest-priority secure backend provided by
Python's `keyring` package, usually the operating system keychain. It does not
fall back to the plaintext file backend. Set `service` to override the default
service name (`scarf:<vault-name>`).

For a file stored under `~/.scarf/`, configure a file driver in the home config:

```toml
[vaults.lab]
driver = "encrypted-file"
path = "vaults/lab.vault"
```

`plaintext-file` is also available on POSIX systems; it stores an unencrypted
file with user-only file permissions through `keyrings.alt`. `encrypted-file`
prompts to unlock its encrypted file and uses AES-GCM encryption with a
Scrypt-derived key. File paths are relative to the config file that defines
the vault. Encrypted vault updates are serialized across processes.

Store and remove entries with hidden prompts:

```sh
scarf vault set lab switch-a
scarf vault delete lab switch-a
```

The delete command asks for confirmation. Do not use `plaintext-file` when the
vault needs protection at rest.

## Configure targets with the environment

`SCARF_TARGETS` selects direct hosts, and `SCARF_SCAN` selects scan addresses.
Each variable contains a JSON list. Set only one; setting both produces a CLI
usage error.

```sh
export SCARF_TARGETS='["switch-a.example.com", "192.0.2.10"]'
uv run scarf run show version
```

For scanning instead:

```sh
export SCARF_SCAN='["192.0.2.0/24"]'
uv run scarf scan --once
```

Other configuration includes `SCARF_SSH_USERNAME`, `SCARF_SSH_PASSWORD`,
`SCARF_MAX_HOSTS`, `SCARF_VERIFY_HOST_KEY`, and `SCARF_ALLOW_IP_REUSE`. See
[SPEC.md](../../SPEC.md#3-cli) for the complete option and environment list.

## Parse finite output

`run --parse` uses an NTC TextFSM template. Specify the platform explicitly:

```sh
uv run scarf --target switch-a.example.com run --parse --platform arista_eos show version
```

Use `--template-dir` with `--parse` to add custom TextFSM template
directories. Each directory needs a top-level `index` with the NTC header
`Template, Hostname, Platform, Command`; each `Template` value names a file in
that directory. For example:

```text
site-templates/
├── index
└── arista_eos_show_version.textfsm
```

The `index` file contains a header and a row for each template:

```csv
Template, Hostname, Platform, Command
arista_eos_show_version.textfsm, .*, arista_eos, show version
```

Repeat `--template-dir` to search multiple directories. Scarf checks them in
the order supplied, then checks the bundled NTC templates. It advances to the
next index only when the current index has no matching platform and command;
index or matched-template errors do not fall through to another directory.

```sh
uv run scarf --target switch-a.example.com run --parse \
  --platform arista_eos \
  --template-dir ./site-templates \
  --template-dir ./team-templates \
  show version
```
