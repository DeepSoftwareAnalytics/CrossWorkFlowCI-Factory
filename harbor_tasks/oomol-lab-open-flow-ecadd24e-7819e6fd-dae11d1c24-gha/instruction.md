# Repair the failing CI checks in oomol-lab/open-flow

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/ci.yaml` · Job ID `124164906794` · **success**

- **quality** — `.github/workflows/ci.yaml` · Job ID `124164906812` · **success**

- **server** — `.github/workflows/ci.yaml` · Job ID `124164983256` · **success**

- **server_image** — `.github/workflows/ci.yaml` · Job ID `124164983261` · **success**

- **package** — `.github/workflows/ci.yaml` · Job ID `124164983405` · **success**

- **command** — `.github/workflows/ci.yaml` · Job ID `124164983459` · **failure** · Full log `/ci_context/logs/124164983459.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

