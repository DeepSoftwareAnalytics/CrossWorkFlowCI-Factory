# Repair the failing CI checks in architect9331/MaaPetit

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Detect changed paths** — `.github/workflows/ci.yml` · Job ID `151868014079` · **success**

- **Client Typecheck & Build** — `.github/workflows/ci.yml` · Job ID `151868092429` · **failure** · Full log `/ci_context/logs/151868092429.log`

- **Preflight & Manifest Checks** — `.github/workflows/ci.yml` · Job ID `151868092530` · **success**

- **Python & Manifest Checks** — `.github/workflows/ci.yml` · Job ID `151868092534` · **success**

- **matrix.name** — `.github/workflows/ci.yml` · Job ID `151868094840` · **skipped**

- **CI Gate** — `.github/workflows/ci.yml` · Job ID `151869763046` · **failure** · Full log `/ci_context/logs/151869763046.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

