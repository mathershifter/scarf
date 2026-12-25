# Quality exceptions

No active quality exceptions.

## Deferred feature gap: remote secret vault integration

- **Scope:** Scarf supports local files and system keychains, but not remote or
  enterprise vault services.
- **Context:** Initial vault support targets local lab deployments.
- **Risk:** Plaintext files expose secrets to users and processes that can read
  them; encrypted-file and OS-keychain access depends on their unlock and
  key-management configuration.
- **Interim measure:** Prefer the system keyring or encrypted-file driver when
  local protection at rest is needed. Do not treat `plaintext-file` as secure
  storage.
- **Next step:** Add a remote provider when a concrete service and
  authentication workflow are selected.
- **Removal condition:** Scarf supports and documents the approved remote
  provider.
