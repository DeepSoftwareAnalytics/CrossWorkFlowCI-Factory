# Repair the failing CI checks in crucible-security/crucible

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Lint & Type Check (3.13)** — `.github/workflows/ci.yml` · Job ID `121093181092` · **cancelled**

- **Lint & Type Check (3.10)** — `.github/workflows/ci.yml` · Job ID `121093181224` · **cancelled**

- **Lint & Type Check (3.12)** — `.github/workflows/ci.yml` · Job ID `121093181232` · **cancelled**

- **Test Suite (ubuntu-latest, 3.12)** — `.github/workflows/ci.yml` · Job ID `121093181234` · **cancelled**

- **Test Suite (macos-latest, 3.11)** — `.github/workflows/ci.yml` · Job ID `121093181236` · **cancelled**

- **Test Suite (ubuntu-latest, 3.11)** — `.github/workflows/ci.yml` · Job ID `121093181237` · **cancelled**

- **Test Suite (macos-latest, 3.13)** — `.github/workflows/ci.yml` · Job ID `121093181247` · **cancelled**

- **Test Suite (ubuntu-latest, 3.10)** — `.github/workflows/ci.yml` · Job ID `121093181259` · **cancelled**

- **Test Suite (windows-latest, 3.10)** — `.github/workflows/ci.yml` · Job ID `121093181284` · **cancelled**

- **Test Suite (windows-latest, 3.11)** — `.github/workflows/ci.yml` · Job ID `121093181304` · **cancelled**

- **Test Suite (macos-latest, 3.10)** — `.github/workflows/ci.yml` · Job ID `121093181311` · **cancelled**

- **Test Suite (windows-latest, 3.13)** — `.github/workflows/ci.yml` · Job ID `121093181334` · **cancelled**

- **Test Suite (ubuntu-latest, 3.13)** — `.github/workflows/ci.yml` · Job ID `121093181337` · **failure** · Full log `/ci_context/logs/121093181337.log`

- **Test Suite (macos-latest, 3.12)** — `.github/workflows/ci.yml` · Job ID `121093181341` · **cancelled**

- **Test Suite (windows-latest, 3.12)** — `.github/workflows/ci.yml` · Job ID `121093181358` · **cancelled**

- **Lint & Type Check (3.11)** — `.github/workflows/ci.yml` · Job ID `121093181362` · **failure** · Full log `/ci_context/logs/121093181362.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

