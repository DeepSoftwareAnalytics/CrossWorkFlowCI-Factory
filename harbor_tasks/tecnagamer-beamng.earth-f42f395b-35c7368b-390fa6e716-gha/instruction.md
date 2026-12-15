# Repair the failing CI checks in TecnaGamer/BeamNG.Earth

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **wxrelay crate (ubuntu-22.04)** — `.github/workflows/quality.yml` · Job ID `149845617147` · **success**

- **radio crate (ubuntu-22.04)** — `.github/workflows/quality.yml` · Job ID `149845617443` · **success**

- **earthfast unit tests** — `.github/workflows/quality.yml` · Job ID `149845617506` · **success**

- **regression (windows-latest)** — `.github/workflows/quality.yml` · Job ID `149845617532` · **failure** · Full log `/ci_context/logs/149845617532.log`

- **wxrelay crate (windows-latest)** — `.github/workflows/quality.yml` · Job ID `149845617550` · **success**

- **wxrelay crate (ubuntu-24.04-arm)** — `.github/workflows/quality.yml` · Job ID `149845617564` · **success**

- **regression (ubuntu-22.04)** — `.github/workflows/quality.yml` · Job ID `149845617689` · **failure** · Full log `/ci_context/logs/149845617689.log`

- **radio crate (windows-latest)** — `.github/workflows/quality.yml` · Job ID `149845617704` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

