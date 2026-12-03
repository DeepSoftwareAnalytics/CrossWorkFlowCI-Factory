# `CrossWorkFlowCI-Factory` (`cwci`) 与 `ci-bench-test` 收集逻辑深度对比分析

> **对比对象**：
> - 参考基准：`howtomakeaname/ci-bench-test`（`ci_bench/miner.py`、`ci_bench/auditor.py`、`ci_bench/github_http.py`、`configs/default.json`、`configs/systems_60d.json`、`docs/MINING_CRITERIA.md`、`.agents/skills/ci-bench-mine/SKILL.md` 及 `ci_bench/gha_engine/*`）
> - 当前仓库：`DeepSoftwareAnalytics/CrossWorkFlowCI-Factory`（`cwci/miner.py`、`cwci/core.py`、`cwci/auditor.py`、`cwci/compiler.py`、`cwci/packager.py`、`configs/policy.json`）

---

## 0. 核心结论一览（TL;DR）

两套系统的终极目标高度一致（**高难度、低信号局部性、纯 Linux 离线可复现、防作弊的真实 GitHub Actions CI/CD 故障修复基准**），但在**数据收集漏斗的具体实现**上存在 **14 处关键差异**。其中：

1. **我们明显落后 / 严重伤及召回率的 8 处核心差异**（导致当前主线收集慢、顶级仓库被标 `workflows: 0`）：
   - **差异 #1（最致命）**：`cwci/miner.py:vet()` 仍沿用旧版「在线 Fork 重跑」的极严入口门禁，直接拒收多 OS 矩阵（含 macOS/Windows）、拒收 15 个白名单外的 Action（含 Docker Buildx/Gradle/本地复合 Action）、拒收整份 YAML 含 `GITHUB_TOKEN`/`github.event`/`deploy` 的 CI、拒收超过 12 个 Job 的矩阵；而 `ci-bench-test` **不靠 YAML 预检拦门**，直接按 runs 抓对再看实际失败的 `ubuntu-*` Job。
   - **差异 #2**：`cwci` 的补丁行数统计（`patch_summary` / `patch_line_ceiling`）只算源码后缀，**不计入 `.github/workflows/*.yml`、`Dockerfile`、`Makefile`、`CMakeLists.txt`、`Cargo.toml`、`pyproject.toml`、`go.mod`**，导致纯 CI/CD 与 Docker 修复在扫描期被 `< 25` 有效行误杀。
   - **差异 #3**：`cwci` 扫描期**不检查 `job["labels"]`**，无法第一时间拦掉 GPU / `self-hosted` / macOS / Windows 失败，导致大量不可复现任务白耗 Neon 深审与源码拉取算力。
   - **差异 #4**：`cwci` 缺少配置外置与 `exclude_repos` 超大仓黑名单（如 `linux`/`llvm`/`chromium`/`rust`），且仓库发现按泛语言撒网，不如 `ci-bench-test` 按 `postgresql`/`docker-compose`/`cmake`/`bazel`/`ci-cd`/`monorepo` 等 Topic 精准。
   - **差异 #5**：`cwci` 实时窗口扫描只拉 `event=pull_request`（漏掉非默认分支 `push`），且未实现 Compare 404 时向 `head_repo`（外部 Fork PR）回退。
   - **差异 #6**：`cwci` 扫描期缺平凡 Commit 预过滤、缺 Gate-only 汇总 Job 单独剔除（会把汇总 Job 混进 `matches` 导致误杀），且日志级缺 `401 Unauthorized` / `AWS_ACCESS_KEY_ID` / `NPM_TOKEN` / `ptrace blocked` / `PR description` 等实战陷阱拦截。
   - **差异 #7**：`cwci` 缺少一阶段显式加权打分与**单仓配额限流**（`ci-bench-test` 限制每仓最多抽 2 题进入审计），且对连败序列同时落盘 `last_fail->pass` 和 `first_fail->pass`，增加了简单步骤的冗余审核开销。
   - **差异 #8**：`cwci` 每次 GitHub API 调用都 `fork` 子进程执行 `gh api`，而 `ci-bench-test` 使用 `requests.Session` 连接池 + 浏览器 Header + 抖动节流，吞吐效率更高。

