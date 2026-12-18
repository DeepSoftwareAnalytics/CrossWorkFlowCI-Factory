# Repair the failing CI checks in flyteorg/flyte

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test (executor)** — `.github/workflows/go-tests.yml` · Job ID `143631407209` · **failure** · Full log `/ci_context/logs/143631407209.log`

- **test (runs)** — `.github/workflows/go-tests.yml` · Job ID `143631407362` · **success**

- **test (manager)** — `.github/workflows/go-tests.yml` · Job ID `143631407382` · **failure** · Full log `/ci_context/logs/143631407382.log`

- **test (flytecopilot)** — `.github/workflows/go-tests.yml` · Job ID `143631407450` · **failure** · Full log `/ci_context/logs/143631407450.log`

- **test (flyteplugins)** — `.github/workflows/go-tests.yml` · Job ID `143631407475` · **failure** · Full log `/ci_context/logs/143631407475.log`

- **test (dataproxy)** — `.github/workflows/go-tests.yml` · Job ID `143631407557` · **failure** · Full log `/ci_context/logs/143631407557.log`

- **test (runs-api-integration)** — `.github/workflows/go-tests.yml` · Job ID `143631407566` · **success**

- **test (flyteidl2)** — `.github/workflows/go-tests.yml` · Job ID `143631407567` · **success**

- **test (actions)** — `.github/workflows/go-tests.yml` · Job ID `143631407572` · **failure** · Full log `/ci_context/logs/143631407572.log`

- **test (flytestdlib)** — `.github/workflows/go-tests.yml` · Job ID `143631407585` · **failure** · Full log `/ci_context/logs/143631407585.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

