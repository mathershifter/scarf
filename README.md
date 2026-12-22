# Scarf

Scarf connects to SSH devices directly or discovers them across lab networks,
then runs commands. Requires Python 3.12 or newer.

See the [user quickstart](docs/quickstart/user.md),
[command tutorial](docs/tutorials/commands.md),
[Python API reference](docs/api/device.md),
[Scanner API reference](docs/api/scanner.md),
[development quickstart](docs/quickstart/development.md), and
[contributing guide](docs/contributing.md).

## Install from a checkout

From a Scarf checkout, install the locked environment and run the CLI through
`uv`:

```sh
uv sync --locked
uv run scarf --help
```

## First commands

Use `--target` to connect directly to one or more hostnames or IP addresses:

```sh
uv run scarf --target switch-a.example.com run show version
uv run scarf --target switch-a.example.com stream show logging
```

Use `--scan` to discover SSH devices on IP addresses or networks:

```sh
uv run scarf --scan 192.0.2.0/24 scan --once
uv run scarf --scan 192.0.2.0/24 run show version
uv run scarf --scan 192.0.2.0/24 stream --watch show logging
```

`run` collects output until the command finishes. `stream` prints output lines
as they arrive. `run --parse --platform <name>` can parse finite output with an
NTC TextFSM template:

```sh
uv run scarf --target switch-a.example.com run --parse --platform arista_eos show version
```

Choose either `--target` or `--scan` per invocation. If neither is supplied,
Scarf uses the `SCARF_TARGETS` or `SCARF_SCAN` JSON list from the environment;
both cannot be set together. See [SPEC.md](SPEC.md) for all CLI options and
configuration details.
