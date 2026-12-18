# Tutorial: run and stream commands

This tutorial covers the two ways Scarf selects devices and the difference
between `run` and `stream`.

## Run against an explicit host

Use `--target` to connect without scanning:

```sh
scarf --target switch-a.example.com run show version
```

The target string is kept in output and result metadata. Host-key checks use
AsyncSSH's configured known-hosts file unless disabled explicitly.

## Run across a discovered range

Use `--scan` for IP ranges. The CLI probes once by default for `run`:

```sh
scarf --scan 192.0.2.0/24 run show version
```

Add `--watch` to keep probing and run the command when a new endpoint identity
appears:

```sh
scarf --scan 192.0.2.0/24 run --watch show version
```

Scarf tracks scanned endpoints by IP and SSH host-key fingerprint. If a device
at an IP changes its host key, the scanner treats it as a new identity.

## Stream long-running output

`stream` emits command output lines as they arrive:

```sh
scarf --target switch-a.example.com stream show logging
scarf --scan 192.0.2.0/24 stream --watch show logging
```

Use `run` for finite output and optional TextFSM parsing. Use `stream` when
incremental output matters.
