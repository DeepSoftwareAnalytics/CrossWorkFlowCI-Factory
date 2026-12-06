# Repair the failing CI checks in pydantic/monty

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test-python-coverage** — `.github/workflows/ci.yml` · Job ID `126758364211` · **success**

- **lint** — `.github/workflows/ci.yml` · Job ID `126758364532` · **success**

- **build Python worker (dev)** — `.github/workflows/ci.yml` · Job ID `126758364670` · **success**

- **test JS on ubuntu-latest - node@22** — `.github/workflows/ci.yml` · Job ID `126758364672` · **success**

- **build wasm** — `.github/workflows/ci.yml` · Job ID `126758364708` · **success**

- **test-rust** — `.github/workflows/ci.yml` · Job ID `126758364858` · **failure** · Full log `/ci_context/logs/126758364858.log`

- **test-rust-crates** — `.github/workflows/ci.yml` · Job ID `126758364881` · **success**

- **test rust on windows-latest** — `.github/workflows/ci.yml` · Job ID `126758364937` · **failure** · Full log `/ci_context/logs/126758364937.log`

- **miri** — `.github/workflows/ci.yml` · Job ID `126758364982` · **success**

- **build-sdist** — `.github/workflows/ci.yml` · Job ID `126758365008` · **success**

- **test JS on macos-latest - node@22** — `.github/workflows/ci.yml` · Job ID `126758365016` · **success**

- **test rust on macos-latest** — `.github/workflows/ci.yml` · Job ID `126758365020` · **failure** · Full log `/ci_context/logs/126758365020.log`

- **fuzz tokens_input_panic** — `.github/workflows/ci.yml` · Job ID `126758365141` · **success**

- **build Python worker (release)** — `.github/workflows/ci.yml` · Job ID `126758365157` · **success**

- **test JS on ubuntu-latest - node@20** — `.github/workflows/ci.yml` · Job ID `126758365177` · **success**

- **fuzz string_input_panic** — `.github/workflows/ci.yml` · Job ID `126758365200` · **success**

- **bench-test** — `.github/workflows/ci.yml` · Job ID `126758365224` · **success**

- **test JS on windows-latest - node@22** — `.github/workflows/ci.yml` · Job ID `126758365320` · **success**

- **test JS on windows-latest - node@20** — `.github/workflows/ci.yml` · Job ID `126758365517` · **success**

- **test JS on macos-latest - node@20** — `.github/workflows/ci.yml` · Job ID `126758365616` · **success**

- **build on ${{ matrix.os }} (${{ matrix.target }} - ${{ (matrix.manylinux || 'auto') }})** — `.github/workflows/ci.yml` · Job ID `126758367105` · **skipped**

- **build JS addon - ${{ matrix.settings.triple }}** — `.github/workflows/ci.yml` · Job ID `126758367246` · **skipped**

- **test build on ${{ matrix.target }}** — `.github/workflows/ci.yml` · Job ID `126758367889` · **skipped**

- **test build on ${{ matrix.os }}** — `.github/workflows/ci.yml` · Job ID `126758367924` · **skipped**

- **inspect-python-assets** — `.github/workflows/ci.yml` · Job ID `126759443767` · **skipped**

- **test browser** — `.github/workflows/ci.yml` · Job ID `126760589674` · **success**

- **assemble JS packages** — `.github/workflows/ci.yml` · Job ID `126760592618` · **skipped**

- **test packed JS package in browser** — `.github/workflows/ci.yml` · Job ID `126760593636` · **skipped**

- **test ${{ matrix.platform.triple }} JS package on node@${{ matrix.node }}** — `.github/workflows/ci.yml` · Job ID `126760594439` · **skipped**

- **test python 3.14t** — `.github/workflows/ci.yml` · Job ID `126764174780` · **success**

- **test python 3.10** — `.github/workflows/ci.yml` · Job ID `126764174791` · **success**

- **test python 3.12** — `.github/workflows/ci.yml` · Job ID `126764174796` · **success**

- **test python 3.13** — `.github/workflows/ci.yml` · Job ID `126764174830` · **success**

- **test python 3.11** — `.github/workflows/ci.yml` · Job ID `126764174884` · **success**

- **test python 3.14** — `.github/workflows/ci.yml` · Job ID `126764174987` · **success**

- **test python 3.15** — `.github/workflows/ci.yml` · Job ID `126764175043` · **success**

- **test python 3.15t** — `.github/workflows/ci.yml` · Job ID `126764175083` · **success**

- **coverage-upload** — `.github/workflows/ci.yml` · Job ID `126765456947` · **skipped**

- **check** — `.github/workflows/ci.yml` · Job ID `126778873742` · **failure** · Full log `/ci_context/logs/126778873742.log`

- **publish-docs** — `.github/workflows/ci.yml` · Job ID `126778936268` · **skipped**

- **Release to NPM** — `.github/workflows/ci.yml` · Job ID `126778937521` · **skipped**

- **release to crates.io** — `.github/workflows/ci.yml` · Job ID `126778937998` · **skipped**

- **release to PyPI** — `.github/workflows/ci.yml` · Job ID `126778938098` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

