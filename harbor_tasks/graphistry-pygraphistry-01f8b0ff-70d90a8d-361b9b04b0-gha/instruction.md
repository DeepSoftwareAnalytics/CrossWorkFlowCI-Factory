# Repair the failing CI checks in graphistry/pygraphistry

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **no-plans-in-repo** — `.github/workflows/ci.yml` · Job ID `149161765566` · **success**

- **gpu-gate-audit** — `.github/workflows/ci.yml` · Job ID `149161766060` · **success**

- **changes** — `.github/workflows/ci.yml` · Job ID `149161766233` · **success**

- **schema-artifacts** — `.github/workflows/ci.yml` · Job ID `149161900491` · **success**

- **docs-latex-unicode-guard** — `.github/workflows/ci.yml` · Job ID `149161900557` · **success**

- **check-rtd-lockfile** — `.github/workflows/ci.yml` · Job ID `149161900623` · **success**

- **generate-lockfiles** — `.github/workflows/ci.yml` · Job ID `149161900632` · **success**

- **test-readme** — `.github/workflows/ci.yml` · Job ID `149161900644` · **success**

- **check-spark-lockfile** — `.github/workflows/ci.yml` · Job ID `149161904338` · **skipped**

- **cypher-frontend-surface-guard** — `.github/workflows/ci.yml` · Job ID `149161904578` · **skipped**

- **python-pyright (py3.12)** — `.github/workflows/ci.yml` · Job ID `149162002827` · **success**

- **test-networkx-scipy-policy (nx-lower-scipy, py3.8)** — `.github/workflows/ci.yml` · Job ID `149162002933` · **success**

- **test-networkx-scipy-policy (nx-upper-scipy, py3.12)** — `.github/workflows/ci.yml` · Job ID `149162002940` · **success**

- **test-cpu-backend-doc-examples** — `.github/workflows/ci.yml` · Job ID `149162002949` · **success**

- **test-networkx-scipy-policy (nx-lower-no-scipy, py3.8)** — `.github/workflows/ci.yml` · Job ID `149162002980` · **success**

- **test-cpu-graph-plugins** — `.github/workflows/ci.yml` · Job ID `149162003006` · **failure** · Full log `/ci_context/logs/149162003006.log`

- **python-lint-types (3.13)** — `.github/workflows/ci.yml` · Job ID `149162003088` · **success**

- **python-lint-types (3.12)** — `.github/workflows/ci.yml` · Job ID `149162003090` · **success**

- **python-lint-types (3.11)** — `.github/workflows/ci.yml` · Job ID `149162003117` · **success**

- **python-lint-types (3.9)** — `.github/workflows/ci.yml` · Job ID `149162003124` · **success**

- **python-lint-types (3.10)** — `.github/workflows/ci.yml` · Job ID `149162003136` · **success**

- **python-lint-types (3.14)** — `.github/workflows/ci.yml` · Job ID `149162003137` · **success**

- **python-lint-types (3.8)** — `.github/workflows/ci.yml` · Job ID `149162003139` · **success**

- **gfql-benchmarks** — `.github/workflows/ci.yml` · Job ID `149162005780` · **skipped**

- **cypher-frontend-strict-typing (py3.12)** — `.github/workflows/ci.yml` · Job ID `149162005998` · **skipped**

- **cypher-frontend-differential-parity (py3.12)** — `.github/workflows/ci.yml` · Job ID `149162006026` · **skipped**

- **test-minimal-python (3.14)** — `.github/workflows/ci.yml` · Job ID `149162648670` · **cancelled**

- **test-docs** — `.github/workflows/ci.yml` · Job ID `149162648682` · **success**

- **test-minimal-python (3.8)** — `.github/workflows/ci.yml` · Job ID `149162648688` · **failure** · Full log `/ci_context/logs/149162648688.log`

- **test-gfql-core (3.12)** — `.github/workflows/ci.yml` · Job ID `149162648720` · **success**

- **test-gfql-core (3.14)** — `.github/workflows/ci.yml` · Job ID `149162648784` · **success**

- **gfql-route-manifest** — `.github/workflows/ci.yml` · Job ID `149162651552` · **skipped**

- **gfql-routes-off** — `.github/workflows/ci.yml` · Job ID `149162652156` · **skipped**

- **test-graphviz** — `.github/workflows/ci.yml` · Job ID `149163840922` · **skipped**

- **test-minimal-python-rest** — `.github/workflows/ci.yml` · Job ID `149163840951` · **skipped**

- **test-dgl-cpu** — `.github/workflows/ci.yml` · Job ID `149163841034` · **skipped**

- **tck-gfql** — `.github/workflows/ci.yml` · Job ID `149163841052` · **skipped**

- **cypher-frontend-ci-gates** — `.github/workflows/ci.yml` · Job ID `149163841103` · **skipped**

- **test-neo4j** — `.github/workflows/ci.yml` · Job ID `149163841174` · **skipped**

- **test-build** — `.github/workflows/ci.yml` · Job ID `149163841276` · **skipped**

- **test-pandas-compat-gfql (${{ matrix.label }}, py${{ matrix.python-version }})** — `.github/workflows/ci.yml` · Job ID `149163841488` · **skipped**

- **test-core-python** — `.github/workflows/ci.yml` · Job ID `149163841513` · **skipped**

- **test-polars** — `.github/workflows/ci.yml` · Job ID `149163841611` · **skipped**

- **test-pandas-compat (${{ matrix.label }}, py${{ matrix.python-version }})** — `.github/workflows/ci.yml` · Job ID `149163842036` · **skipped**

- **changed-line-coverage** — `.github/workflows/ci.yml` · Job ID `149174383932` · **failure** · Full log `/ci_context/logs/149174383932.log`

- **test-core-umap** — `.github/workflows/ci.yml` · Job ID `149174386073` · **skipped**

- **test-spark** — `.github/workflows/ci.yml` · Job ID `149174386156` · **skipped**

- **test-full-ai** — `.github/workflows/ci.yml` · Job ID `149174386874` · **skipped**

- **ci-required** — `.github/workflows/ci.yml` · Job ID `149174593092` · **failure** · Full log `/ci_context/logs/149174593092.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

