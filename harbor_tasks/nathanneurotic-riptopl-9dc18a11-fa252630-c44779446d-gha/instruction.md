# Repair the failing CI checks in NathanNeurotic/RiptOPL

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **udpfs-host-tests** — `.github/workflows/flavours.yml` · Job ID `149780021090` · **success**

- **bdm-host-tests** — `.github/workflows/flavours.yml` · Job ID `149780021395` · **success**

- **build-flavour** — `.github/workflows/flavours.yml` · Job ID `149780021403` · **success**

- **popstarter-ilink-driver** — `.github/workflows/flavours.yml` · Job ID `149780021423` · **success**

- **release-notes-tests** — `.github/workflows/flavours.yml` · Job ID `149780021459` · **success**

- **site-sync-host-tests** — `.github/workflows/flavours.yml` · Job ID `149780021463` · **success**

- **apa-safety-host-tests** — `.github/workflows/flavours.yml` · Job ID `149780021502` · **success**

- **migration-parity-host-tests** — `.github/workflows/flavours.yml` · Job ID `149780021597` · **failure** · Full log `/ci_context/logs/149780021597.log`

- **ra-host-tests** — `.github/workflows/flavours.yml` · Job ID `149780021621` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

