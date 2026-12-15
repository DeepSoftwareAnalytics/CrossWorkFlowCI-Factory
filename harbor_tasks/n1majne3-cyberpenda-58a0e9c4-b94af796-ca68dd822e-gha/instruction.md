# Repair the failing CI checks in n1majne3/CyberPenda

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/ci.yml` · Job ID `151061616378` · **success**

- **test-rest** — `.github/workflows/ci.yml` · Job ID `151061662122` · **failure** · Full log `/ci_context/logs/151061662122.log`

- **app-image** — `.github/workflows/ci.yml` · Job ID `151061662139` · **success**

- **test-daemon (0)** — `.github/workflows/ci.yml` · Job ID `151061662153` · **success**

- **web-browser** — `.github/workflows/ci.yml` · Job ID `151061662154` · **success**

- **concurrency** — `.github/workflows/ci.yml` · Job ID `151061662164` · **success**

- **formal-verification** — `.github/workflows/ci.yml` · Job ID `151061662166` · **success**

- **test-daemon (1)** — `.github/workflows/ci.yml` · Job ID `151061662174` · **success**

- **web** — `.github/workflows/ci.yml` · Job ID `151061662180` · **success**

- **windows-test** — `.github/workflows/ci.yml` · Job ID `151061662194` · **success**

- **windows-build** — `.github/workflows/ci.yml` · Job ID `151061662225` · **success**

- **smoke-sandbox-fgs** — `.github/workflows/ci.yml` · Job ID `151061663616` · **skipped**

- **docs-contracts** — `.github/workflows/ci.yml` · Job ID `151061663843` · **skipped**

- **ci-result** — `.github/workflows/ci.yml` · Job ID `151062306097` · **failure** · Full log `/ci_context/logs/151062306097.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

