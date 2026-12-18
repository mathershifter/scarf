# Development quickstart

Scarf is a Python 3.12+ project managed with `uv`.

```sh
uv sync --locked
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

The CLI entry point is `scarf.cli:cli`. Application orchestration lives in
`src/scarf/application.py`; SSH connections and command execution are in
`src/scarf/device.py`; target discovery is in `src/scarf/scanner.py`.

For the public async device API, see the [Device reference](../api/device.md).
For contribution conventions and the warning-filter maintenance note, see
[Contributing](../contributing.md).
