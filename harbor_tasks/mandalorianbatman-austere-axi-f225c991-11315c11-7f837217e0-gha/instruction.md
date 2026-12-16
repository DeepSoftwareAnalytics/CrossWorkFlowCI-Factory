# Repair the failing CI checks in MandalorianBatman/austere-axi

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **browser** — `.github/workflows/ci.yml` · Job ID `143337769014` · **success**

- **docker** — `.github/workflows/ci.yml` · Job ID `143337769299` · **success**

- **test (windows-latest, node 24)** — `.github/workflows/ci.yml` · Job ID `143337769302` · **success**

- **test (ubuntu-latest, node 22)** — `.github/workflows/ci.yml` · Job ID `143337769396` · **success**

- **test (ubuntu-latest, node 26)** — `.github/workflows/ci.yml` · Job ID `143337769720` · **success**

- **test (ubuntu-latest, node 24)** — `.github/workflows/ci.yml` · Job ID `143337769759` · **failure** · Full log `/ci_context/logs/143337769759.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

