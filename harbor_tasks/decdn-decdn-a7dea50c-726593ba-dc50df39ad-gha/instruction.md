# Repair the failing CI checks in decdn/decdn

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **packaging** — `.github/workflows/ci.yml` · Job ID `109559670324` · **success**

- **detect changes** — `.github/workflows/ci.yml` · Job ID `109559670748` · **success**

- **PR title** — `.github/workflows/ci.yml` · Job ID `109559670810` · **success**

- **rustfmt** — `.github/workflows/ci.yml` · Job ID `109559737714` · **success**

- **clippy** — `.github/workflows/ci.yml` · Job ID `109559737732` · **success**

- **public API snapshot** — `.github/workflows/ci.yml` · Job ID `109559737783` · **failure** · Full log `/ci_context/logs/109559737783.log`

- **doctest** — `.github/workflows/ci.yml` · Job ID `109559737881` · **success**

- **cargo doc** — `.github/workflows/ci.yml` · Job ID `109559737899` · **success**

- **anvil e2e (settlement)** — `.github/workflows/ci.yml` · Job ID `109559738016` · **success**

- **cargo deny** — `.github/workflows/ci.yml` · Job ID `109559738212` · **success**

- **test** — `.github/workflows/ci.yml` · Job ID `109559738232` · **success**

- **ed25519 vectors** — `.github/workflows/ci.yml` · Job ID `109559738282` · **success**

- **windows (aarch64-pc-windows-msvc)** — `.github/workflows/ci.yml` · Job ID `109559738355` · **success**

- **anvil e2e (journeys)** — `.github/workflows/ci.yml` · Job ID `109559738479` · **success**

- **windows (x86_64-pc-windows-msvc)** — `.github/workflows/ci.yml` · Job ID `109559738730` · **success**

- **solidity aderyn** — `.github/workflows/ci.yml` · Job ID `109559739325` · **skipped**

- **markdownlint** — `.github/workflows/ci.yml` · Job ID `109559739833` · **skipped**

- **solidity solhint** — `.github/workflows/ci.yml` · Job ID `109559739910` · **skipped**

- **solidity build+test** — `.github/workflows/ci.yml` · Job ID `109559739956` · **skipped**

- **docker build** — `.github/workflows/ci.yml` · Job ID `109559739991` · **skipped**

- **CI tooling tests** — `.github/workflows/ci.yml` · Job ID `109559740023` · **skipped**

- **solidity coverage** — `.github/workflows/ci.yml` · Job ID `109559740630` · **skipped**

- **solidity slither** — `.github/workflows/ci.yml` · Job ID `109559740636` · **skipped**

- **solidity fmt** — `.github/workflows/ci.yml` · Job ID `109559741022` · **skipped**

- **solidity fork test** — `.github/workflows/ci.yml` · Job ID `109559741060` · **skipped**

- **ADR book check** — `.github/workflows/ci.yml` · Job ID `109559741566` · **skipped**

- **CI success** — `.github/workflows/ci.yml` · Job ID `109563063074` · **failure** · Full log `/ci_context/logs/109563063074.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

