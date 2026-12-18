# Quality exceptions

## Whole-project test coverage below 90%

- **Tool and check:** `pytest-cov` whole-project line coverage. The target is
  at least 90% total coverage.
- **Measured baseline:** After the merge on `docs/general-pass`, the tester
  reports 61.79% total coverage with 21 tests passing. The 90% threshold failed
  only because total coverage was below target.
- **Environment caveat:** The run used the main worktree's Python 3.12.13
  environment with `PYTHONPATH=src` because `uv` could not fetch a dependency.
  It was not run in this worktree's locked environment and may not be
  reproducible as-is.
- **Scope:** The whole `src/scarf` package remains below the target. The prior
  per-file report identified `src/scarf/utils.py` as uncovered and reported
  below-target coverage in `scanner.py`, `device.py`, `application.py`,
  `cli.py`, and `result.py`. Updated per-file percentages were not provided for
  the post-merge run.
- **Reason:** Existing tests leave substantial behavior in the listed modules
  untested. Dependency retrieval also prevented the tester from using the
  worktree's locked environment for this measurement.
- **Risk:** Regressions in uncovered paths may not be caught, and the reported
  percentage is not yet confirmed under the project's reproducible environment.
- **Compensating checks:** The reported run passed 21 tests, and the coverage
  gate failed only on the total percentage. Continue running the suite and
  reviewing changes to the affected modules, but these checks do not replace
  missing coverage or validate the locked environment.
- **Owner and removal condition:** Scarf maintainers. Restore a reproducible
  `uv sync --locked` environment, add focused tests for `utils.py` and the
  under-covered paths, and rerun coverage. Remove this exception once the
  whole-project line coverage is at least 90% in the locked environment.

Use this command to verify removal of the exception:

```sh
uv run pytest --cov=scarf --cov-report=term-missing --cov-report=xml --cov-fail-under=90
```

## Mypy diagnostics and project configuration

- **Tool and check:** Mypy type checking for `src/scarf` and `tests`. There is
  no Mypy dependency or configuration in `pyproject.toml`.
- **Measured baseline:** `uv run mypy .` falls through to globally installed
  Mypy and reports 24 missing-import/type errors. Running Mypy with the project
  interpreter using `mypy --python-executable .venv/bin/python src/scarf tests`
  reports five baseline diagnostics.
- **Scope:** The five project diagnostics are an untyped `ntc_templates`
  import at `src/scarf/result.py:4`, three bytes-interpolation diagnostics in
  `src/scarf/device.py` and `src/scarf/application.py`, and an untyped fixture
  in `tests/test_application_targets.py`.
- **Reason:** Mypy is not a development dependency and the project has no
  checked-path configuration, so `uv run` does not select the project
  interpreter for Mypy.
- **Risk:** Type errors can go undetected, while the global Mypy invocation
  produces dependency errors unrelated to a reproducible project check.
- **Compensating checks:** Pytest and Ruff checks provide no equivalent static
  type check; no clean project Mypy run is available.
- **Owner and removal condition:** Scarf maintainers. Add Mypy as a development
  dependency, configure `[tool.mypy]` in `pyproject.toml` to check `src/scarf`
  and `tests`, and resolve the five project diagnostics without broad ignores.
  Remove this exception when `uv run mypy src/scarf tests` uses the project
  environment and completes without errors.

## Ruff import-order and formatting failures

- **Tool and check:** `ruff check .` and `ruff format --check .`.
- **Measured baseline:** The reviewer reports an `I001` import-order finding at
  `src/scarf/scanner.py:17`. The format check fails for
  `src/scarf/application.py`, `src/scarf/cli.py`, `src/scarf/device.py`,
  `src/scarf/settings.py`, and `src/scarf/utils.py`.
- **Scope:** Import ordering in `scanner.py` and formatting in the five listed
  source files.
- **Reason:** The existing import-order and formatting findings have not been
  cleaned up.
- **Risk:** Ruff's lint and format checks do not pass, making style regressions
  in those paths harder to spot.
- **Compensating checks:** Continue running the pytest suite and reviewing
  changes to the affected paths. These do not replace clean Ruff results.
- **Owner and removal condition:** Scarf maintainers. Fix the `I001` finding,
  format the listed source files, then rerun both Ruff checks. Remove this
  exception when `uv run ruff check .` and `uv run ruff format --check .` pass.
