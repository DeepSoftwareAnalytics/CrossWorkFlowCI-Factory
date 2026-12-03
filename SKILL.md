---
name: cwci-mine
description: Operate, tune, extend, lint, evaluate, and auto-publish real GitHub Actions CI repair tasks in CrossWorkFlowCI-Factory (`cwci`).
---

# CrossWorkFlowCI-Factory (`cwci`) Operational Skill

Use this skill when mining real GitHub Actions CI failure tasks, extending difficulty categories, auditing/building Harbor 1.4 packages, verifying anti-cheat & egress isolation, or publishing accepted tasks to GitHub.

---

## 1. Core Design Principles (Real-CI Only)

1. **100% Real Developer CI Failures**: Keep `require_path_a_pr: true`, `exclude_tier2_backport: true`, and `HARDCI_ENABLE_BACKPORT=0`. Never publish synthetic/constructed Tier-2 PR backports into `harbor_tasks/`.
2. **Single- & Multi-Workflow Coverage**:
   - Retain both hard single-workflow tasks and cross-workflow seesaw / coupled regression tasks (`Path A` PR/feature-branch single & cascading first-fail streaks, `Path B` `fix(ci)/build/docker/workflow` PRs, `Path C` cross-workflow seesaws).
   - Always prefer the **earliest failing commit (`first_fail_sha -> pass_sha`)** when `fail_streak >= 2` (`prefer_first_fail_on_streak: true`), falling back to `last_fail_sha` only when the full span violates range/ahead/causality checks.
   - At compile time, retain all historically failing workflow(s) plus **at most 3 most regression-relevant sibling workflows** (`HARDCI_MAX_SIBLING_WORKFLOWS=3`), pruning trivial `lint/format/docs/spell/changelog` non-failing sibling jobs.
3. **Configuration Over Code**: Never hardcode repository lists, regex filters, categories, or scoring weights in Python—edit JSON under `configs/`.

---

## 2. Key Configuration Files

| File | Purpose |
|---|---|
| `configs/mining.default.json` | 240 seed repos, `exclude_repos`, topic `discovery_queries`, `diff_limits`, hosted-Ubuntu runner rules, 6.2 anti-pattern regexes, `min_score_to_keep = 8`, scoring weights |
| `configs/mining.systems_60d.json` | 60-day deep systems/DB/compiler/container preset (`extends: mining.default.json`, `min_score_to_keep = 10`) |
| `configs/categories.json` | Declarative 13+ high-difficulty category registry (`paths`, `workflows_or_jobs`, `logs`, `services`, `structural`, `weight`, `target_quota`, `max_quota`, `discovery_queries`, `rubric_hint`) + `category_bonus_cap = 8` |
| `configs/policy.json` | Intake gates: `require_path_a_pr = true`, `exclude_tier2_backport = true`, `minimum_changed_files = 2`, `minimum_developer_effective_lines = 25`, `minimum_priority_score = 10`, `max_accepted_per_repo = 3`, optional `include_categories` / `exclude_categories` |

### Extending with Category #14+ (Zero Python Changes)
Append a new object to `configs/categories.json` under `"categories"` with `id`, `name`, `enabled: true`, `weight`, `target_quota`, `max_quota`, `match_mode` (`"any"` or `"all"`), `match`, `discovery_queries`, and `rubric_hint`. Run `python3 -m cwci intake` to re-tag all existing local candidates with zero GitHub API calls. Uncategorized complex tasks remain eligible via universal structural scoring + Neon causal audit.

---

## 3. Common Commands (`python3 -m cwci <subcommand>`)

```bash
# Run full unit test suite (must stay 100% green, 0 SyntaxWarnings)
python3 -W error::SyntaxWarning -m unittest discover -s tests -q

# Launch full real-CI collection, Neon causal audit, BuildKit image build & parallel eval
HARDCI_REVIEW_MODEL=gemini-4-neon-high bash scripts/start_harbor_pipeline.sh

# Launch adaptive zombie-container, git-fetch & BuildKit garbage collector
bash scripts/start_resource_gc.sh

# Launch real-CI auto-publisher (exports, lints, updates catalog & pushes to GitHub)
bash scripts/start_auto_publish.sh

# Static compliance / zero-spoiler / secret-hygiene lint across packaged tasks
python3 -m cwci lint-tasks harbor_tasks --strict

# Rebuild frozen base images & run offline nop=0 / oracle=1 verification
bash scripts/build_harbor_images.sh <task-slug>
bash scripts/verify_harbor_tasks.sh <task-slug>

# Live coding-agent evaluation with kernel-level allowlist egress isolation
ALLOWLIST_DOMAINS="open.bigmodel.cn" bash scripts/eval_agent_allowlist.sh harbor_tasks/<task-slug> claude-code <model>
```

---

## 4. Mandatory Quality & Anti-Cheat Invariants

- **Review Model**: Use `gemini-4-neon-high` (`HARDCI_REVIEW_MODEL=gemini-4-neon-high`), requiring low signal locality + `>= 3` distinct-node verbatim-cited causal chain + explicit regression constraint.
- **Six Automatic Anti-Patterns**: Always reject (1) unrelated flaky tests, (2) upstream external download failures (`failed to download`, `SHA256SUMS.sig`), (3) test-skip fake fixes (incl. `if legacy_indexer { return; }` early returns), (4) PR-text/docs compliance checks, (5) runtime live-upgrade drift (`go get -u`, `cargo update`, `pip install --upgrade`), and (6) nested DinD / heavy browser GUI / Android SDK (unless sidecar bypass env like `CLICKHOUSE_USE_DOCKER=false` is set).
- **Harbor Image & Verifier Hygiene**:
  - Every image pre-installs `procps`, `curl`, `git`, `ca-certificates`, and pinned `node`/`npm` (even for non-Node repos), initializes a clean `orphan baseline` git repo in `/app`, marks `/ci_context` read-only (`chmod -R a-w`), and pre-warms Go (`GOCACHE=/opt/go-build-cache`) & Rust (`CARGO_TARGET_DIR=/opt/cargo-target`) build caches.
  - Every `tests/test.sh` enforces Layer-1 SHA-256 gate integrity + `protected-zone.tar` rollback, Layer-2 offline multi-workflow execution (`no-network`), and Layer-3 baseline `git diff HEAD` anti-cheat audit (`continue-on-error`, `|| true`, `#[ignore]`, `t.Skip(`, `--no-verify`, `--locked` removal) + assertion floor + zero-test execution probe.
  - Never modify `old/` when syncing or publishing to GitHub.
