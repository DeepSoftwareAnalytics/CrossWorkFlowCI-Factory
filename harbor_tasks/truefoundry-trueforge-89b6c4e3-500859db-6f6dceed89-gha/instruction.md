# Repair the failing CI checks in truefoundry/trueforge

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Test (Windows)** — `.github/workflows/ci.yml` · Job ID `131229322454` · **failure** · Full log `/ci_context/logs/131229322454.log`

- **Format, Typecheck, Lint and Build** — `.github/workflows/ci.yml` · Job ID `131229322904` · **failure** · Full log `/ci_context/logs/131229322904.log`

- **Detect Changes** — `.github/workflows/ci.yml` · Job ID `131229322917` · **success**

- **Migration Order** — `.github/workflows/ci.yml` · Job ID `131229322935` · **success**

- **Package (trueforge-ui)** — `.github/workflows/ci.yml` · Job ID `131229409653` · **success**

- **Package (assistant-ui-runtime)** — `.github/workflows/ci.yml` · Job ID `131229409694` · **failure** · Full log `/ci_context/logs/131229409694.log`

- **Package (frontend)** — `.github/workflows/ci.yml` · Job ID `131229409772` · **success**

- **Store Tests** — `.github/workflows/ci.yml` · Job ID `131229412146` · **skipped**

- **Helm Chart** — `.github/workflows/ci.yml` · Job ID `131229412740` · **skipped**

- **check** — `.github/workflows/ci.yml` · Job ID `131230846761` · **failure** · Full log `/ci_context/logs/131230846761.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

