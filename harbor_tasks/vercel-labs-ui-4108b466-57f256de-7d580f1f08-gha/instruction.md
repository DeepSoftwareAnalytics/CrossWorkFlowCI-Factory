# Repair the failing CI checks in vercel-labs/ui

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Plan** — `.github/workflows/ci.yml` · Job ID `140646476461` · **success**

- **Unit tests** — `.github/workflows/ci.yml` · Job ID `140646519952` · **failure** · Full log `/ci_context/logs/140646519952.log`

- **Plan affected specs** — `.github/workflows/ci.yml` · Job ID `140646519980` · **success**

- **Lint and typecheck** — `.github/workflows/ci.yml` · Job ID `140646519981` · **failure** · Full log `/ci_context/logs/140646519981.log`

- **Browser build** — `.github/workflows/ci.yml` · Job ID `140646519994` · **success**

- **Build and size** — `.github/workflows/ci.yml` · Job ID `140646520008` · **success**

- **Playwright report** — `.github/workflows/ci.yml` · Job ID `140646522210` · **skipped**

- **Docs tests** — `.github/workflows/ci.yml` · Job ID `140646522840` · **skipped**

- **Playwright ${{ matrix.engine }} ${{ matrix.shard }}/${{ matrix.shards }}** — `.github/workflows/ci.yml` · Job ID `140646523117` · **skipped**

- **Playwright affected specs 2/5** — `.github/workflows/ci.yml` · Job ID `140646817258` · **success**

- **Playwright affected specs 5/5** — `.github/workflows/ci.yml` · Job ID `140646817434` · **success**

- **Playwright affected specs 1/5** — `.github/workflows/ci.yml` · Job ID `140646817466` · **success**

- **Playwright affected specs 4/5** — `.github/workflows/ci.yml` · Job ID `140646817471` · **success**

- **Playwright affected specs 3/5** — `.github/workflows/ci.yml` · Job ID `140646818005` · **success**

- **CI passed** — `.github/workflows/ci.yml` · Job ID `140650408965` · **failure** · Full log `/ci_context/logs/140650408965.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

