# Repair the failing CI checks in IvanLi-CN/tavily-hikari

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Brand Assets** — `.github/workflows/ci.yml` · Job ID `148936782304` · **success**

- **Backend Shard Plan** — `.github/workflows/ci.yml` · Job ID `148936782601` · **failure** · Full log `/ci_context/logs/148936782601.log`

- **Worktree Bootstrap Smoke** — `.github/workflows/ci.yml` · Job ID `148936782653` · **success**

- **PostgreSQL Write Paths** — `.github/workflows/ci.yml` · Job ID `148936782751` · **failure** · Full log `/ci_context/logs/148936782751.log`

- **Web Assets** — `.github/workflows/ci.yml` · Job ID `148936782758` · **success**

- **Frontend Checks** — `.github/workflows/ci.yml` · Job ID `148936782863` · **success**

- **Backend Tests** — `.github/workflows/ci.yml` · Job ID `148937880411` · **failure** · Full log `/ci_context/logs/148937880411.log`

- **Backend Test Lane (${{ matrix.lane.name }})** — `.github/workflows/ci.yml` · Job ID `148937881917` · **skipped**

- **Build (Release)** — `.github/workflows/ci.yml` · Job ID `148937930632` · **success**

- **Lint & Checks** — `.github/workflows/ci.yml` · Job ID `148937930663` · **success**

- **Version Layer Reuse** — `.github/workflows/ci.yml` · Job ID `148937930685` · **success**

- **Compose Smoke (ForwardAuth + Caddy)** — `.github/workflows/ci.yml` · Job ID `148943895939` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

