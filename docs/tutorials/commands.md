# Tutorial: choose targets and run commands

Scarf has two target modes: direct connection with `--target`, and SSH
discovery with `--scan`. Use `run` for completed output and `stream` for
incremental output.

## Connect directly

Use a hostname or IP address when you already know which device to reach:

```sh
uv run scarf --target switch-a.example.com run show version
```

The target is used as supplied in output and results. Scarf does not probe it
before connecting; AsyncSSH resolves a hostname as part of the SSH connection.
Direct connections use the configured known-hosts file unless host-key checking
is disabled.

## Discover and run

Use an address or network with `--scan` to discover SSH devices:

```sh
uv run scarf --scan 192.0.2.0/24 run show version
```

Add `--watch` to keep probing and run the command when a new endpoint identity
appears:

```sh
uv run scarf --scan 192.0.2.0/24 run --watch show version
```

The scanner tracks devices by IP and host-key fingerprint. A changed key at a
reused IP is reported as a new identity.

## Stream output

`stream` writes each output line as it arrives:

```sh
uv run scarf --target switch-a.example.com stream show logging
uv run scarf --scan 192.0.2.0/24 stream --watch show logging
```

For a finite command where you need structured output, use `run --parse` with
an explicit NTC platform. See the [user quickstart](../quickstart/user.md) for
an example.