2. **我们比 `ci-bench-test` 更强、重构时务必保留的 5 项优势**：
   - **优势 A**：全链路强制校验 `right_attempt == 1` 且用 `pair_failed_job()` 核验**修复端同名 Job 与同名 Step 确实 `success`**（`ci-bench-test` 一阶段不查成功端 `/jobs`，容易漏掉「删 Job / 跳过 Job / 靠 Re-run 变绿」的假修复）。
   - **优势 B**：独有的 **Path C 跨 Workflow 跷跷板挖掘** + **13 类前沿高难分类**（在 5 类基础上扩展了 WASM/musl、PyO3/FFI、Sanitizer、优化器/求解器、Broker Sidecar、Raft/并发状态机、属性测试反例）。
   - **优势 C**：二阶段使用 **全自动 `Gemini 4 Neon` + 精确代码行/日志引用核验（`Citations`）** 要求 `>= 3` 跳因果链闭环（`ci-bench-test` 的 `auditor.py` 仍是启发式打分 + 人工肉眼复核导出）。
   - **优势 D**：自带跨进程 GitHub API 额度账本（`budget.json` 保留 100 额度自动休眠、整点自动续扫）与本地 `upstream/` 永久缓存，支持无人值守长期采集。
   - **优势 E**：全自动多 Workflow 离线 Docker 编译与 3 端 Harbor 准入（`nop=0 / oracle=1 / developer=1`），无需像 `ci-bench-test` 的 `harbor_tasks/` 那样逐题手写 `Dockerfile` 与 `test.sh`。

---

## 1. 全链路逐阶段详细对比

### 1.1 配置管理与仓库发现

| 对比维度 | `ci-bench-test` 实现 | 当前 `cwci` 实现 | 不一致点与影响 |
|---|---|---|---|
| **配置外置程度** | `configs/default.json`、`configs/systems_60d.json` 外置**全部**参数（时间窗、种子仓、黑名单、搜索词、diff 上下限、6 组过滤正则、17 项打分权重）；脚本零硬编码 | 仅 6 个入队开关在 `configs/policy.json`；189 个 `REPOS`、搜索词、`STOP_WORDS`、`TRIVIAL_CHECK_RE`、`HARD_INFRA_LOG_RE`、`CI_BUILD_CONFIG_RE` 全部硬编码在 `cwci/miner.py` 和 `cwci/auditor.py` | 调参必须改代码并重启守护进程，无法按预设切换池子 |
| **时间窗口机制** | 配置文件静态指定 `window.start..end`（默认 30 天，系统池 60 天），直接作为 `/actions/runs?created=` 参数 | 动态滚动近 90 天（13 个 7 天周窗口 `window(repo, week)`） | `cwci` 的滚动 90 天窗口更适合持续运行，但应做成配置项（如 `rolling_days: 90` 或 `start..end`） |
| **仓库黑名单 (`exclude_repos`)** | 明确屏蔽 9 个超大/非代码仓：`torvalds/linux`、`llvm/llvm-project`、`chromium/chromium`、`DefinitelyTyped/DefinitelyTyped`、`NixOS/nixpkgs`、`Homebrew/homebrew-core`、`rust-lang/rust`、`ClickHouse/ClickHouse`、`electron/electron` | **无黑名单**（仅按 `exploit\|pentest\|malware\|cve-\d` 正则过滤安全漏洞仓名） | `expand()` 搜 `stars:>10000` 时会直接把 `linux`/`llvm`/`rust`/`chromium` 等拉进扫描队列，浪费额度与磁盘 |
| **动态发现查询 (`discovery_queries`)** | 按 **CI/系统主题 Topic** 定向搜索（10 条）：`topic:postgresql`、`topic:redis`、`topic:docker-compose`、`topic:github-actions`、`topic:ci-cd`、`topic:cmake`、`topic:bazel`、`topic:monorepo`、`topic:microservices`、`topic:database`（高星 `>1000~3000`） | 按 **15 种编程语言 × 3 档星标** 广撒网（`language:"..." stars:500..1999 / 2000..10000 / >10000 size:>=2000`）；且在 `workflows()` 硬卡 `stars >= 300` & `size >= 1500 KB` | 泛语言搜索命中大量纯工具库/UI 库，重型 CI/服务拓扑密度远低于 Topic 搜索 |
| **HTTP 传输与限流** | `ci_bench/github_http.py`：`requests.Session` 连接池（`pool_size=8`）+ 浏览器 Header + 随机抖动（`0.12~0.35s`）+ `Retry-After`/`X-RateLimit-Reset` 退避；支持 `GITHUB_TOKEN`/`GH_TOKEN` | `cwci/core.py` & `miner.py`：每次请求 `subprocess.run(["gh", "api", ...])`；跨进程 `budget.lock` 保留 100 额度自动休眠+整点续扫 + 本地 `upstream/` 永久缓存 | `cwci` 缓存与续扫机制更稳，但 `gh` 子进程开销高且不支持纯 `GITHUB_TOKEN` 免登录运行 |

