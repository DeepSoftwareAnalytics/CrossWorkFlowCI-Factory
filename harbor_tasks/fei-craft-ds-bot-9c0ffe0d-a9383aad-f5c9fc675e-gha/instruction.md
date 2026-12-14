# Repair the failing CI checks in Fei-Craft/DS-Bot

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Detect changed areas** — `.github/workflows/test.yml` · Job ID `145947865766` · **success**

- **Browser tests (ubuntu-latest)** — `.github/workflows/test.yml` · Job ID `145948000096` · **success**

- **Leak scan** — `.github/workflows/test.yml` · Job ID `145948000097` · **success**

- **ubuntu-latest · Node 24 (2/3)** — `.github/workflows/test.yml` · Job ID `145948000168` · **success**

- **ubuntu-latest · Node 24 (3/3)** — `.github/workflows/test.yml` · Job ID `145948000177` · **success**

- **Desktop app profile** — `.github/workflows/test.yml` · Job ID `145948000184` · **failure** · Full log `/ci_context/logs/145948000184.log`

- **ubuntu-latest · Node 24 (1/3)** — `.github/workflows/test.yml` · Job ID `145948000199` · **success**

- **Phone link and Relay Server** — `.github/workflows/test.yml` · Job ID `145948001187` · **skipped**

- **Mobile app typecheck** — `.github/workflows/test.yml` · Job ID `145948001227` · **skipped**

- **Desktop app unit tests (Windows)** — `.github/workflows/test.yml` · Job ID `145948001259` · **skipped**

- **Release milestone gate** — `.github/workflows/test.yml` · Job ID `145948001330` · **skipped**

- **ubuntu-latest · Node 22** — `.github/workflows/test.yml` · Job ID `145948001417` · **skipped**

- **windows-latest · Node 24 (shard ${{ matrix.shard }}/4)** — `.github/workflows/test.yml` · Job ID `145948001674` · **skipped**

- **Cloud Auth Worker** — `.github/workflows/test.yml` · Job ID `145948001980` · **skipped**

- **Docker startup and data migration** — `.github/workflows/test.yml` · Job ID `145948626826` · **skipped**

- **Test result** — `.github/workflows/test.yml` · Job ID `145948690521` · **failure** · Full log `/ci_context/logs/145948690521.log`

- **Publish Docker image** — `.github/workflows/test.yml` · Job ID `145948725415` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

