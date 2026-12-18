# Repair the failing CI checks in MacRimi/ProxMenux

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **installer-and-release** — `.github/workflows/test-features.yml` · Job ID `155091812336` · **success**

- **storage-retention** — `.github/workflows/test-features.yml` · Job ID `155091812686` · **failure** · Full log `/ci_context/logs/155091812686.log`

- **apprise-services (1.7.0)** — `.github/workflows/test-features.yml` · Job ID `155091812694` · **success**

- **guest-backups** — `.github/workflows/test-features.yml` · Job ID `155091812726` · **failure** · Full log `/ci_context/logs/155091812726.log`

- **ai-model-availability** — `.github/workflows/test-features.yml` · Job ID `155091812731` · **success**

- **disk-policy** — `.github/workflows/test-features.yml` · Job ID `155091812754` · **success**

- **static-files** — `.github/workflows/test-features.yml` · Job ID `155091812761` · **success**

- **registry-accounts** — `.github/workflows/test-features.yml` · Job ID `155091812773` · **success**

- **pbs (3.11)** — `.github/workflows/test-features.yml` · Job ID `155091812794` · **failure** · Full log `/ci_context/logs/155091812794.log`

- **nvidia-installer** — `.github/workflows/test-features.yml` · Job ID `155091812855` · **success**

- **native-image-import** — `.github/workflows/test-features.yml` · Job ID `155091812891` · **success**

- **network-topology** — `.github/workflows/test-features.yml` · Job ID `155091812924` · **success**

- **apprise-services (2.0.1)** — `.github/workflows/test-features.yml` · Job ID `155091812927` · **success**

- **pbs (3.13)** — `.github/workflows/test-features.yml` · Job ID `155091813107` · **failure** · Full log `/ci_context/logs/155091813107.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

