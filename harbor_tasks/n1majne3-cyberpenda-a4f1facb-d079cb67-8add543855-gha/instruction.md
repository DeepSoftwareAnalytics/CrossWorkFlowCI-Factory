# Repair the failing CI checks in n1majne3/CyberPenda

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/ci.yml` · Job ID `141377512382` · **success**

- **concurrency** — `.github/workflows/ci.yml` · Job ID `141377554685` · **success**

- **windows-build** — `.github/workflows/ci.yml` · Job ID `141377554721` · **success**

- **windows-test** — `.github/workflows/ci.yml` · Job ID `141377554742` · **success**

- **web** — `.github/workflows/ci.yml` · Job ID `141377554743` · **success**

- **web-browser** — `.github/workflows/ci.yml` · Job ID `141377554746` · **success**

- **test-daemon (1)** — `.github/workflows/ci.yml` · Job ID `141377554751` · **success**

- **test-daemon (0)** — `.github/workflows/ci.yml` · Job ID `141377554754` · **success**

- **test-rest** — `.github/workflows/ci.yml` · Job ID `141377554788` · **failure** · Full log `/ci_context/logs/141377554788.log`

- **smoke-sandbox-fgs** — `.github/workflows/ci.yml` · Job ID `141377554829` · **success**

- **app-image** — `.github/workflows/ci.yml` · Job ID `141377554894` · **success**

- **docs-contracts** — `.github/workflows/ci.yml` · Job ID `141377556227` · **skipped**

- **ci-result** — `.github/workflows/ci.yml` · Job ID `141378263021` · **failure** · Full log `/ci_context/logs/141378263021.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

