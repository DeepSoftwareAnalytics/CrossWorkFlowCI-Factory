# Repair the failing CI checks in jeikl/JeikCode

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Supported subset (provider,tools,cc-hooks)** — `.github/workflows/portability.yml` · Job ID `122066005247` · **failure** · Full log `/ci_context/logs/122066005247.log`

- **Native libraries (ubuntu-latest)** — `.github/workflows/portability.yml` · Job ID `122066005435` · **failure** · Full log `/ci_context/logs/122066005435.log`

- **Native libraries (windows-latest)** — `.github/workflows/portability.yml` · Job ID `122066005561` · **failure** · Full log `/ci_context/logs/122066005561.log`

- **Supported subset (provider,tools)** — `.github/workflows/portability.yml` · Job ID `122066005576` · **failure** · Full log `/ci_context/logs/122066005576.log`

- **Native libraries (macos-latest)** — `.github/workflows/portability.yml` · Job ID `122066005588` · **failure** · Full log `/ci_context/logs/122066005588.log`

- **Beta portability result** — `.github/workflows/portability.yml` · Job ID `122067069124` · **failure** · Full log `/ci_context/logs/122067069124.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

