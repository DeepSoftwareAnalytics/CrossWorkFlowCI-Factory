# Repair the failing CI checks in navet-app/navet

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **impact** — `.github/workflows/ci.yml` · Job ID `106091831515` · **success**

- **tier-2-blocking-app-contracts** — `.github/workflows/ci.yml` · Job ID `106091867940` · **success**

- **quality** — `.github/workflows/ci.yml` · Job ID `106091867950` · **success**

- **standalone-docker-smoke** — `.github/workflows/ci.yml` · Job ID `106091867971` · **success**

- **tier-3-broad-regression** — `.github/workflows/ci.yml` · Job ID `106091867991` · **failure** · Full log `/ci_context/logs/106091867991.log`

- **tier-1-release-critical / Validate add-on runtime (aarch64)** — `.github/workflows/ci.yml` · Job ID `106091868056` · **success**

- **tier-1-release-critical / Validate add-on runtime (amd64)** — `.github/workflows/ci.yml` · Job ID `106091868072` · **success**

- **tier-1-release-critical / Run Release Safety Checks** — `.github/workflows/ci.yml` · Job ID `106091868083` · **success**

- **Responsive visual review** — `.github/workflows/ci.yml` · Job ID `106092514809` · **success**

- **Product review gate** — `.github/workflows/ci.yml` · Job ID `106092684144` · **failure** · Full log `/ci_context/logs/106092684144.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

