# Repair the failing CI checks in GalaChain/sdk

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **CI** — `.github/workflows/test-on-push.yml` · Job ID `123575642016` · **failure** · Full log `/ci_context/logs/123575642016.log`

- **Ensure Docker cache** — `.github/workflows/test-on-push.yml` · Job ID `123575646768` · **success**

- **Chaincode template image check** — `.github/workflows/test-on-push.yml` · Job ID `123577021230` · **skipped**

- **Chaincode template E2E (REST API)** — `.github/workflows/test-on-push.yml` · Job ID `123577021796` · **skipped**

- **Chaincode template CI** — `.github/workflows/test-on-push.yml` · Job ID `123577022283` · **skipped**

- **Chaincode template E2E (Mocked client)** — `.github/workflows/test-on-push.yml` · Job ID `123577022418` · **skipped**

- **Chaincode template E2E (watch mode)** — `.github/workflows/test-on-push.yml` · Job ID `123577022619` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

