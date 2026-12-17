# Repair the failing CI checks in architect9331/MaaPetit

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Detect changed paths** — `.github/workflows/ci.yml` · Job ID `153646372517` · **success**

- **Python & Manifest Checks** — `.github/workflows/ci.yml` · Job ID `153646447042` · **success**

- **Preflight & Manifest Checks** — `.github/workflows/ci.yml` · Job ID `153646447262` · **success**

- **Client Typecheck & Build** — `.github/workflows/ci.yml` · Job ID `153646447322` · **failure** · Full log `/ci_context/logs/153646447322.log`

- **matrix.name** — `.github/workflows/ci.yml` · Job ID `153646451406` · **skipped**

- **CI Gate** — `.github/workflows/ci.yml` · Job ID `153648553095` · **failure** · Full log `/ci_context/logs/153648553095.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