---

### 1.2 Workflow 预检与 Run 拉取（最大结构性分歧）

| 对比维度 | `ci-bench-test` 实现 (`ci_bench/miner.py:174-227`) | 当前 `cwci` 实现 (`cwci/miner.py:140-185, 709-744, 905-965`) | 不一致点与影响 |
|---|---|---|---|
| **是否先审 Workflow YAML 才扫 Runs** | **否**。直接拉 `GET /repos/{repo}/actions/runs`，仅用 `trivial_workflow_patterns` 过滤掉名称明显是 lint/format/docs/release/label/dependabot 的 workflow | **是**。先拉默认分支全部 `.github/workflows/*.yml` 内容，逐条过 `vet(text)`，不通过则直接弃用，若全部不通过则写入 `coverage/<repo>.json: {"policy": 3, "workflows": 0}` 并永久跳过 | **头号瓶颈**。`vet()` 继承自旧版在线 Actions Fork 重跑逻辑，与离线 Docker 路线严重冲突 |
| **多 OS 矩阵处理** | **允许**混合 OS 矩阵（Linux + macOS + Windows）；后面只看实际失败的 Job 里有没有 `hosted_ubuntu`（见 1.4 节） | `vet()` 第 170 行要求整条 workflow **所有** `runs-on` 必须是 `ubuntu-latest\|22.04\|24.04`，含 macOS/Windows/ubuntu-26.04 即整条否决 | 直接把 `sqlx`、`mypy`、`gorm`、`vite`、`polars`、`ruff`、`duckdb` 等绝大多数顶级项目的核心 `ci.yml` 一刀切枪毙 |
| **Action 限制** | 扫描期**不做** Action 白名单限制（Docker Buildx、Compose、Bazel、CMake、本地 `./.github/actions/*` 全部放行） | `vet()` 第 177 行仅放行 **15 个**硬编码 Action，出现任何其他 Action（如 `docker/setup-buildx-action`、`codecov`、`gradle/actions`、`taiki-e/install-action`、`./.github/actions/*`）即整条否决 | 把真正高难的 Docker / 多语言构建 / 复合 Action CI 全部挡在扫描门外 |
| **YAML 关键词一票否决** | 扫描期**不按**整份 YAML 文本否决，只拦截失败 Job 日志中真正暴露密钥/401 的案例 | `vet()` 第 144–150 行：整份 YAML 任意位置出现 `secrets.`、`GITHUB_TOKEN`、`deploy`、`publish`、`schedule.*cron`、`github.event`、`github.ref` 就整条否决 | 正常 `ci.yml` 几乎都会有 `if: github.event_name == 'pull_request'` 或末尾上传/覆盖率步骤用 `GITHUB_TOKEN`，大面积误杀 |
| **矩阵大小与 Workflow 数量上限** | 不限制 workflow 矩阵总 Job 数，不限制每仓扫描的 workflow 条数（按全仓 runs 统一拉取） | `vet()` 第 183 行限制全矩阵总 Job 数 `<= 12`；`workflows()` 第 742 行限制新仓最多只扫 **3 条** workflow | 复杂多维矩阵（15–40 Jobs）直接被拒；每仓只拉 3 条会漏掉 `integration.yml`/`docker.yml` |
| **事件类型覆盖** | 同时拉 `pull_request`（2–3 页）和 `push`（1 页，再按 `default_branches` 过滤主干 push，保留非默认分支 push） | 在线 `window()` 第 918 行**只拉 `event=pull_request`**（仅离线 `index_history` 允许非默认分支 `push`） | 实时采集漏掉了直接向 feature 分支推送但尚未开 PR 的真实修复对 |

