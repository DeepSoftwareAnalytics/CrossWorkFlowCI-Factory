# Repair the failing CI checks in pyauth/pywarp

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Python 3.12** — `.github/workflows/ci.yml` · Job ID `145884426131` · **failure** · Full log `/ci_context/logs/145884426131.log`

- **Python 3.14** — `.github/workflows/ci.yml` · Job ID `145884426274` · **failure** · Full log `/ci_context/logs/145884426274.log`

- **Python 3.11** — `.github/workflows/ci.yml` · Job ID `145884426310` · **failure** · Full log `/ci_context/logs/145884426310.log`

- **Python 3.13** — `.github/workflows/ci.yml` · Job ID `145884426337` · **failure** · Full log `/ci_context/logs/145884426337.log`

- **Python 3.15** — `.github/workflows/ci.yml` · Job ID `145884426342` · **failure** · Full log `/ci_context/logs/145884426342.log`

- **ruff** — `.github/workflows/ci.yml` · Job ID `145884426346` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

