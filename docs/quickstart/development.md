# Development quickstart

Scarf is a Python 3.12+ project managed with `uv`.

From the repository root, install the locked development environment and run
the same quality checks used by CI:

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest --cov=scarf --cov-report=term-missing --cov-report=xml --cov-fail-under=90
uv build
```

Start the CLI with `uv run scarf --help`. Run Python examples and scripts with
`uv run python` so they use the project's locked environment.

The `scarf` executable comes from `scarf.cli:cli`. The main source areas are:

- `src/scarf/cli.py` registers command-line options and commands.
- `src/scarf/application.py` coordinates scanning and command execution.
- `src/scarf/scanner.py` discovers and tracks SSH endpoints.
- `src/scarf/device.py` manages device connections and commands.
- `src/scarf/result.py` defines command and parsed result models.

See the [Device API reference](../api/device.md) and
[Scanner API reference](../api/scanner.md) for Python usage, and
[Contributing](../contributing.md) for the change and review workflow.
