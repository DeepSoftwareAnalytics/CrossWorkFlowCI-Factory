# Repair the failing CI checks in visgl/loaders.gl

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **website-build (22)** — `.github/workflows/test.yml` · Job ID `116254536037` · **success**

- **Build** — `.github/workflows/test.yml` · Job ID `116254536306` · **failure** · Full log `/ci_context/logs/116254536306.log`

- **Affected hermetic slow tests** — `.github/workflows/test.yml` · Job ID `116255412764` · **skipped**

- **External service smoke tests** — `.github/workflows/test.yml` · Job ID `116255412840` · **skipped**

- **Tile converter tests** — `.github/workflows/test.yml` · Job ID `116255412850` · **skipped**

- **Tests (Node ${{ matrix.node-version }} - ${{ matrix.scope }})** — `.github/workflows/test.yml` · Job ID `116255413250` · **skipped**

- **Merge and check coverage** — `.github/workflows/test.yml` · Job ID `116255413823` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

