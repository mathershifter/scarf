# Quality exceptions

## Locked-environment checks unavailable

- **Tool and check:** `uv sync --locked`, followed by the locked-environment
  Ruff, Mypy, pytest, and coverage checks.
- **Measured result:** The available Python 3.12.13 environment passes all 110
  tests at 97.74% line coverage. Ruff lint and format checks pass. Mypy 2.4.0
  reports no issues across 26 source and test files when pointed at the
  available project interpreter. `uv build` also succeeds.
- **Environment:** `uv sync --locked` resolves the 30 locked packages and
  builds Scarf, but cannot download `typing-inspection==0.4.5` because PyPI DNS
  lookup fails. Mypy is configured in `pyproject.toml` but is not yet a dev
  dependency in `pyproject.toml` or `uv.lock`.
- **Scope:** Reproducible installation of the locked environment and execution
  of the quality gates from that environment.
- **Reason:** Package retrieval currently fails with a DNS error. The attempt
  to add Mypy as a dev dependency failed for the same reason.
- **Risk:** Passing checks were run with the existing project interpreter and
  an externally installed Mypy, so they do not establish that the committed
  lockfile can create an environment containing every quality tool.
- **Compensating checks:** The available environment passes the full test and
  coverage command, Ruff lint and format, configured Mypy checks, and package
  build. A local stub under `typings/ntc_templates/` gives the untyped runtime
  dependency a checked interface at Scarf's adapter boundary.
- **Owner and removal condition:** Scarf maintainers. When PyPI is reachable,
  add Mypy to the dev dependency group with `uv`, synchronize the lockfile, run
  `uv sync --locked`, and rerun all quality gates using `uv run`. Remove this
  exception when those locked-environment commands pass.
