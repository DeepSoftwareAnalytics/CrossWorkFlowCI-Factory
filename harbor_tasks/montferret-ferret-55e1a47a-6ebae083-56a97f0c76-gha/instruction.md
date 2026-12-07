# Repair the failing CI checks in MontFerret/ferret

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Build (1.27)** — `.github/workflows/build.yml` · Job ID `103477734849` · **success**

- **Build (1.25)** — `.github/workflows/build.yml` · Job ID `103477734883` · **success**

- **Static Analysis** — `.github/workflows/build.yml` · Job ID `103477734893` · **success**

- **Security Tests** — `.github/workflows/build.yml` · Job ID `103477734901` · **success**

- **Build (1.26)** — `.github/workflows/build.yml` · Job ID `103477734916` · **success**

- **Race Tests** — `.github/workflows/build.yml` · Job ID `103477734951` · **failure** · Full log `/ci_context/logs/103477734951.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

