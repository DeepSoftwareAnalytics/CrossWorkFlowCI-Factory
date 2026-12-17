# Repair the failing CI checks in Fei-Craft/DS-Bot

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Detect changed areas** — `.github/workflows/test.yml` · Job ID `142879467944` · **success**

- **Leak scan** — `.github/workflows/test.yml` · Job ID `142879817999` · **success**

- **Browser tests (ubuntu-latest)** — `.github/workflows/test.yml` · Job ID `142879818007` · **success**

- **ubuntu-latest · Node 24 (1/3)** — `.github/workflows/test.yml` · Job ID `142879818071` · **success**

- **ubuntu-latest · Node 24 (2/3)** — `.github/workflows/test.yml` · Job ID `142879818155` · **success**

- **ubuntu-latest · Node 24 (3/3)** — `.github/workflows/test.yml` · Job ID `142879818170` · **success**

- **Desktop app profile** — `.github/workflows/test.yml` · Job ID `142879818215` · **failure** · Full log `/ci_context/logs/142879818215.log`

- **Mobile app typecheck** — `.github/workflows/test.yml` · Job ID `142879818624` · **success**

- **windows-latest · Node 24 (shard ${{ matrix.shard }}/4)** — `.github/workflows/test.yml` · Job ID `142879820788` · **skipped**

- **Phone link and Relay Server** — `.github/workflows/test.yml` · Job ID `142879821534` · **skipped**

- **ubuntu-latest · Node 22** — `.github/workflows/test.yml` · Job ID `142879822079` · **skipped**

- **Desktop app unit tests (Windows)** — `.github/workflows/test.yml` · Job ID `142879822436` · **skipped**

- **Release milestone gate** — `.github/workflows/test.yml` · Job ID `142879822528` · **skipped**

- **Docker startup and data migration** — `.github/workflows/test.yml` · Job ID `142881081030` · **skipped**

- **Test result** — `.github/workflows/test.yml` · Job ID `142881924748` · **failure** · Full log `/ci_context/logs/142881924748.log`

- **Publish Docker image** — `.github/workflows/test.yml` · Job ID `142882003488` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

