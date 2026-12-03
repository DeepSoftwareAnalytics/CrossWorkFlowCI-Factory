# Mining & Zero-Invalid-Task ("零错题") Synthesis Criteria

CrossWorkFlowCI-Factory mines and synthesizes **high-difficulty, low-signal-locality, offline-reproducible Linux CI/CD repair tasks** from public GitHub repositories via two complementary tracks.

---

## 1. Dual-Tier Acquisition Architecture

### Tier 1: Multi-Workflow GitHub Actions Repair-Pair Mining (`scan_workflow_runs.py`, `index_history.py`, `harvest.py`)

- **Path A (`path_a_pr`)**: Pull-request or feature-branch `failure -> fix -> success` commit pairs on the same workflow (`right_attempt == 1`), strictly excluding default-branch (`main`/`master`/`trunk`) push pairs and flaky reruns.
- **Path B (`path_b_streak_span`)**: Multi-commit repair streaks (`fail_streak >= 2`) capturing the full `F_1 -> S` span across iterative failed attempts.
- **Path C (`path_c_seesaw`)**: Cross-workflow seesaw episodes (`c_1`: W1 fails, W2 passes -> `c_2`: W1 fixed, W2 broken -> `c_3`: both W1 & W2 pass).

### Tier 2: Six-Gate Zero-Invalid-Task PR Backport & Bump-Shock Constructor (`pr_backport_harvester.py`)

Constructs causally airtight tasks from merged bugfix and toolchain-migration PRs:
1. **Paradigm 1 (`pr_test_gate_backport`)**: Partitions a merged bugfix PR into regression checks (`Δ_check`) and multi-file production repair (`Δ_fix`), constructing `wrong = base_sha ⊕ Δ_check` and `right = head_sha`.
2. **Paradigm 2 (`pr_toolchain_bump`)**: Partitions a real compiler/runtime/dependency migration PR into manifest/config bump (`Δ_bump`) and codebase adaptation (`Δ_fix`), constructing `wrong = base_sha ⊕ Δ_bump` and `right = head_sha`.

Every Tier-2 candidate must pass **all 6 Anti-Invalid-Task Gates**:
- **Gate 1 (Strict Non-Feature Intent)**: Accepts only bugfix/regression or toolchain/dependency migration PRs; rejects feature additions, refactors, docs, and chore PRs.
- **Gate 2 (File-Disjoint Partition & Exact Git Tree Commutativity)**: Proves `wrong ⊕ Δ_fix == right^{tree}` bit-for-bit with `effective_lines(Δ_fix) >= 20`.
- **Gate 3 (Zero New-Symbol / CLI-Flag Leak)**: Rejects any candidate where `Δ_check`/`Δ_bump` references any function, class, type, CLI flag, or constant newly introduced in `Δ_fix` and absent in `base_sha`.
- **Gate 4 (Multi-Workflow Scope & Offline Linux Plan Compilation)**: Compiles all applicable repository workflows via `workflow_scope` and `workflow_plan`.
- **Gate 5 (Offline Docker Dual-Tree Execution Probe)**: Executes `wrong` (`reward == 0` on a substantive build/test step) and `right` (`reward == 1` across all retained jobs) with `--network none`.
- **Gate 6 (Causal Multi-Hop & Fairness Audit)**: Verifies `fair_and_unambiguous == true` and a verified causal dependency chain of length `>= 3` (`len(dependency_chain) >= 3`).

---

## 2. Hard Noise, Flake, and Triviality Filters

- **Triviality Exclusion**: Rejects lint-only, formatting, spellcheck, changelog, label, coverage-upload, and single-hop mechanical edits.
- **Infrastructure Flake Exclusion**: Rejects HTTP 5xx/rate-limit errors, runner shutdowns, DNS/network timeouts, artifact upload/delete failures, and out-of-disk errors.
- **Patch & Multi-File Floor**: Requires `minimum_changed_files >= 3` and `minimum_developer_effective_lines >= 45` non-comment, non-blank production/config lines in industrial-scale repositories (`stargazers >= 300`, `size >= 1500 KB`), reviewed via `agy` + `gemini-4-carbon-high` (`harbor_model.py`).
