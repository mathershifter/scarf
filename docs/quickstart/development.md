# Development quickstart

Scarf is a Python 3.12+ project managed with `uv`.

```sh
uv sync --locked
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Mypy is not yet configured for this project; see the [quality
exception](../quality-exceptions.md#mypy-diagnostics-and-project-configuration).

The `scarf` executable comes from `scarf.cli:cli`. The main source areas are:

- `src/scarf/cli.py` registers command-line options and commands.
- `src/scarf/application.py` coordinates scanning and command execution.
- `src/scarf/scanner.py` discovers and tracks SSH endpoints.
- `src/scarf/device.py` manages device connections and commands.
- `src/scarf/result.py` defines command and parsed result models.

See the [Device API reference](../api/device.md) for Python usage and
[Contributing](../contributing.md) for the change and review workflow.
