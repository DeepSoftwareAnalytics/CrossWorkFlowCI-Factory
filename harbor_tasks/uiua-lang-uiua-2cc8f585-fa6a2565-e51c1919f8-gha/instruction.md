# Repair the failing CI checks in uiua-lang/uiua

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test_bin** — `.github/workflows/validate.yml` · Job ID `139611867463` · **success**

- **clippy** — `.github/workflows/validate.yml` · Job ID `139611867798` · **success**

- **check_formatting** — `.github/workflows/validate.yml` · Job ID `139611867808` · **success**

- **test_site** — `.github/workflows/validate.yml` · Job ID `139611867832` · **failure** · Full log `/ci_context/logs/139611867832.log`

- **test_ffi** — `.github/workflows/validate.yml` · Job ID `139611868132` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

