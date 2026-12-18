# Quality exceptions

## Whole-project test coverage below 90%

- **Tool and check:** `pytest-cov` whole-project line coverage. The shared
  project target is at least 90% total coverage.
- **Measured baseline:** 61.79% total coverage, as reported by the tester.
- **Scope:** `src/scarf/utils.py` is uncovered. Coverage for
  `src/scarf/scanner.py`, `src/scarf/application.py`, and `src/scarf/device.py`
  is below the target. This exception applies only to the current coverage
  shortfall; it does not waive test execution or coverage of other paths.
- **Reason:** Existing tests do not exercise `utils.py` and leave behavior in
  the scanner, application, and device modules insufficiently covered.
- **Risk:** Regressions in uncovered code may not be caught by automated tests.
- **Compensating checks:** Continue running the existing pytest suite and
  review changes to the affected modules. These checks do not replace the
  missing coverage; no alternate coverage check is recorded.
- **Owner and removal condition:** Scarf maintainers. Add focused tests for
  `utils.py` and the uncovered behavior in the other listed modules, then remove
  this exception once the whole-project line coverage reaches at least 90%.

Use this command to measure coverage and verify removal of the exception:

```sh
uv run pytest --cov=scarf --cov-report=term-missing --cov-report=xml --cov-fail-under=90
```

## Mypy diagnostics and missing project configuration

- **Tool and check:** Mypy type checking for `src/scarf` and `tests`. There is
  no mypy configuration in `pyproject.toml` and no configured type-check gate.
- **Measured baseline:** `mypy --python-executable .venv/bin/python src/scarf tests`
  reports five diagnostics. `uv run mypy .` currently falls through to the
  globally installed Mypy because Mypy is not a project development dependency;
  that invocation reports 24 unresolved dependency/import errors and is not a
  reproducible project check.
- **Scope:** The diagnostics concern missing typing information from
  `ntc_templates`, bytes interpolation in `src/scarf/device.py` and
  `src/scarf/application.py`, and an untyped fixture under `tests/`.
- **Reason:** Mypy has not yet been configured as a project check, and these
  diagnostics have not been resolved.
- **Risk:** Type inconsistencies can remain undetected or the current
  diagnostics can mask new ones. Ruff and pytest do not provide equivalent
  static type checking.
- **Compensating checks:** Continue running pytest and Ruff for their
  respective checks. No clean mypy run is available as a compensating check.
- **Owner and removal condition:** Scarf maintainers. Add Mypy as a development
  dependency, configure `[tool.mypy]` in `pyproject.toml` to check `src/scarf`
  and `tests`, then resolve the five project diagnostics without broad ignores.
  Remove this exception when `uv run mypy src/scarf tests` uses the project
  environment and completes without errors.

## Ruff import-order and formatting failures

- **Tool and check:** `ruff check .` and `ruff format --check .`.
- **Measured baseline:** The reviewer reports one `I001` import-order finding
  at `src/scarf/scanner.py:17`. The format check reports failures in
  `src/scarf/application.py`, `src/scarf/cli.py`, `src/scarf/device.py`,
  `src/scarf/settings.py`, and `src/scarf/utils.py`.
- **Scope:** Import ordering in `src/scarf/scanner.py` and formatting in the
  five listed source files. These are reported as existing issues in files
  untouched by the current warning-filter change.
- **Reason:** Existing import-order and formatting debt has not been cleaned up.
- **Risk:** The Ruff lint and format checks do not pass, so new style issues
  could be less visible in those paths.
- **Compensating checks:** Continue running pytest and review diffs for the
  affected files. These checks do not substitute for clean Ruff results.
- **Owner and removal condition:** Scarf maintainers. Sort imports in
  `src/scarf/scanner.py`, format the listed files, then rerun both Ruff checks.
  Remove this exception when `uv run ruff check .` and
  `uv run ruff format --check .` both pass.
