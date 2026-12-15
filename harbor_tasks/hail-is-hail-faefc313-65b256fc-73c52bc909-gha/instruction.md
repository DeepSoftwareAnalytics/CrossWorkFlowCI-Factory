# Repair the failing CI checks in hail-is/hail

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Test GCP AR cleanup policies** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151769685026` · **success**

- **Check services** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151769685654` · **success**

- **Test auth** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151769685747` · **success**

- **Test CI unit** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151769685881` · **success**

- **Check UI** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151769686099` · **failure** · Full log `/ci_context/logs/151769686099.log`

- **Test batch unit** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151769686231` · **success**

- **Check hail fast** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151769686281` · **success**

- **Test CI envoy** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151769686389` · **success**

- **Check pip requirements** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151769686460` · **success**

- **Gate** — `.github/workflows/static-and-unit-tests.yml` · Job ID `151774726794` · **failure** · Full log `/ci_context/logs/151774726794.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

