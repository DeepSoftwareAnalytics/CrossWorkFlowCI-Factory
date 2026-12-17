# Repair the failing CI checks in BibliothecaDAO/eternum

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **scope** — `.github/workflows/validation.yml` · Job ID `114437646972` · **success**

- **static / knip** — `.github/workflows/validation.yml` · Job ID `114437647118` · **success**

- **terrain / gallery** — `.github/workflows/validation.yml` · Job ID `114437677691` · **success**

- **runtime / sandbox-proxy** — `.github/workflows/validation.yml` · Job ID `114437677732` · **success**

- **herald / history-and-stream** — `.github/workflows/validation.yml` · Job ID `114437677734` · **success**

- **services / workers** — `.github/workflows/validation.yml` · Job ID `114437677735` · **success**

- **client / test-client** — `.github/workflows/validation.yml` · Job ID `114437677746` · **failure** · Full log `/ci_context/logs/114437677746.log`

- **services / portal** — `.github/workflows/validation.yml` · Job ID `114437677759` · **success**

- **runtime / harness** — `.github/workflows/validation.yml` · Job ID `114437677766` · **success**

- **runtime / runner** — `.github/workflows/validation.yml` · Job ID `114437677768` · **success**

- **native / native-provider** — `.github/workflows/validation.yml` · Job ID `114437677774` · **success**

- **native / player-account** — `.github/workflows/validation.yml` · Job ID `114437677781` · **success**

- **native / native-deployer** — `.github/workflows/validation.yml` · Job ID `114437677822` · **success**

- **mmr / test-mmr** — `.github/workflows/validation.yml` · Job ID `114437677824` · **success**

- **contract_scripts / runtime-tests** — `.github/workflows/validation.yml` · Job ID `114437677840` · **success**

- **native / native-stamping** — `.github/workflows/validation.yml` · Job ID `114437677844` · **success**

- **amm / test-ammv2** — `.github/workflows/validation.yml` · Job ID `114437677879` · **success**

- **season_pass / test-season-pass** — `.github/workflows/validation.yml` · Job ID `114437677891` · **success**

- **collectibles / test-collectibles** — `.github/workflows/validation.yml` · Job ID `114437677934` · **success**

- **validation** — `.github/workflows/validation.yml` · Job ID `114438641258` · **failure** · Full log `/ci_context/logs/114438641258.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

