# Repair the failing CI checks in getsentry/junior

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **lint / workspace** — `.github/workflows/ci.yml` · Job ID `155300103965` · **success**

- **check / format** — `.github/workflows/ci.yml` · Job ID `155300104358` · **success**

- **changes / detect** — `.github/workflows/ci.yml` · Job ID `155300104397` · **success**

- **check / types** — `.github/workflows/ci.yml` · Job ID `155300236861` · **success**

- **test / dashboard** — `.github/workflows/ci.yml` · Job ID `155300236946` · **failure** · Full log `/ci_context/logs/155300236946.log`

- **build / packages** — `.github/workflows/ci.yml` · Job ID `155300237009` · **success**

- **test / dashboard e2e (4/4)** — `.github/workflows/ci.yml` · Job ID `155300237036` · **success**

- **test / dashboard e2e (1/4)** — `.github/workflows/ci.yml` · Job ID `155300237090` · **success**

- **test / dashboard e2e (3/4)** — `.github/workflows/ci.yml` · Job ID `155300237097` · **success**

- **test / dashboard e2e (2/4)** — `.github/workflows/ci.yml` · Job ID `155300237139` · **success**

- **check / release config** — `.github/workflows/ci.yml` · Job ID `155300239882` · **skipped**

- **test / plugins** — `.github/workflows/ci.yml` · Job ID `155300240001` · **skipped**

- **check / skills** — `.github/workflows/ci.yml` · Job ID `155300240107` · **skipped**

- **test / Workspace snapshot lifecycle** — `.github/workflows/ci.yml` · Job ID `155300240206` · **skipped**

- **test / eval harness** — `.github/workflows/ci.yml` · Job ID `155300240220` · **skipped**

- **build / example** — `.github/workflows/ci.yml` · Job ID `155300240955` · **skipped**

- **test / eval reporting** — `.github/workflows/ci.yml` · Job ID `155300241315` · **skipped**

- **check / docs** — `.github/workflows/ci.yml` · Job ID `155300241316` · **skipped**

- **lint / workflows** — `.github/workflows/ci.yml` · Job ID `155300241441` · **skipped**

- **test / junior ${{ matrix.suite }}${{ (((matrix.shard != '1/1') && format(' ({0})', matrix.shard)) || '') }}** — `.github/workflows/ci.yml` · Job ID `155300241470` · **skipped**

- **ios** — `.github/workflows/ci.yml` · Job ID `155300241478` · **skipped**

- **test / dashboard screenshots** — `.github/workflows/ci.yml` · Job ID `155303581508` · **success**

- **pack / release artifacts** — `.github/workflows/ci.yml` · Job ID `155303584910` · **skipped**

- **ci / required** — `.github/workflows/ci.yml` · Job ID `155304013280` · **failure** · Full log `/ci_context/logs/155304013280.log`

- **visual / dashboard** — `.github/workflows/ci.yml` · Job ID `155304013288` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

