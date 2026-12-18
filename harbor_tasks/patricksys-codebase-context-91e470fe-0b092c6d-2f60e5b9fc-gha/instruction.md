# Repair the failing CI checks in PatrickSys/codebase-context

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Functional Tests (24)** — `.github/workflows/test.yml` · Job ID `150242676811` · **failure** · Full log `/ci_context/logs/150242676811.log`

- **Quality Checks** — `.github/workflows/test.yml` · Job ID `150242677034` · **success**

- **Functional Tests (22)** — `.github/workflows/test.yml` · Job ID `150242677207` · **cancelled**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

