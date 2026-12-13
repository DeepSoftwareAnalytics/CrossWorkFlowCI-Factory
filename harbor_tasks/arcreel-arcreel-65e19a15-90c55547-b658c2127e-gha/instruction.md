# Repair the failing CI checks in ArcReel/ArcReel

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/test.yml` · Job ID `146684380426` · **success**

- **frontend-static** — `.github/workflows/test.yml` · Job ID `146684520869` · **success**

- **frontend-tests** — `.github/workflows/test.yml` · Job ID `146684520872` · **success**

- **postgres-compat (16)** — `.github/workflows/test.yml` · Job ID `146684520949` · **failure** · Full log `/ci_context/logs/146684520949.log`

- **backend-static** — `.github/workflows/test.yml` · Job ID `146684520988` · **success**

- **conventions** — `.github/workflows/test.yml` · Job ID `146684521006` · **success**

- **test-lint** — `.github/workflows/test.yml` · Job ID `146684521017` · **success**

- **Backend tests (unit)** — `.github/workflows/test.yml` · Job ID `146684521023` · **success**

- **Backend tests (catalog-core)** — `.github/workflows/test.yml` · Job ID `146684521084` · **success**

- **Backend tests (market-core)** — `.github/workflows/test.yml` · Job ID `146684521085` · **success**

- **Backend tests (integration)** — `.github/workflows/test.yml` · Job ID `146684521087` · **success**

- **E2E fixture freshness and determinism** — `.github/workflows/test.yml` · Job ID `146684522734` · **success**

- **docker-verify** — `.github/workflows/test.yml` · Job ID `146684523521` · **skipped**

- **website-checks** — `.github/workflows/test.yml` · Job ID `146684523930` · **skipped**

- **release-integrity** — `.github/workflows/test.yml` · Job ID `146684523961` · **skipped**

- **workflow-static** — `.github/workflows/test.yml` · Job ID `146684524337` · **skipped**

- **frontend-e2e (1/2)** — `.github/workflows/test.yml` · Job ID `146685953365` · **success**

- **frontend-e2e (2/2)** — `.github/workflows/test.yml` · Job ID `146685953390` · **success**

- **e2e-live** — `.github/workflows/test.yml` · Job ID `146685953475` · **success**

- **ci-required** — `.github/workflows/test.yml` · Job ID `146691076405` · **failure** · Full log `/ci_context/logs/146691076405.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