---

### 1.3 红→绿配对、连败处理与双路径策略

| 对比维度 | `ci-bench-test` 实现 (`ci_bench/miner.py:228-322`) | 当前 `cwci` 实现 (`cwci/miner.py:932-965, 1070-1126`) | 不一致点与影响 |
|---|---|---|---|
| **分组主键** | `(workflow_id, "pr#<num>")`（若 PR 列表非空且为 `pull_request`）否则 `(workflow_id, "<head_repo>:<head_branch>")` | `(event, origin, branch, sorted(pr_numbers))`，且按 `head_sha` 去重（同 SHA 多次运行若不同 run_id 在 `index_history` 中标为 `ambiguous` 跳过） | 基本一致；`cwci` 对同 SHA 歧义跑次的剔除更严谨 |
| **连败起点策略 (`fail_streak >= 2`)** | `prefer_first_fail_on_streak = true`：**只优先取 `first_fail_sha -> pass_sha`**，仅当首次失败 Compare 不合法/超限时才回退到 `last_fail_sha -> pass_sha`；按 `(fail_streak, fail_created_at)` 降序检查，每仓最多深查 `max_pairs_to_inspect_per_repo = 12` 对 | 同时产出 `last_fail -> pass`（`path_a_pr_step`）和 `first_fail -> pass`（`path_b_streak_span`）两条候选，外加 `path_c_seesaw` 跨 workflow 跷跷板 | `cwci` 会把容易单步解出的 `last_fail -> pass` 也送去占 API 与 Neon 审核槽位；改为默认优先取 `first_fail -> pass` 更贴合高难目标（保留 `path_c_seesaw` 作为特色优势） |
| **外部 Fork PR Compare 回退** | `fetch_valid_compare()`：查 `repos/{repo}/compare/{a}...{b}` 失败时自动回退查 `repos/{head_repo}/compare/{a}...{b}` | `github_range()` 只查 `repos/{repo}/compare/{a}...{b}` | 外部贡献者 Fork PR 尚未合入主仓时 `cwci` 会因 404 丢对 |
| **通过端 `run_attempt` 防 Flake** | **未检查** `r["run_attempt"] == 1` | **强制要求** `int(good.get("run_attempt") or 1) == 1` | **`cwci` 更优**（避免把靠人工点 Re-run 变绿的 Flake 当成修复对），重构必须保留 |
| **路径 B（主干红 → `fix(ci)/fix(build)/fix(docker)` PR）** | `docs/MINING_CRITERIA.md` 第 2 节定义了该路径，但 `ci_bench/miner.py` 实际代码中**尚未实现** | 同样**尚未实现**（`cwci` 的 `Path B` 指的是连败跨度 `path_b_streak_span`，而非主干红→专项 PR） | 若需补齐文档中的「主干红 → 专项修复 PR 变绿」，需新建独立挖掘通道 |

