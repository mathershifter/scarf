# Contributing

Use Python 3.12 or newer and `uv`. Begin with the [development
quickstart](quickstart/development.md), keep changes focused, and add or update
tests for changed behavior. Update the README, SPEC, and relevant guides when
user-facing behavior or the Python API changes.

## Checks

Run the project's current checks before sharing a change:

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest --cov=scarf --cov-report=term-missing --cov-report=xml --cov-fail-under=90
uv build
```

GitHub Actions runs these checks on pushes and pull requests. Keep this list
aligned with [the quality workflow](../.github/workflows/quality.yml).

Do not silently ignore failing checks. If an existing project limitation
prevents a required check from passing, document the exact scope, risk,
compensating checks, owner, and removal condition in
[quality exceptions](quality-exceptions.md).

## Project map

- CLI definitions: `src/scarf/cli.py`
- Application orchestration: `src/scarf/application.py`
- Discovery and watch tracking: `src/scarf/scanner.py`
- SSH device operations: `src/scarf/device.py`
- Results and parsing: `src/scarf/result.py`
- Tests: `tests/`

## AsyncSSH deprecation warning filter

AsyncSSH currently imports legacy DSA types from Cryptography and emits a
deprecation warning during import. Scarf filters only that exact warning from
AsyncSSH's DSA modules, using Cryptography's deprecation-warning category. The
filter does not enable DSA keys or suppress other cryptography warnings.

Keep the filter narrow if the dependency warning changes. Remove it once
AsyncSSH no longer imports the deprecated DSA types, and update its focused
tests at the same time. This is a maintenance detail, not a user-facing Scarf
feature.
