---
name: cwci-mine
description: Operate, tune, extend, lint, evaluate, and auto-publish real GitHub Actions CI repair tasks in CrossWorkFlowCI-Factory (`cwci`).
---

See the canonical repository skill at [`../../../SKILL.md`](../../../SKILL.md).

Quick checklist before any collection, tuning, or publishing run:
1. Confirm `configs/policy.json` has `require_path_a_pr: true`, `exclude_tier2_backport: true`, `minimum_changed_files >= 2`, `minimum_developer_effective_lines >= 25`, and `minimum_priority_score >= 10`.
2. Use `HARDCI_REVIEW_MODEL=gemini-4-neon-high`, `DOCKER_BUILDKIT=1`, and `HARDCI_MAX_SIBLING_WORKFLOWS=3`.
3. Extend categories declaratively in `configs/categories.json` (zero Python edits); adjust scoring weights or `min_score_to_keep` in `configs/mining.default.json` or `configs/mining.systems_60d.json`.
4. Keep `scripts/start_resource_gc.sh` running to reap orphan containers and BuildKit cache, and `scripts/start_auto_publish.sh` (`cwci publish-accepted --follow`) running to lint and immediately push newly accepted real-CI tasks to GitHub without touching `old/`.
5. Run `python3 -W error::SyntaxWarning -m unittest discover -s tests -q` and `python3 -m cwci lint-tasks harbor_tasks` after any code or task-package changes.