---

### 1.4 Diff 体量门禁、文件计数与纯 CI/CD 补丁统计

| 对比维度 | `ci-bench-test` 实现 (`configs/*.json`, `miner.py:286-336`, `auditor.py:69-88`) | 当前 `cwci` 实现 (`core.py:52-189`, `miner.py:764-794`, `auditor.py:725-835`) | 不一致点与影响 |
|---|---|---|---|
| **祖先关系门禁** | `compare.status == "ahead"` | `compare.status == "ahead"`（或本地 `git merge-base --is-ancestor`） | 完全一致 |
| **一阶段 Diff 上下限** | `default.json`: `min_changes=5`, `max_files=30`, `max_changes=1500`, `max_commits=8`, `max_merge_files=8`<br>`systems_60d.json`: `min_changes=35`, `max_files=30`, `max_changes=1200`, `max_commits=8`, `max_merge_files=8` | `core.py`: `MIN_TOTAL_CHANGES=3`, `MAX_FILES=25`, `MAX_TOTAL_CHANGES=1200`, `MAX_COMMITS_DEFAULT=4`（连败/跷跷板 `6`）, `MERGE_FILE_LIMIT=8` | `cwci` 的 `max_files=25`、`max_commits=4/6` 略严于 `ci-bench-test` 的 `30`/`8`（例如 `ci-bench-test` 明星题 `sqlx` 是 29 files / 7 commits，刚好会被 `cwci` 的 25 files / 6 commits 卡掉！） |
| **有效行 / 改动行计算口径（关键差异！）** | `total_changes = sum(f["changes"] for f in compare["files"])`——**包含所有文件（含 `.github/workflows`、`Dockerfile`、`docker-compose`、`CMakeLists.txt`、`Makefile`、`Cargo.toml`、`pyproject.toml`、`go.mod`、`package.json`）**；二阶段门槛 `total_changes >= 35` | `miner.py:786-793` 用 `patch_summary()` + `patch_line_ceiling()` 要求 `>= 25` 行，但 `CODE` 正则**只认业务源码后缀**，**完全忽略所有 `.yml`/`.yaml`/`Dockerfile`/`Makefile`/`CMakeLists.txt`/`Cargo.toml`/`pyproject.toml`/`go.mod`/`package.json`**！ | **严重误杀纯 CI/CD、Docker、CMake、Workflow 修复**（哪怕改了 80 行 Dockerfile + workflow YAML，有效行也算作 `0 < 25` 被直接丢弃） |
| **文件数门槛 (`> 1` 文件)** | 一阶段不硬拒单文件（`num_files >= 3` 加 `+3` 分）；二阶段 `auditor.py:86` 对 `num_files < 2` 标 `single_file_diff`（即标准为 `num_files >= 2` / `> 1` 文件），并检查 `non_test_files`（剔除纯测试/文档改动） | 入队策略 `policy.json` 已调为 `minimum_changed_files = 2`（`> 1` 文件），且刚在 `auditor.py` 补上了 `substantive_changed_files()`（源码 + CI/构建配置，不含纯文档）；但尚未把纯测试改动降权为 `LOW_DIFFICULTY` | 文件数门槛现已基本对齐，但还需配合上面把 CI/构建配置改动行计入 `effective_lines` |
| **平凡 Commit 预过滤** | 若区间内所有 commit message 都命中 `trivial_commit_patterns`（如 `fix lint`/`gofmt`/`cargo fmt`/`apply suggestions from code review`/`merge branch`/`docs:`），直接跳过 | 无此预过滤 | `ci-bench-test` 能在调用 `/jobs` 前直接省掉无效 API 请求 |

---

### 1.5 Job 筛选、Runner 标签与防删测/防 Flake 校验

