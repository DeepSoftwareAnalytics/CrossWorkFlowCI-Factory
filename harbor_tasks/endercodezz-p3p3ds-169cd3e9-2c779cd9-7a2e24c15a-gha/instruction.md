# Repair the failing CI checks in endercodezz/P3P3DS

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Sanitizers (ASan, LSan, UBSan)** — `.github/workflows/ci.yml` · Job ID `150726104570` · **failure** · Full log `/ci_context/logs/150726104570.log`

- **New 3DS runtime (devkitARM)** — `.github/workflows/ci.yml` · Job ID `150726104897` · **success**

- **Linux host build + tests** — `.github/workflows/ci.yml` · Job ID `150726104902` · **success**

- **CPK tool (Rust, windows-2022)** — `.github/workflows/ci.yml` · Job ID `150726104903` · **success**

- **texpack (Rust)** — `.github/workflows/ci.yml` · Job ID `150726104943` · **success**

- **Windows host build + tests** — `.github/workflows/ci.yml` · Job ID `150726104946` · **success**

- **CPK tool (Rust, ubuntu-24.04)** — `.github/workflows/ci.yml` · Job ID `150726104986` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

