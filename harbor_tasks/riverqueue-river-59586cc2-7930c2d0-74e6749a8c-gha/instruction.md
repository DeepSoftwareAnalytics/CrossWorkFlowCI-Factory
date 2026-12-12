# Repair the failing CI checks in riverqueue/river

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **benchmark (1.27, 17)** — `.github/workflows/ci.yaml` · Job ID `116955279891` · **success**

- **build_and_test_sqlite (1.27, race)** — `.github/workflows/ci.yaml` · Job ID `116955280123` · **success**

- **lint** — `.github/workflows/ci.yaml` · Job ID `116955280133` · **success**

- **build_and_test_mysql** — `.github/workflows/ci.yaml` · Job ID `116955280177` · **success**

- **build_and_test (1.27, 16)** — `.github/workflows/ci.yaml` · Job ID `116955280229` · **failure** · Full log `/ci_context/logs/116955280229.log`

- **build_and_test_sqlite (1.26)** — `.github/workflows/ci.yaml` · Job ID `116955280230` · **success**

- **submodule_check** — `.github/workflows/ci.yaml` · Job ID `116955280239` · **success**

- **migration_and_sqlc_verify** — `.github/workflows/ci.yaml` · Job ID `116955280241` · **success**

- **build_and_test (1.27, 18, race)** — `.github/workflows/ci.yaml` · Job ID `116955280244` · **success**

- **build_and_test (1.27, 14)** — `.github/workflows/ci.yaml` · Job ID `116955280260` · **success**

- **build_and_test (1.26, 18)** — `.github/workflows/ci.yaml` · Job ID `116955280384` · **success**

- **cli (windows-latest)** — `.github/workflows/ci.yaml` · Job ID `116955280417` · **success**

- **cli (ubuntu-latest)** — `.github/workflows/ci.yaml` · Job ID `116955280454` · **success**

- **build_and_test (1.27, 17)** — `.github/workflows/ci.yaml` · Job ID `116955280468` · **success**

- **build_and_test (1.27, 15)** — `.github/workflows/ci.yaml` · Job ID `116955280519` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

