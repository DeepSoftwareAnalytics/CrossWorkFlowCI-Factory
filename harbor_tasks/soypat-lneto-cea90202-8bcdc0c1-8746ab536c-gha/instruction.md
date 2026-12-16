# Repair the failing CI checks in soypat/lneto

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **build** — `.github/workflows/ci.yaml` · Job ID `111865580714` · **success**

- **lint** — `.github/workflows/ci.yaml` · Job ID `111865580900` · **success**

- **race** — `.github/workflows/ci.yaml` · Job ID `111865668305` · **failure** · Full log `/ci_context/logs/111865668305.log`

- **test** — `.github/workflows/ci.yaml` · Job ID `111865668395` · **failure** · Full log `/ci_context/logs/111865668395.log`

- **memci** — `.github/workflows/ci.yaml` · Job ID `111865904956` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

