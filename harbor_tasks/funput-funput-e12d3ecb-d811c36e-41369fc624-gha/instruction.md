# Repair the failing CI checks in Funput/Funput

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **rust** — `.github/workflows/ci.yml` · Job ID `117065010413` · **failure** · Full log `/ci_context/logs/117065010413.log`

- **linux-common** — `.github/workflows/ci.yml` · Job ID `117065010686` · **success**

- **shell-line-budget** — `.github/workflows/ci.yml` · Job ID `117065010782` · **success**

- **cargo-deny** — `.github/workflows/ci.yml` · Job ID `117065010939` · **success**

- **windows-store-submit** — `.github/workflows/ci.yml` · Job ID `117065010961` · **success**

- **changes** — `.github/workflows/ci.yml` · Job ID `117065011013` · **success**

- **settings-gtk** — `.github/workflows/ci.yml` · Job ID `117065011195` · **success**

- **installer-scripts** — `.github/workflows/ci.yml` · Job ID `117065011232` · **success**

- **ios-release-signing** — `.github/workflows/ci.yml` · Job ID `117065011311` · **success**

- **android** — `.github/workflows/ci.yml` · Job ID `117065043625` · **success**

- **windows** — `.github/workflows/ci.yml` · Job ID `117065043660` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

