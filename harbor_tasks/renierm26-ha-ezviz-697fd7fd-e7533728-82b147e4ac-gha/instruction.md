# Repair the failing CI checks in RenierM26/ha-ezviz

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **scope** — `.github/workflows/ci.yaml` · Job ID `145952572621` · **success**

- **Repository configuration** — `.github/workflows/ci.yaml` · Job ID `145952572937` · **success**

- **Real HA inventory and push contract (2026.11.3)** — `.github/workflows/ci.yaml` · Job ID `145952616740` · **success**

- **Native HA hardening (2026.12.0)** — `.github/workflows/ci.yaml` · Job ID `145952616774` · **success**

- **SDK candidate (native, HA 2026.12.0)** — `.github/workflows/ci.yaml` · Job ID `145952616779` · **success**

- **lint-test** — `.github/workflows/ci.yaml` · Job ID `145952616789` · **success**

- **SDK candidate (native, HA 2026.11.3)** — `.github/workflows/ci.yaml` · Job ID `145952616797` · **success**

- **SDK candidate (acceptance, HA 2026.11.3)** — `.github/workflows/ci.yaml` · Job ID `145952616801` · **success**

- **Native HA hardening (2026.11.3)** — `.github/workflows/ci.yaml` · Job ID `145952616808` · **success**

- **hacs / hacs** — `.github/workflows/ci.yaml` · Job ID `145952616955` · **success**

- **hassfest / hassfest** — `.github/workflows/ci.yaml` · Job ID `145952616986` · **success**

- **core-policy / core-policy** — `.github/workflows/ci.yaml` · Job ID `145952617091` · **failure** · Full log `/ci_context/logs/145952617091.log`

- **Merge gate** — `.github/workflows/ci.yaml` · Job ID `145953152365` · **failure** · Full log `/ci_context/logs/145953152365.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

