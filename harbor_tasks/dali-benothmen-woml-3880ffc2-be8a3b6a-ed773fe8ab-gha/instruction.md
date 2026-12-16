# Repair the failing CI checks in dali-benothmen/woml

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Language frontend** — `.github/workflows/ci.yml` · Job ID `119454941674` · **success**

- **Process containment (windows-2022)** — `.github/workflows/ci.yml` · Job ID `119454942221` · **success**

- **Rust engine** — `.github/workflows/ci.yml` · Job ID `119454942222` · **failure** · Full log `/ci_context/logs/119454942222.log`

- **CLI and runtime journeys** — `.github/workflows/ci.yml` · Job ID `119454942228` · **failure** · Full log `/ci_context/logs/119454942228.log`

- **Compensation and cleanup (macos-15)** — `.github/workflows/ci.yml` · Job ID `119454942254` · **success**

- **Rich Plan Approvals (ubuntu-24.04)** — `.github/workflows/ci.yml` · Job ID `119454942316` · **success**

- **Process containment (ubuntu-24.04)** — `.github/workflows/ci.yml` · Job ID `119454942372` · **success**

- **Artifact filesystem (ubuntu-24.04)** — `.github/workflows/ci.yml` · Job ID `119454942382` · **success**

- **Lock authority (ubuntu-24.04)** — `.github/workflows/ci.yml` · Job ID `119454942397` · **failure** · Full log `/ci_context/logs/119454942397.log`

- **Rich Plan Approvals (windows-2022)** — `.github/workflows/ci.yml` · Job ID `119454942399` · **failure** · Full log `/ci_context/logs/119454942399.log`

- **Artifact filesystem (macos-15)** — `.github/workflows/ci.yml` · Job ID `119454942403` · **success**

- **Architecture separation** — `.github/workflows/ci.yml` · Job ID `119454942408` · **success**

- **Package contract** — `.github/workflows/ci.yml` · Job ID `119454942428` · **success**

- **Artifact filesystem (windows-2022)** — `.github/workflows/ci.yml` · Job ID `119454942461` · **success**

- **Lock authority (windows-2022)** — `.github/workflows/ci.yml` · Job ID `119454942474` · **failure** · Full log `/ci_context/logs/119454942474.log`

- **Process containment (macos-15)** — `.github/workflows/ci.yml` · Job ID `119454942489` · **success**

- **Compensation and cleanup (ubuntu-24.04)** — `.github/workflows/ci.yml` · Job ID `119454942504` · **success**

- **Compensation and cleanup (windows-2022)** — `.github/workflows/ci.yml` · Job ID `119454942510` · **success**

- **Lock authority (macos-15)** — `.github/workflows/ci.yml` · Job ID `119454942517` · **failure** · Full log `/ci_context/logs/119454942517.log`

- **Rich Plan Approvals (macos-15)** — `.github/workflows/ci.yml` · Job ID `119454942814` · **success**

- **Documentation and examples** — `.github/workflows/ci.yml` · Job ID `119454943034` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

