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
