# Repair the failing CI checks in framerslab/safeos

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Web app tests** — `.github/workflows/ci.yml` · Job ID `130912560554` · **failure** · Full log `/ci_context/logs/130912560554.log`

- **Server type check and lint** — `.github/workflows/ci.yml` · Job ID `130912560836` · **success**

- **Server tests** — `.github/workflows/ci.yml` · Job ID `130912560860` · **failure** · Full log `/ci_context/logs/130912560860.log`

- **Web app type check and lint** — `.github/workflows/ci.yml` · Job ID `130912560884` · **failure** · Full log `/ci_context/logs/130912560884.log`

- **Server build** — `.github/workflows/ci.yml` · Job ID `130912560920` · **success**

- **Account form pictures** — `.github/workflows/ci.yml` · Job ID `130912561000` · **success**

- **Compose ports** — `.github/workflows/ci.yml` · Job ID `130912561011` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

