# Repair the failing CI checks in dominikwilkowski/cfonts

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Lint** — `.github/workflows/testing.yml` · Job ID `145251678530` · **success**

- **Package (22)** — `.github/workflows/testing.yml` · Job ID `145251679113` · **success**

- **Test (macos-15, msrv)** — `.github/workflows/testing.yml` · Job ID `145251679136` · **failure** · Full log `/ci_context/logs/145251679136.log`

- **Test (macos-15, stable)** — `.github/workflows/testing.yml` · Job ID `145251679191` · **failure** · Full log `/ci_context/logs/145251679191.log`

- **Test (ubuntu-24.04, stable)** — `.github/workflows/testing.yml` · Job ID `145251679286` · **failure** · Full log `/ci_context/logs/145251679286.log`

- **Test (windows-2025, stable)** — `.github/workflows/testing.yml` · Job ID `145251679334` · **failure** · Full log `/ci_context/logs/145251679334.log`

- **Package (24)** — `.github/workflows/testing.yml` · Job ID `145251679412` · **success**

- **Test (windows-2025, msrv)** — `.github/workflows/testing.yml` · Job ID `145251679443` · **failure** · Full log `/ci_context/logs/145251679443.log`

- **Test (ubuntu-24.04, msrv)** — `.github/workflows/testing.yml` · Job ID `145251679571` · **failure** · Full log `/ci_context/logs/145251679571.log`

- **Coverage** — `.github/workflows/testing.yml` · Job ID `145253236488` · **skipped**

- **Deploy browser example** — `.github/workflows/testing.yml` · Job ID `145253237701` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

