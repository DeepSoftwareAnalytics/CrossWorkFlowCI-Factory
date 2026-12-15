# Repair the failing CI checks in redis/redis

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test-ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `121544404640` · **failure** · Full log `/ci_context/logs/121544404640.log`

- **build-32bit** — `.github/workflows/ci.yml` · Job ID `121544404752` · **success**

- **build-macos-latest** — `.github/workflows/ci.yml` · Job ID `121544404802` · **success**

- **build-centos-jemalloc** — `.github/workflows/ci.yml` · Job ID `121544404815` · **success**

- **test-sanitizer-address** — `.github/workflows/ci.yml` · Job ID `121544404839` · **failure** · Full log `/ci_context/logs/121544404839.log`

- **build-old-chain-jemalloc** — `.github/workflows/ci.yml` · Job ID `121544404853` · **success**

- **build-libc-malloc** — `.github/workflows/ci.yml` · Job ID `121544405017` · **success**

- **build-debian-old** — `.github/workflows/ci.yml` · Job ID `121544405065` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

