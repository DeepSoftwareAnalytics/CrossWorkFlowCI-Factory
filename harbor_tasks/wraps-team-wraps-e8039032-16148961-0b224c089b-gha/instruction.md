# Repair the failing CI checks in wraps-team/wraps

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test-web** — `.github/workflows/test.yml` · Job ID `126312223263` · **success**

- **lint** — `.github/workflows/test.yml` · Job ID `126312223509` · **success**

- **test-packages** — `.github/workflows/test.yml` · Job ID `126312223551` · **success**

- **test-db** — `.github/workflows/test.yml` · Job ID `126312223578` · **success**

- **baseline** — `.github/workflows/test.yml` · Job ID `126312223589` · **failure** · Full log `/ci_context/logs/126312223589.log`

- **test-api** — `.github/workflows/test.yml` · Job ID `126312223594` · **success**

- **test-scripts** — `.github/workflows/test.yml` · Job ID `126312223609` · **success**

- **test (24.x)** — `.github/workflows/test.yml` · Job ID `126312223630` · **success**

- **selfhost-smoke** — `.github/workflows/test.yml` · Job ID `126312223691` · **success**

- **test (22.x)** — `.github/workflows/test.yml` · Job ID `126312223822` · **success**

- **test-auth** — `.github/workflows/test.yml` · Job ID `126312223895` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

