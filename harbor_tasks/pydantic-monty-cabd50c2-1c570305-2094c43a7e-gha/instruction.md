# Repair the failing CI checks in pydantic/monty

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **build Python worker (release)** — `.github/workflows/ci.yml` · Job ID `137696057102` · **success**

- **test rust on macos-latest** — `.github/workflows/ci.yml` · Job ID `137696057537` · **success**

- **test-rust** — `.github/workflows/ci.yml` · Job ID `137696057582` · **failure** · Full log `/ci_context/logs/137696057582.log`

- **test-python-coverage** — `.github/workflows/ci.yml` · Job ID `137696057615` · **success**

- **build Python worker (dev)** — `.github/workflows/ci.yml` · Job ID `137696057629` · **success**

- **lint** — `.github/workflows/ci.yml` · Job ID `137696057633` · **failure** · Full log `/ci_context/logs/137696057633.log`

- **bench-test** — `.github/workflows/ci.yml` · Job ID `137696057660` · **success**

- **fuzz tokens_input_panic** — `.github/workflows/ci.yml` · Job ID `137696057670` · **success**

- **miri** — `.github/workflows/ci.yml` · Job ID `137696057694` · **success**

- **build-sdist** — `.github/workflows/ci.yml` · Job ID `137696057730` · **success**

- **test JS on ubuntu-latest - node@26** — `.github/workflows/ci.yml` · Job ID `137696057803` · **success**

- **build wasm** — `.github/workflows/ci.yml` · Job ID `137696057904` · **success**

- **test JS on ubuntu-latest - node@22** — `.github/workflows/ci.yml` · Job ID `137696057939` · **success**

- **fuzz string_input_panic** — `.github/workflows/ci.yml` · Job ID `137696057945` · **success**

- **test rust on windows-latest** — `.github/workflows/ci.yml` · Job ID `137696057953` · **success**

- **test-rust-crates** — `.github/workflows/ci.yml` · Job ID `137696058006` · **success**

- **test JS on windows-latest - node@24** — `.github/workflows/ci.yml` · Job ID `137696058066` · **success**

- **test JS on macos-latest - node@26** — `.github/workflows/ci.yml` · Job ID `137696058161` · **success**

- **test JS on macos-latest - node@22** — `.github/workflows/ci.yml` · Job ID `137696058197` · **success**

- **test JS on macos-latest - node@24** — `.github/workflows/ci.yml` · Job ID `137696058220` · **success**

- **test JS on windows-latest - node@22** — `.github/workflows/ci.yml` · Job ID `137696058246` · **success**

- **test JS on ubuntu-latest - node@24** — `.github/workflows/ci.yml` · Job ID `137696058361` · **success**

- **test JS on windows-latest - node@26** — `.github/workflows/ci.yml` · Job ID `137696058630` · **success**

- **build on ${{ matrix.os }} (${{ matrix.target }} - ${{ (matrix.manylinux || 'auto') }})** — `.github/workflows/ci.yml` · Job ID `137696059651` · **skipped**

- **test build on ${{ matrix.os }}** — `.github/workflows/ci.yml` · Job ID `137696060366` · **skipped**

- **test build on ${{ matrix.target }}** — `.github/workflows/ci.yml` · Job ID `137696061703` · **skipped**

- **build JS addon - ${{ matrix.settings.triple }}** — `.github/workflows/ci.yml` · Job ID `137696132195` · **skipped**

- **inspect-python-assets** — `.github/workflows/ci.yml` · Job ID `137696863279` · **skipped**

- **test python 3.13** — `.github/workflows/ci.yml` · Job ID `137700393126` · **success**

- **test python 3.12** — `.github/workflows/ci.yml` · Job ID `137700393127` · **success**

- **test python 3.15** — `.github/workflows/ci.yml` · Job ID `137700393190` · **success**

- **test python 3.15t** — `.github/workflows/ci.yml` · Job ID `137700393192` · **success**

- **test python 3.14t** — `.github/workflows/ci.yml` · Job ID `137700393304` · **success**

- **test python 3.14** — `.github/workflows/ci.yml` · Job ID `137700393313` · **success**

- **test python 3.11** — `.github/workflows/ci.yml` · Job ID `137700393348` · **success**

- **test browser** — `.github/workflows/ci.yml` · Job ID `137701014610` · **success**

- **test ${{ matrix.platform.triple }} JS package on node@${{ matrix.node }}** — `.github/workflows/ci.yml` · Job ID `137701017318` · **skipped**

- **test packed JS package in browser** — `.github/workflows/ci.yml` · Job ID `137701017681` · **skipped**

- **assemble JS packages** — `.github/workflows/ci.yml` · Job ID `137701017814` · **skipped**

- **coverage-upload** — `.github/workflows/ci.yml` · Job ID `137701995867` · **skipped**

- **check** — `.github/workflows/ci.yml` · Job ID `137703709400` · **failure** · Full log `/ci_context/logs/137703709400.log`

- **release to PyPI** — `.github/workflows/ci.yml` · Job ID `137703771094` · **skipped**

- **publish-docs** — `.github/workflows/ci.yml` · Job ID `137703771328` · **skipped**

- **release to crates.io** — `.github/workflows/ci.yml` · Job ID `137703771659` · **skipped**

- **Release to NPM** — `.github/workflows/ci.yml` · Job ID `137703772254` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

