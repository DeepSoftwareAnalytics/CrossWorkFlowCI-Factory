# Repair the failing CI checks in BibliothecaDAO/eternum

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **scope** — `.github/workflows/validation.yml` · Job ID `113814677732` · **success**

- **static / knip** — `.github/workflows/validation.yml` · Job ID `113814677921` · **success**

- **herald / history-and-stream** — `.github/workflows/validation.yml` · Job ID `113814750217` · **success**

- **native / randomness-protocol** — `.github/workflows/validation.yml` · Job ID `113814750254` · **success**

- **amm / test-ammv2** — `.github/workflows/validation.yml` · Job ID `113814750295` · **success**

- **services / portal** — `.github/workflows/validation.yml` · Job ID `113814750317` · **success**

- **collectibles / test-collectibles** — `.github/workflows/validation.yml` · Job ID `113814750324` · **success**

- **mmr / test-mmr** — `.github/workflows/validation.yml` · Job ID `113814750328` · **success**

- **terrain / gallery** — `.github/workflows/validation.yml` · Job ID `113814750332` · **success**

- **client / test-client** — `.github/workflows/validation.yml` · Job ID `113814750343` · **failure** · Full log `/ci_context/logs/113814750343.log`

- **services / workers** — `.github/workflows/validation.yml` · Job ID `113814750344` · **success**

- **native / gateway** — `.github/workflows/validation.yml` · Job ID `113814750347` · **success**

- **season_pass / test-season-pass** — `.github/workflows/validation.yml` · Job ID `113814750397` · **success**

- **native / native-provider** — `.github/workflows/validation.yml` · Job ID `113814750402` · **success**

- **native / player-account** — `.github/workflows/validation.yml` · Job ID `113814750419` · **success**

- **runtime / harness** — `.github/workflows/validation.yml` · Job ID `113814750429` · **success**

- **runtime / runner** — `.github/workflows/validation.yml` · Job ID `113814750454` · **success**

- **native / native-deployer** — `.github/workflows/validation.yml` · Job ID `113814750506` · **success**

- **runtime / sandbox-proxy** — `.github/workflows/validation.yml` · Job ID `113814750540` · **success**

- **contract_scripts / runtime-tests** — `.github/workflows/validation.yml` · Job ID `113814750581` · **success**

- **validation** — `.github/workflows/validation.yml` · Job ID `113816970657` · **failure** · Full log `/ci_context/logs/113816970657.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

