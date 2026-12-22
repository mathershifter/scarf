# Quality exceptions

## Whole-project test coverage below 90%

- **Tool and check:** `pytest-cov` whole-project line coverage. The target is
  at least 90% total coverage.
- **Measured baseline:** The latest full-suite run passed 52 tests and reports
  69.39% total coverage, below the 90% threshold.
- **Environment:** The locked `uv` run could not fetch `python-dotenv`. Tests
  ran in an existing Python 3.12 environment with `PYTHONPATH=src`, so this is
  not a locked-environment measurement.
- **Scope:** The tester report gives per-file coverage as covered/total lines:
  `application.py` 93/149, `cli.py` 55/68, `device.py` 168/238,
  `result.py` 47/50, `scanner.py` 84/166, `settings.py` 61/65, `split.py`
  67/67, and `utils.py` 0/31. The remaining uncovered `result.py` lines are
  90, 102, and 110. Uncovered lines remain in every listed module except
  `split.py`.
- **Reason:** Existing tests leave substantial behavior in the listed modules
  untested.
- **Risk:** Regressions in uncovered paths may not be caught, and the reported
  percentage remains below the project's target.
- **Compensating checks:** The latest full-suite run passed 52 tests. Add
  focused tests for uncovered paths in `application.py`, `cli.py`, `device.py`,
  `result.py`, `scanner.py`, `settings.py`, and `utils.py`, then rerun the full
  coverage command in the locked environment once dependency retrieval succeeds.
- **Owner and removal condition:** Scarf maintainers. Add focused tests for
  uncovered behavior in `application.py`, `cli.py`, `device.py`, `result.py`,
  `scanner.py`, `settings.py`, and `utils.py`; use each coverage report to target
  remaining uncovered lines and rerun the suite. Remove this exception once
  whole-project line coverage is at least 90% in the locked environment.

Use this command to verify removal of the exception:

```sh
uv run pytest --cov=scarf --cov-report=term-missing --cov-report=xml --cov-fail-under=90
```

## Mypy diagnostics and project configuration

- **Tool and check:** Mypy type checking for `src/scarf` and `tests`. There is
  no Mypy dependency or configuration in `pyproject.toml`.
- **Measured baseline:** `uv run mypy .` could not sync locked dependencies
  because PyPI DNS was unavailable. The review's `uv run --no-sync mypy .`
  reports 30 environment or baseline diagnostics, with no code-shape/type
  errors in the new direct-template logic. A prior run with the project
  interpreter using
  `mypy --python-executable .venv/bin/python src/scarf tests` reported five
  baseline diagnostics and has not been rerun on this diff.
- **Scope:** The prior five project diagnostics were an untyped `ntc_templates`
  import at `src/scarf/result.py:5`, three bytes-interpolation diagnostics in
  `src/scarf/device.py` and `src/scarf/application.py`, and an untyped fixture
  in `tests/test_application_targets.py`. The direct TextFSM import at
  `src/scarf/result.py:7` has a narrow `import-untyped` ignore because TextFSM
  does not publish type stubs.
- **Reason:** Mypy is not a development dependency and the project has no
  checked-path configuration, so `uv run` does not select the project
  interpreter for Mypy.
- **Risk:** Type errors can go undetected, while the global Mypy invocation
  mixes project diagnostics with environment and dependency errors.
- **Compensating checks:** The `Result.parse(template=...)` test checks the
  direct parser's record shape. Pytest and Ruff provide no equivalent static
  type check; no clean project Mypy run is available.
- **Owner and removal condition:** Scarf maintainers. Add Mypy as a development
  dependency, configure `[tool.mypy]` in `pyproject.toml` to check `src/scarf`
  and `tests`, and resolve the baseline and current project diagnostics without
  broad ignores. Remove this exception when `uv run mypy src/scarf tests` uses
  the project environment and completes without errors.

## Ruff formatting failures

- **Tool and check:** `uv run ruff check .` and `uv run ruff format --check .`.
- **Measured baseline:** The required `uv run` checks could not sync locked
  dependencies because PyPI DNS was unavailable. With `--no-sync`, Ruff lint
  passes and the format check fails for `src/scarf/application.py`,
  `src/scarf/cli.py`, `src/scarf/device.py`, `src/scarf/settings.py`,
  `src/scarf/utils.py`, and `tests/test_device_copy.py`.
- The changed sections in `src/scarf/device.py` and all of
  `src/scarf/split.py` and `tests/test_split.py` are formatted. The remaining
  `device.py` format findings are in existing baseline sections.
- **Scope:** Formatting in the six listed files.
- **Reason:** Existing formatting findings remain in those source files.
- **Risk:** The format check does not pass, making style regressions in those
  paths harder to spot.
- **Compensating checks:** Continue running the pytest suite and reviewing
  changes to the affected paths; `src/scarf/split.py` and
  `tests/test_split.py` pass the format check.
- **Owner and removal condition:** Scarf maintainers. Format the six listed
  files, then rerun `uv run ruff format --check .`. Remove this exception
  when both Ruff checks pass.
