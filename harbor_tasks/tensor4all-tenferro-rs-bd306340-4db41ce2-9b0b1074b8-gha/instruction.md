# Repair the failing CI checks in tensor4all/tenferro-rs

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **single placement implementation** — `.github/workflows/ci.yml` · Job ID `151454319544` · **success**

- **Classify CI change** — `.github/workflows/ci.yml` · Job ID `151454319889` · **success**

- **rustfmt** — `.github/workflows/ci.yml` · Job ID `151454426121` · **success**

- **hdf5 adapter** — `.github/workflows/ci.yml` · Job ID `151454426125` · **failure** · Full log `/ci_context/logs/151454426125.log`

- **coverage** — `.github/workflows/ci.yml` · Job ID `151454426141` · **success**

- **clippy** — `.github/workflows/ci.yml` · Job ID `151454426150` · **failure** · Full log `/ci_context/logs/151454426150.log`

- **docs-site** — `.github/workflows/ci.yml` · Job ID `151454426178` · **success**

- **tensor core dependency boundary** — `.github/workflows/ci.yml` · Job ID `151454426192` · **success**

- **FFTW runtime provider** — `.github/workflows/ci.yml` · Job ID `151454426226` · **failure** · Full log `/ci_context/logs/151454426226.log`

- **CI configuration checks** — `.github/workflows/ci.yml` · Job ID `151454426501` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

