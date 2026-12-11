# Scarf

Scarf discovers SSH endpoints in a target range and runs shell commands on the
devices it can access.

```sh
scarf --target 192.0.2.0/24 scan --once
scarf --target 192.0.2.0/24 run show version
scarf --target 192.0.2.0/24 run --watch show version
```

Command output is raw by default. Add `--parse --platform` to parse output with
an NTC TextFSM template:

```sh
scarf --target 192.0.2.0/24 run --parse --platform arista_eos show version
```

The platform value must match an NTC template index entry. `--template-dir` can
point to a custom directory containing TextFSM templates and an NTC-compatible
`index` file. Scarf does not infer the platform or select a template based on
the SSH fingerprint.
