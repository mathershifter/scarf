# Quality exceptions

No active quality exceptions.

## Deferred feature gap: secret vault integration

- **Scope:** TOML connection profiles can store `password` in plain text; Scarf
  does not integrate with a secret vault.
- **Context:** Current configuration support targets lab deployments.
- **Risk:** A plain-text password can be exposed to anyone who can read the
  config file, and a project config may be committed accidentally.
- **Interim measure:** Use a password table with `env` and no `value` to keep
  the secret out of TOML, and avoid committing config files containing plain
  `password` values.
- **Next step:** Design a secret-provider interface before supporting
  real-world deployments.
- **Removal condition:** Scarf supports and documents retrieval from an
  approved secret provider.