| 对比维度 | `ci-bench-test` 实现 (`miner.py:109-122, 338-394`) | 当前 `cwci` 实现 (`miner.py:798-903`, `auditor.py:1271-1292`) | 不一致点与影响 |
|---|---|---|---|
| **Runner 标签 Linux 门禁** | `classify_runner_labels(j["labels"])` 直接在扫描期解析每个失败 Job 的 `labels`：用 14 个 `self_hosted_runner_patterns`（含 `gpu/cuda/rocm/arc-/depot/blacksmith/namespace/buildjet/arm64-large/xlarge/bare-metal`）剔除自托管与 GPU；用 `^ubuntu-(latest\|\d+\.\d+)` 识别托管 Linux（含 `ubuntu-26.04`） | 扫描期**完全不读 `j["labels"]`**！依赖前端 `vet()` 拒混合 OS、后端 `auditor.py` 用 job 名称正则猜 OS、构建期 `compiler.py` 才发现 GPU/自托管容器并 `filtered_out` | 大量 GPU/自托管失败（如 `luminal-ai/luminal`）浪费了日志归档、Neon 深审与源码克隆 |
| **Gate-only 汇总 Job 过滤** | 逐 Job 识别 `is_gate_only`（如 `ci-ok/required/summary/gate/all-pass/check-status` 且失败步仅 check/exit/report），把汇总 Job 与 lint/format Job 一起剔除出 `non_trivial_failed_jobs` | 仅在 `all(is_trivial_only_failure(...))` 全部平凡时才整对跳过；若一个 run 同时含「真实测试 Job」和「`Alls Green` 汇总 Job」，汇总 Job 仍留在 `matches` 中参与后续严格匹配 | 容易因无关的汇总 Job 找不到唯一匹配或没有诊断报错而误伤整对候选 |
| **修复端 Job/Step 核验** | **不做**（只拉失败 run 的 `/jobs`） | 拉取成功 run 的 `good_jobs`，用 `pair_failed_job()` 核验每个失败 Job 与失败 Step 在修复端唯一通过（支持 YAML 指纹证明改名） | **`cwci` 明显更严密**，能拦截“删掉失败 Job 假装变绿”，重构必须保留（但要先剔除 `is_gate_only` 与非 Linux Job 再做配对） |
| **测试跳过补丁拦截** | 一阶段未查；二阶段 `auditor.py:38` 用 `TEST_SKIP_PATCH_RE` 拦 `t.Skip`、`@pytest.mark.skip`、`#[ignore]`、`return;`，纯测试跳过判 `REJECT_TRAP` | 一阶段 `miner.py:782` 拦 `continue-on-error: true`、`pytest.mark.skip`、`pytest.skip`、`mark.xfail`、`t.Skip`、`#[ignore]`、`@Disabled`、`it.skip`、`test.skip`、`markTestSkipped`、`\|\| true` | `cwci` 一阶段拦截模式更全，可再补充关注纯测试跳过 `return;` 提醒 |

---

### 1.6 排序打分、日志审计与二阶段深审

