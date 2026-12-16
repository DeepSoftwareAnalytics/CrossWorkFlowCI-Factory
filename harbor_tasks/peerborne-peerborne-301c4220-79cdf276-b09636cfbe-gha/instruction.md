# Repair the failing CI checks in peerborne/peerborne

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **examples** — `.github/workflows/ci.yml` · Job ID `141736908312` · **failure** · Full log `/ci_context/logs/141736908312.log`

- **Formal counterexample controls** — `.github/workflows/ci.yml` · Job ID `141736908448` · **success**

- **relay-test** — `.github/workflows/ci.yml` · Job ID `141736908491` · **success**

- **test (index)** — `.github/workflows/ci.yml` · Job ID `141736908528` · **success**

- **typecheck** — `.github/workflows/ci.yml` · Job ID `141736908542` · **success**

- **peerborne-cross-nat** — `.github/workflows/ci.yml` · Job ID `141736908547` · **success**

- **test (vue)** — `.github/workflows/ci.yml` · Job ID `141736908560` · **success**

- **Technical verification (diagnostic)** — `.github/workflows/ci.yml` · Job ID `141736908606` · **success**

- **frontend-integrations** — `.github/workflows/ci.yml` · Job ID `141736908623` · **success**

- **integration** — `.github/workflows/ci.yml` · Job ID `141736908629` · **success**

- **test (tanstack-db)** — `.github/workflows/ci.yml` · Job ID `141736908653` · **success**

- **Formal production proofs** — `.github/workflows/ci.yml` · Job ID `141736908663` · **success**

- **test (core)** — `.github/workflows/ci.yml` · Job ID `141736908672` · **success**

- **nat-traversal** — `.github/workflows/ci.yml` · Job ID `141736908678` · **success**

- **Convergence simulation** — `.github/workflows/ci.yml` · Job ID `141736908689` · **failure** · Full log `/ci_context/logs/141736908689.log`

- **test (yjs)** — `.github/workflows/ci.yml` · Job ID `141736908702` · **success**

- **test (react)** — `.github/workflows/ci.yml` · Job ID `141736908711` · **failure** · Full log `/ci_context/logs/141736908711.log`

- **test (svelte)** — `.github/workflows/ci.yml` · Job ID `141736908788` · **success**

- **test (redux)** — `.github/workflows/ci.yml` · Job ID `141736908797` · **success**

- **test (loro)** — `.github/workflows/ci.yml` · Job ID `141736908803` · **success**

- **test (store)** — `.github/workflows/ci.yml` · Job ID `141736908810` · **success**

- **benchmark** — `.github/workflows/ci.yml` · Job ID `141736908842` · **success**

- **test (automerge)** — `.github/workflows/ci.yml` · Job ID `141736908851` · **success**

- **Formal policy verification** — `.github/workflows/ci.yml` · Job ID `141750309411` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

