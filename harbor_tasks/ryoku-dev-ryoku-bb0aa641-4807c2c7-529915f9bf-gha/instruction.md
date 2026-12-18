# Repair the failing CI checks in Ryoku-dev/ryoku

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **store backend (catalogue providers)** — `.github/workflows/go-unit-tests.yml` · Job ID `150169073864` · **success**

- **ryoku CLI (update/doctor/materialize)** — `.github/workflows/go-unit-tests.yml` · Job ID `150169074267` · **success**

- **installer choices (ryoku-installerplan)** — `.github/workflows/go-unit-tests.yml` · Job ID `150169074281` · **success**

- **hub backend** — `.github/workflows/go-unit-tests.yml` · Job ID `150169074332` · **success**

- **ryoget download engine** — `.github/workflows/go-unit-tests.yml` · Job ID `150169074396` · **success**

- **shell IPC daemon** — `.github/workflows/go-unit-tests.yml` · Job ID `150169074425` · **success**

- **shell installer (binary parity)** — `.github/workflows/go-unit-tests.yml` · Job ID `150169074510` · **success**

- **browser extension CRX3 packer** — `.github/workflows/go-unit-tests.yml` · Job ID `150169074543` · **success**

- **window-manager seam (ryoku-wm)** — `.github/workflows/go-unit-tests.yml` · Job ID `150169074557` · **failure** · Full log `/ci_context/logs/150169074557.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