| 对比维度 | `ci-bench-test` 实现 (`miner.py:395-589`, `auditor.py:48-158`) | 当前 `cwci` 实现 (`miner.py:518-621, 857-865`, `auditor.py:733-856, 1245-1445`) | 不一致点与影响 |
|---|---|---|---|
| **一阶段打分与低分淘汰** | 17 项可配置加权公式（`touches_workflow +4`、`touches_docker +4`、`cascading_streak_bonus +4`、`service_sidecar_bonus +4`、`cross_layer_fix +3`、`multi_file +3`、`fail_streak` 最多 `+5`、`pure_test_only_penalty -2` 等），`min_score_to_keep = 8` | 无数值门槛分；在 `auditor.py:844` 按 `(-len(hard_categories), mining_path != path_b_streak_span, -len(workflows), not seesaw, not cross_layer_edit, -fail_streak, -changed_files_count)` 字典序排序 | `ci-bench-test` 能用 `min_score` 提前过滤大量低复杂度候选；`cwci` 的 13 类标签更细但没有低分截断 |
| **单仓多样性限流** | `audit_top_candidates()` 强制**每仓最多抽 2 题**（`per_repo[repo] >= 2`）进入日志下载与二阶段审计 | `intake` / `semantic` / `eval` **无单仓最终入库上限**（仅在并发构建/评测时尽量错开同仓同时跑） | 容易出现个别高产仓库占据大量审核、构建与最终题库名额 |
| **日志 Flake & 私有密钥拦截** | 一阶段对 35 行错误摘录匹配 `flake_log_patterns` + `secret_or_external_patterns`（含 `401 Unauthorized`、`AWS_ACCESS_KEY_ID`、`NPM_TOKEN`、`PYPI_API_TOKEN`、`Resource not accessible by integration`）；二阶段对完整日志匹配 `EXTERNAL_FLAKE_RE`（含 `ptrace appears to be blocked`、`LeakSanitizer may hang`、`SHA256SUMS.sig`、`This pull request changes the public API, and its description`） | 一阶段对完整日志匹配 `HARD_INFRA_LOG_RE` + `TRANSIENT_NET_LOG_RE` + `has_causal_diff_overlap`（含标识符级重叠检测），但**缺少** `secret_or_external_patterns`（401 / 密钥）及 `ptrace/LSan/SHA256SUMS.sig/PR description` 陷阱 | 需把 `ci-bench-test` 实战沉淀的密钥与 6 类伪因果陷阱正则全部合入 `cwci` 配置 |
| **信号间接性 (`signal_indirection`)** | 一阶段显式检查日志错误摘录是否直接包含修改文件 basename，未包含则标记 `indirect_high_value`；二阶段检查 `lexical_overlap`，无重叠标 `MANUAL_CAUSAL_CHECK` 防止伪因果 | 一阶段用 `has_causal_diff_overlap` 强制要求日志与补丁有文件名/目录/标识符重叠（若无直接拒收）；二阶段交由 **`Gemini 4 Neon`** 做 3 跳因果链与低信号局部性深审 | 注意权衡：真正极低信号局部性的题，日志可能只提到测试文件或抽象符号而非根因文件名，`cwci` 已有 `workflow_changed` 放行与标识符匹配，但对纯配置/Docker 报错（如环境变量/镜像层报错）需避免 `has_causal_diff_overlap` 误杀 |
| **二阶段审核方式** | `ci_bench/auditor.py` 规则打旗 + 排序 -> **人工复核** -> `export_specs` 导出 `.log`/`.patch`/`.meta.json` | **全自动流水线**：`difficulty` 静态预审 + `semantic`（8 并发 `Gemini 4 Neon` + `Citations` 逐行防幻觉校验）自动裁决 `hard` / `simple` / `outside_scope` | **`cwci` 自动化程度远高于 `ci-bench-test`**，重构时保留全自动 Neon 审核，把上游喂料质量提到 `ci-bench-test` 水准即可大幅提升产出率 |

---

### 1.7 延伸对比：离线封装、验证底座与静态质检

| 对比维度 | `ci-bench-test` 实现 | 当前 `cwci` 实现 | 可借鉴点 |
|---|---|---|---|
| **离线执行与 Verifier** | 两套方案：<br>1. `harbor_tasks/`（7 题）：手工 Dockerfile + Compose + 3 层防作弊 `test.sh` + `ci_fidelity.json`；<br>2. `harbor_tasks_gha/`（4 题）：Harbor Separate-Verifier + 官方 `actions/runner` (`runner.server`) 直接离线跑归一化真实 `.github/workflows/*.yml` + Dual-Oracle 防作弊（`workflow_tamper_check` + `test_execution_probe`） | `cwci/compiler.py` + `cwci/runtimes.py` + `cwci/packager.py`：全自动编译多条 `.github/workflows/*.yml` 为冻结 Docker 镜像 + `test.sh` + 保护区回滚 + 断言下限/抑制上限 + 3 端自动验证（`nop=0 / oracle=1 / developer=1`） | 1. 借鉴 `ci-bench-test` 对混合 OS 矩阵的纯 Linux (`x86_64`) 裁剪规则，让 `compiler.py` 能顺利编译放开 `vet()` 后的多 OS 仓库；<br>2. 借鉴 `ci_bench/task_linter.py` 增加入库前静态合规检查（防路径/密钥泄漏、零剧透、Harbor 1.4 schema）；<br>3. 借鉴 `ci-bench-test` 的 `egress_bridge_override.yaml` 与 `test_execution_probe` 思路加强防作弊 |

