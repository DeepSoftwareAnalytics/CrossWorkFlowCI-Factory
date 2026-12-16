# Repair the failing CI checks in vanilalatte03/codex-project-ops-template

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Python tests (ubuntu-latest)** — `.github/workflows/template-ci.yml` · Job ID `109863913686` · **failure** · Full log `/ci_context/logs/109863913686.log`

- **Python tests (macos-latest)** — `.github/workflows/template-ci.yml` · Job ID `109863913840` · **failure** · Full log `/ci_context/logs/109863913840.log`

- **Python tests (windows-latest)** — `.github/workflows/template-ci.yml` · Job ID `109863914010` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

