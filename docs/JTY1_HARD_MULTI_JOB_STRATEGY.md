# JTY1 高难多门禁题快速收集与构建方案（2026-12-09）

## 1. 背景与数据依据

对已发布的 26 道题（GLM-5.3 三设定真实 `gha_verdict.json` 分数）按 `verify_spec.json` 的 CI job 数拆解后，强信号非常明确：

- **`jobs == 1`（单 job）**：11 题中仅 **1/11（9%）** 挂过设定，其余 10 题全部 `1/1/1`（在宽松预算下过易，白占 `record_once` 槽位）。
- **`jobs == 2`（双 job）**：7 题中仅 **1/7（14%）** 挂过设定。
- **`jobs >= 3`（多门禁联动：Lint/Format/Check + Build + 多 Crate/多环境 Test）**：8 题中有 **6/8（75%）** 至少在一个设定上把 GLM-5.3 打挂（`kividb` 9 jobs、`monty` 8 jobs、`crystal` 4 jobs、`verdaccio` 3 jobs、`sea-orm` 3 jobs、`fastmcp` 3 jobs）。

GLM-5.3 在这类题上的高频失误高度一致：
1. 跨包/跨目录 Monorepo 只修一半提前交卷（`monty`、`sea-orm`、`uiua`）；
2. 修通测试但改坏相邻 Lint/Format/Build 门禁（`verdaccio`、`monty`）；
3. 误改锁文件或残留构建产物导致离线验收失败（`fastmcp` 污染 `uv.lock`、`monty` 残留 `.whl`）。

---

## 2. 三梯队快速收集与构建策略（立即执行）

当前双机已切回 `HARDCI_GHA_WARM_MODE=record_once` + `CWCI_REUSE_SIBLING_WARM_BASE=1`（本地 12 槽、远端 8 槽）。为了把这 20 个高价值 `record_once` 槽位全部打在 **75% 高难命中率**的候选上，按以下三梯队推进：

### 梯队一（P0 — 最快 2–6 分钟/题）：黄金高难仓的同仓独立 PR 兄弟 pair
- **原理**：复用已有 `record_once` 热基座（`CWCI_REUSE_SIBLING_WARM_BASE=1`），工具链 0 秒、95% 依赖缓存现成，建图最快且离线成功率最高。
- **黄金高难仓名单（已证实离线可建 + 高难/多门禁）**：
  - `kividbio/kividb`、`PrefectHQ/fastmcp`、`pydantic/monty`、`verdaccio/verdaccio`、`seaql/sea-orm`、`graphile/crystal`、`uiua-lang/uiua`、`longbridge/gpui-component`、`langbot-app/LangBot`、`dagucloud/dagu`、`MHSanaei/3x-ui`、`TencentCloud/CubeSandbox`
- **现状**：双机 `queue.json` 的 `build_ready` 里已有 **32 个**上述黄金仓兄弟 pair（本地 17 + 远端 15）。
- **防同仓刷屏约束（保多样性）**：
  - 放宽上述黄金高难仓的 `repo_cap` / `max_accepted_per_repo`（`cwci/auditor.py`、`cwci/publisher.py`）至 **每仓最多 4 题**（可配置，如 `CWCI_HARD_REPO_MAX_ACCEPTED=4`）；
  - 必须是**不同 PR / 不同子模块 / 不同 commit 窗口**的独立 pair（`wrong`/`right` 不重叠且避免同一 PR 连续修同一 bug）。

### 梯队二（P1 — 现有 128 个新仓现货）：改造 `image-build` 队列排序，单-job 垫底
- **现状**：双机 `build_ready` 中已有 **128 个**尚未建成且命中 `multi_failed_jobs=True` 或 `cross_layer_edit & changed_files_count>=4` 的不同仓库候选（本地 64 + 远端 64，包括 `temporalio/sdk-go`、`pingcap/tidb`、`0xPolygon/bor`、`langwatch/langwatch`、`CherryHQ/cherry-studio`、`DeadWaveWave/opencove` 等）。
- **改动位置**：`cwci/packager.py`（约 `1915–1960` 行 `image-build` 选队排序）及 `cwci/auditor.py`（`source` 预拉排序 `2311–2320` 行）：
  - **P0 置顶**：已存在本地/远端热基座的黄金高难仓独立兄弟 pair（且未达单仓上限 4 题）；
  - **P1 主力**：`multi_failed_jobs=True` 或工作流含 `>=3` 个 Linux job 或 `cross_layer_edit=True & changed_files_count>=4` 的候选（优先 Rust / Go / Python-uv / pnpm monorepo，先拉源码、先占槽）；
  - **P2 垫底**：纯单-job（`jobs == 1` 且非 `multi_failed_jobs`）且改动文件少的候选排到队尾（仅在 P0+P1 队列空槽时才建）。
- **可切换开关**：用环境变量控制（默认开启或 `CWCI_HARD_MULTIJOB_PRIORITY=1`），确保改动干净、单测覆盖且向后兼容。

### 梯队三（P2 — 持续增量扩池）：定向扫“离线好建 + 天然多门禁”的 4 类靶仓
在后续 `scan` / `mine` 增量补池时，优先加权/定向扫描以下 4 类仓库（避开强依赖 Playwright / 云秘钥 / 复杂外网服务的仓）：
1. **Rust Workspace 多 Crate 仓**（`cargo` 离线缓存最稳，天然 `clippy + fmt + multi-feature test`）：如 `ruff`、`uv`、`oxc`、`biome`、`datafusion`、`polars`、`turborepo`、`sea-orm`、`uiua`、`gpui-component`。
2. **Python + Rust 混合（PyO3/maturin）或 `uv` Workspace 仓**：如 `pydantic/monty`、`PrefectHQ/fastmcp`、`pydantic-core`、`granian`。
3. **pnpm / Yarn Monorepo（Lint + Format + Build + Test 三连门禁）**：如 `verdaccio`、`graphile/crystal`、`promptfoo`、`rspack`。
4. **Go Multi-Module / `-race` + `golangci-lint` 仓**：如 `temporalio/sdk-go`、`dagucloud/dagu`、`opentofu/opentofu`、`gnolang/gno`、`MHSanaei/3x-ui`。

---

## 3. 执行与验收清单（交由 `jty1:2` 执行）

1. **代码实现 + 单测**：
   - 在 `cwci/packager.py`（选队排序）和 `cwci/auditor.py`（源码预拉排序 + 高难仓 `repo_cap` 限 4 题）与 `cwci/publisher.py`（`max_accepted_per_repo` 兼容）落地上述 P0 → P1 → P2 策略；
   - 补齐单元测试，本地与远端全量 `unittest` 全绿；
   - 提交推送 `origin/main` 并同步到远端 `156-15`。
2. **双机平滑生效（严禁强杀正在跑的 `cwci-rec-*` / `eval-dind` / Harbor verifier）**：
   - 双机平滑重载 `image-build` 与 `packets/source` 调度，确认最新 pick 出来的构建队列里 P0（黄金仓兄弟 pair）与 P1（`multi_failed_jobs` / 跨层多文件硬仓）已排在最前面。
3. **高效执行纪律**：
   - 合并多条只读检查命令为单次脚本执行，**不要 `sleep` 干等**构建完成；落地并验证双机调度已按 P0/P1 正常派发后，立即写进 `docs/CODEX_PATROL_LOG.md` 并回报汇总。