---

## 2. 建议的重构取舍方案（取双方所长）

如果以本仓库现有全自动流水线为骨架、完整吸收 `ci-bench-test` 的高召回/高难度收集逻辑，只需按以下 **6 项改造**即可彻底打通瓶颈：

1. **彻底移除旧版 `vet()` 入口误杀，改为 `ci-bench-test` 式「先拉 Runs、后按失败 `hosted_ubuntu` Job 筛」**：
   - 允许混合 OS 矩阵、允许 Docker/Buildx/CMake/Bazel/复合 Action、不再因无关 Job 的 `GITHUB_TOKEN`/`github.event`/`>12` matrix 一票否决整条 workflow；
   - 在 `inspect_pair()` 第一时间按 `job["labels"]`（`^ubuntu-(latest|\d+\.\d+)` + 14 个 `self_hosted_runner_patterns`）硬过滤，并先剔除 `is_gate_only` 与非 Linux Job 再做成功端 `pair_failed_job()` 配对。
2. **全面配置化（`configs/mining.default.json` + `configs/policy.json`）**：
   - 外置种子仓（合并双方重型 CI 仓库）、`exclude_repos` 黑名单、Topic + 语言混合发现查询、Diff 上下限（放宽至 `max_files: 30`、`max_commits: 8` 避免误杀 `sqlx` 类 29 文件/7 提交级联大题）、全部过滤正则与单仓入库上限（如 `max_accepted_per_repo: 3`）。
3. **补丁体量与文件数全面纳入 CI/Docker/构建配置文件**：
   - `substantive_patch_summary()` 与 `substantive_line_ceiling()` 同时计入源码文件与 `ci_build_file_patterns`（排除纯文档与生成文件），消除纯 CI/CD 与 Docker 修复在扫描期被 `< 25` 行误杀的问题；同时保留 `> 1` 文件（`>= 2` 实质文件）门槛。
4. **对齐连败优先与 Fork PR 容错**：
   - 实时窗口支持 `pull_request` + 非默认分支 `push`；
   - 连败序列（`fail_streak >= 2`）默认优先取 `first_fail_sha -> pass_sha`（失败再回退 `last_fail_sha -> pass_sha`），保留 `path_c_seesaw` 跨 workflow 跷跷板，并按需接入路径 B（主干红 → `fix(ci)/fix(build)/fix(docker)/fix(workflow)` 专项 PR）；
   - Compare 接口增加 `head_repo` 回退；增加平凡 Commit 预过滤与完整 401/密钥/6 类伪因果日志拦截。
5. **保留并发挥本仓库独有优势**：
   - 保留 `right_attempt == 1` + 修复端 Job/Step 唯一通过校验；
   - 保留 13 类（5+8）前沿高难标签与全自动 `Gemini 4 Neon` + `Citations` 3 跳因果链深审；
   - 保留跨进程 API 额度账本 + 自动续扫 + 离线 Docker 多 Workflow 编译与 Harbor 3 端自动验证。
6. **升级 `coverage` 版本号重开历史被误杀仓库**：
   - 将 `harvest/coverage/*.json` 策略版本升至 `policy: 4`，自动重扫此前被旧 `vet()` 误判为 `workflows: 0` 的全部顶级仓库。
