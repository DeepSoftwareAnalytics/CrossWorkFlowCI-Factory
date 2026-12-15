# Repair the failing CI checks in gekichumai/dxrating

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Integration Tests** — `.github/workflows/backend.yml` · Job ID `148315980786` · **failure** · Full log `/ci_context/logs/148315980786.log`

- **Lint and Build** — `.github/workflows/backend.yml` · Job ID `148315981349` · **success**

- **Build Docker Image** — `.github/workflows/backend.yml` · Job ID `148315983926` · **skipped**

- **Deploy to Coolify** — `.github/workflows/backend.yml` · Job ID `148321318272` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

