# Repair the failing CI checks in mingzi206-gh/GemBridge

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Optional [office] Suite (Python 3.12)** — `.github/workflows/ci.yml` · Job ID `148889588232` · **success**

- **E2E (macos-latest)** — `.github/workflows/ci.yml` · Job ID `148889588555` · **success**

- **E2E (windows-latest)** — `.github/workflows/ci.yml` · Job ID `148889588576` · **success**

- **E2E (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `148889588616` · **success**

- **Unit & Lint (Python 3.13)** — `.github/workflows/ci.yml` · Job ID `148889588674` · **failure** · Full log `/ci_context/logs/148889588674.log`

- **Unit & Lint (Python 3.11)** — `.github/workflows/ci.yml` · Job ID `148889588754` · **failure** · Full log `/ci_context/logs/148889588754.log`

- **Unit & Lint (Python 3.12)** — `.github/workflows/ci.yml` · Job ID `148889588925` · **failure** · Full log `/ci_context/logs/148889588925.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

