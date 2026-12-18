# Contributing

Use Python 3.12 or newer and `uv` for the development environment. Start with
the [development quickstart](quickstart/development.md), then add or update
pytest coverage for behavior changes. Keep command-line behavior documented in
the README and SPEC. Current coverage debt is recorded in the
[quality exceptions](quality-exceptions.md) document.

## AsyncSSH deprecation warning filter

AsyncSSH currently imports legacy DSA types from Cryptography and emits a
deprecation warning during import. Scarf filters only that exact warning from
AsyncSSH's DSA modules, using Cryptography's deprecation-warning category. The
filter does not enable DSA keys or suppress other cryptography warnings.

Keep the filter narrow if the dependency warning changes. Remove it once
AsyncSSH no longer imports the deprecated DSA types, and update its focused
tests at the same time. This is a maintenance detail, not a user-facing Scarf
feature.
