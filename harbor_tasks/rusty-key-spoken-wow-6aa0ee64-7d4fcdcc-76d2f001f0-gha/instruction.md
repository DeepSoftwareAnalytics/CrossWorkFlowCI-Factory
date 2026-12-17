# Repair the failing CI checks in rusty-key/spoken-wow

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Changed paths** — `.github/workflows/ci.yaml` · Job ID `153518374510` · **success**

- **Web** — `.github/workflows/ci.yaml` · Job ID `153518525671` · **failure** · Full log `/ci_context/logs/153518525671.log`

- **Quests pipeline (Python)** — `.github/workflows/ci.yaml` · Job ID `153518529285` · **skipped**

- **Addons (Lua)** — `.github/workflows/ci.yaml` · Job ID `153518530081` · **skipped**

- **Zones pipeline** — `.github/workflows/ci.yaml` · Job ID `153518530426` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

