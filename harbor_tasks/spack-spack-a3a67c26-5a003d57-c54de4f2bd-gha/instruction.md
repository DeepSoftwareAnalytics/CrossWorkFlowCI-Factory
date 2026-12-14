# Repair the failing CI checks in spack/spack

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/ci.yaml` · Job ID `114911806803` · **success**

- **import-check / import-check** — `.github/workflows/ci.yaml` · Job ID `114911859379` · **failure** · Full log `/ci_context/logs/114911859379.log`

- **prechecks / style** — `.github/workflows/ci.yaml` · Job ID `114911859805` · **failure** · Full log `/ci_context/logs/114911859805.log`

- **prechecks / validate** — `.github/workflows/ci.yaml` · Job ID `114911859854` · **success**

- **all-prechecks** — `.github/workflows/ci.yaml` · Job ID `114912016528` · **failure** · Full log `/ci_context/logs/114912016528.log`

- **all** — `.github/workflows/ci.yaml` · Job ID `114912017853` · **success**

- **bootstrap** — `.github/workflows/ci.yaml` · Job ID `114912018492` · **skipped**

- **unit-tests** — `.github/workflows/ci.yaml` · Job ID `114912019018` · **skipped**

- **coverage** — `.github/workflows/ci.yaml` · Job ID `114912019480` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

