# Repair the failing CI checks in soypat/lneto

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **lint** — `.github/workflows/ci.yaml` · Job ID `145390690748` · **failure** · Full log `/ci_context/logs/145390690748.log`

- **build** — `.github/workflows/ci.yaml` · Job ID `145390691002` · **success**

- **test** — `.github/workflows/ci.yaml` · Job ID `145390854909` · **failure** · Full log `/ci_context/logs/145390854909.log`

- **race** — `.github/workflows/ci.yaml` · Job ID `145390855129` · **failure** · Full log `/ci_context/logs/145390855129.log`

- **memci** — `.github/workflows/ci.yaml` · Job ID `145391146346` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

