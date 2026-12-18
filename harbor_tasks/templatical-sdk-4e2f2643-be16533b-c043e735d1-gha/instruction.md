# Repair the failing CI checks in templatical/sdk

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **lint** — `.github/workflows/ci.yml` · Job ID `146043566853` · **success**

- **typecheck** — `.github/workflows/ci.yml` · Job ID `146043567037` · **success**

- **build** — `.github/workflows/ci.yml` · Job ID `146043894687` · **success**

- **webpack-consumer** — `.github/workflows/ci.yml` · Job ID `146044356841` · **success**

- **test** — `.github/workflows/ci.yml` · Job ID `146044356853` · **failure** · Full log `/ci_context/logs/146044356853.log`

- **e2e-consumer** — `.github/workflows/ci.yml` · Job ID `146044356886` · **success**

- **e2e (1)** — `.github/workflows/ci.yml` · Job ID `146044356900` · **success**

- **examples (sveltekit)** — `.github/workflows/ci.yml` · Job ID `146044356946` · **success**

- **e2e (2)** — `.github/workflows/ci.yml` · Job ID `146044356956` · **success**

- **e2e (3)** — `.github/workflows/ci.yml` · Job ID `146044356962` · **success**

- **examples (react-vite)** — `.github/workflows/ci.yml` · Job ID `146044356965` · **success**

- **examples (nextjs)** — `.github/workflows/ci.yml` · Job ID `146044356976` · **success**

- **examples (nuxt)** — `.github/workflows/ci.yml` · Job ID `146044357049` · **success**

- **examples (countdown-image)** — `.github/workflows/ci.yml` · Job ID `146044357055` · **success**

- **examples (react-router)** — `.github/workflows/ci.yml` · Job ID `146044357071` · **success**

- **e2e-report** — `.github/workflows/ci.yml` · Job ID `146047152284` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

