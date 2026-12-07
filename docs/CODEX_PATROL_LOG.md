# Codex Layer-2 Patrol & Chief-Architect Handoff Log

> **Architecture**:
> - **Layer 1 (`scripts/zero_token_patrol.py`)**: Runs every 15 min (0 LLM tokens), handles safe cleanup, stale-state healing, and generates `docs/RUNTIME_STATUS_DIGEST.md`.
> - **Layer 2 (Local `codex`, managing BOTH `108.205` & `jiangty9-156-15`)**: Handles routine Build-Doctor fixes, thin-layer image salvage, daemon reloads, and GLM-5.3 `0.0` forensic audits. Appends every run below.
> - **Layer 3 (Chief Architect — Antigravity / on-demand)**: Reviews this log periodically to steer difficulty calibration (`60–70%` pass rate / `30–40%` genuine `0/0/0` & `0/0/1`), `RUBRIC`, `gha_engine/` architecture, and escalations.

---

## Baseline Handoff Snapshot — 2026-12-07 15:25 CST (from Chief Architect)
- **Published `harbor_tasks/`**: **24** (latest: #23 `MontFerret/ferret@55e1a47a`, #24 `seaql/sea-orm@c0b55455`).
- **In-Flight GLM-5.3 Evals (`hardci-eval-dind`)**:
  - Task #23 `MontFerret/ferret@55e1a47a`: all 3 settings (`nolog` entering verifier, `wfonly` & `offline_log` at ~45m) -> **FIRST PRIORITY for Codex to forensically audit once complete!**
  - Task #24 `seaql/sea-orm@c0b55455`: all 3 settings running (~10m in).
  - **Pending safe reload**: Once `eval-dind` has `0` running containers between tasks, reload `hardci300-eval-nolog` and `hardci300-eval-wfonly` via `tmux respawn-pane -k` so `40 min (2400s) / 140 steps` is live in memory (`eval_offline_log_gha.py` already runs fresh subprocesses with `40m/140 steps`).
- **Background Workers Model**: Both local and remote `semantic` / `difficulty` switched to **`HARDCI_REVIEW_MODEL=gemini-4-carbon-low`** (`cwci/auditor.py` also supports `HARDCI_MODEL_CLI=codex`).
- **Ready Starter Build-Doctor Fixes for Codex**:
  1. `openrocket/openrocket@1e852975` (`oracle_unexpected_reward`): `Plugin [id: 'com.gradleup.shadow', version: '9.2.2'] was not found` -> add `right_sha` Gradle dependency/plugin warm in `cwci/gha_packager.py` + regression unit test.
  2. `mautic/mautic@5100441c` (`nop_offline_env_error`): `composer` tried to reach `repo.packagist.org` offline -> verify composer cache warm/offline flags in `cwci/gha_packager.py`.
  3. Reload remote `image-build-boost` (`window 9`) and `image-build-v2` (`window 0`) onto updated `HARDCI_SHARD_TOTAL=1` scripts once their current active builds finish (`active == []`).
- **Escalations for Chief Architect**: None yet.
