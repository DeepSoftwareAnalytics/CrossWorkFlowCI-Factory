# CrossWorkFlowCI-Factory 仓库逻辑重构与采集门禁对齐设计文档

> **状态**：实验已暂停（已写入 `HardCI-300/harbor-intake/user-hold.json`，所有后台采集/构建/评测守护进程已停机），等待按本文档重构仓库逻辑后重启新一轮采集。  
> **基准目标**：构建面向强 Coding Agent（如 Claude Code + GLM-5.3 / Gemini 4 Neon）的**高难度、纯 Linux 容器离线可复现、3 层防作弊** CI/CD 故障修复基准，聚焦近期真实 GitHub Actions 执行记录（90 天日志保留期内归档，避免数据污染）。

---

## 1. 当前基线与停机前诊断总结

| 维度 | 停机前状态 | 说明 |
|---|---|---|
| **主线纯实采已验收（`campaign-100`）** | `8 / 100` 题 | 通过 Harbor 三端离线验证（`nop=0, oracle=1, developer=1`） |
| **发布仓库总题库（`harbor_tasks/`）** | `55` 题 | 含 8 题主线 + 47 题归档的 Tier-2 PR Backport 验证题 |
| **审核模型** | 已切至 `Gemini 4 Neon` (`gemini-4-neon-high`) | 替换此前触发 `400 FAILED_PRECONDITION` 地域限制的 Carbon 模型，8 路并发验证通过 |
| **核心瓶颈结论** | **旧版在线 Fork 重跑时代的 `vet()` 过度拦门 + 配置/行数口径错位** | 大量顶级重型 CI 仓库在第一关被标成 `workflows: 0`，且纯 CI/CD / Docker 修复被源码行数门槛误杀 |

---

## 2. 现有逻辑与目标标准（1–4 节）逐项差异对照

### 2.1 最致命的历史遗留不一致：`cwci/miner.py:vet()` 在扫描入口误杀真实工业 CI

`vet()`（`cwci/miner.py:140-185`）原本是为旧版“在线 GitHub Actions Fork 重跑”编写的约束，迁移到**本地离线 Docker 编译**后未放开，导致与目标标准严重冲突：

| 冲突点 | 当前 `cwci` 实际逻辑 | 目标标准要求 | 造成的影响 |
|---|---|---|---|
| **多 OS 矩阵一票否决** (`cwci/miner.py:170`) | 要求整份 workflow 的**全部** `runs-on` 均为 `ubuntu-latest/22.04/24.04`；只要矩阵含 `macos`/`windows` 或 `ubuntu-26.04` 就整条 workflow 拒绝 | 剔除**仅在** Windows/macOS/GPU 失败的案例；只要失败的实质性 Job 运行在 `ubuntu-latest/22.04/24.04/26.04` 即保留 | 绝大多数主流仓库（`sqlx`、`mypy`、`gorm`、`polars`、`vite` 等）主 CI 均含三平台矩阵，直接被标 `workflows: 0` |
| **极窄 Action 白名单** (`cwci/miner.py:177`) | 仅放行 15 个硬编码 Action，出现 `docker/setup-buildx-action`、`docker/build-push-action`、`gradle/actions`、`codecov`、`./.github/actions/*` 等即拒收整条 workflow | **不得把真正的 CI/CD 与 Docker 问题筛掉**；离线可编译性应由下游 `compiler.py` 按目标 Job 判定，而非在扫描入口一刀切 | `opa`、`cedar`、`conftest` 等大量重型 CI 仓库连历史 runs 都未被扫描 |
| **整文件敏感词一票否决** (`cwci/miner.py:144-150`) | YAML 任意位置出现 `GITHUB_TOKEN`、`secrets.`、`deploy`、`publish`、`schedule: cron`、`github.event`、`github.ref` 就整条拒绝 | 仅剔除**目标失败作业本身**依赖外部私有仓库、私有 registry token 或组织密钥的案例 | 几乎所有带 `if: github.event_name == 'pull_request'` 或末尾 upload/codecov 步骤的 `ci.yml` 全被误杀 |
| **全矩阵上限 `<= 12` & 每仓最多 3 条 workflow** (`cwci/miner.py:183, 742`) | 矩阵展开超过 12 个 Job 直接丢弃；新仓最多只扫 3 条 workflow | 不应因多维测试矩阵规模大而丢弃重型 CI 仓库 | 多版本/多数据库/多特性矩阵（常见 15–40 Jobs）被全部抛弃 |

### 2.2 体量门禁、Runner 校验、挖掘路径与配置化不一致

| 维度 | 当前 `cwci` 实际逻辑 | 目标标准要求 | 改造方向 |
|---|---|---|---|
| **纯 CI/CD 与 Docker 补丁有效行误杀** (`cwci/core.py:120-189`, `cwci/miner.py:786-793`) | `patch_summary()` 与 `patch_line_ceiling()` 只统计源码扩展名（`CODE`），**完全忽略** `.github/workflows/*.yml`、`Dockerfile`、`docker-compose.yml`、`Makefile`、`CMakeLists.txt`、`Cargo.toml`、`pyproject.toml`、`go.mod`、`package.json` 的改动行 | 避坑第 2 条：禁止强制要求改业务源码（如 `.py`），不筛掉 Docker / workflow / 构建系统修复；基础体量门禁 `total_changes >= 3`，二阶段深审按总改动行 `>= 35`（或等效 `>= 25` 有效行，含 CI/构建配置）与 `> 1` 文件筛选 | 将 `CI_BUILD_CONFIG_RE` 文件的实质改动行纳入 `effective_lines` / `ceiling` 统计，纯 CI/Docker 多文件修复不再被误杀 |
| **扫描阶段缺失 `job["labels"]` Linux 托管 Runner 硬门禁** (`cwci/miner.py:801`) | 扫描阶段未校验失败 Job 的 `labels` 是否为托管 `ubuntu-*`（`ubuntu-latest/22.04/24.04/26.04`），拖到 Neon 深审后甚至镜像构建期才淘汰 GPU / 自托管任务 | 扫描期即按 `job["labels"]` 分类（`hosted_ubuntu` / `hosted_macos` / `hosted_windows` / `self_hosted_or_custom`），直接剔除非托管 Linux 与 GPU/自托管失败 | 提前到 `inspect_pair()` 拦截，省去无效的日志归档、Neon 深审与源码拉取 |
| **日志级私有认证与密钥拦截不全** (`cwci/miner.py:518-537`) | 已有 `Failed to DeleteArtifact`、失联、502/503/504、超时、限流、磁盘满拦截，但缺私有认证与密钥报错模式 | 明确拦截 `401 Unauthorized`、`Resource not accessible by integration`、`AWS_ACCESS_KEY_ID`、`NPM_TOKEN`、`PYPI_API_TOKEN`、`DOCKERHUB_TOKEN` | 补全到配置驱动的 `secret_or_external_patterns` 并在日志扫描期拦截 |
| **在线扫描窗口漏掉非默认分支 `push`** (`cwci/miner.py:918`) | 实时窗口只拉 `event=pull_request`，漏掉了非默认分支的 `push` | 路径 A 覆盖 `pull_request` + 非默认分支 `push`（默认排除 `main`/`master`/`develop`/`dev`/`canary`/`nightly`/`next` 等默认分支 `push`） | `window()` 同步支持配置项 `include_non_default_branch_push` |
| **缺少路径 B（主干红 → 专项修复 PR 变绿）** | 目前只有 PR/分支内红转绿（单步、连败跨度 `Path B-streak`、跨 Workflow 跷跷板 `Path C`） | 补充检索近期合并的 `fix(ci)` / `fix(build)` / `fix(docker)` / `fix(workflow)` 专项 PR，校验 `base.sha` 在 `ubuntu-*` 失败、`head.sha` 将同一 workflow 修绿 | 新增独立、低配额的 `fix_pr` 挖掘通道并汇入统一 `candidate.json` 格式 |
| **仓库池、黑名单与正则硬编码** (`cwci/miner.py:461-558`) | 189 个种子仓、语言搜索查询与过滤正则全部硬编码在脚本中，且无 `exclude_repos` 黑名单 | 所有采集参数外置到 `configs/*.json`（禁止脚本硬编码）；显式屏蔽超大不可构建仓（`torvalds/linux`、`llvm/llvm-project`、`chromium/chromium`、`rust-lang/rust`、`ClickHouse/ClickHouse`、`electron/electron`、`NixOS/nixpkgs`、`DefinitelyTyped/DefinitelyTyped`、`Homebrew/homebrew-core`） | 拆出 `configs/mining.default.json`、`configs/mining.systems_60d.json` 与 `configs/policy.json` |

---

## 3. 目标标准与高难分类体系（5 + 8 = 13 类并列收集）

### 3.1 论文《CI-Repair-Bench》四大避坑铁律
1. **避免水题泛滥**：在扫描期与深审期双重剔除纯 lint / format / spell / docs / label / changelog / codecov / gate-only summary 作业。
2. **绝不把真正的 CI/CD 问题筛掉**：允许任意多语言栈与纯 CI/Docker/构建配置修复进入；保留多维测试矩阵中所有 Linux 关联 Job。
3. **禁止依赖在线 GitHub Actions 重跑**：所有环境冻结为本地纯 Linux Docker 镜像（`@sha256:` 固定基础镜像、预暖依赖缓存、无宿主机外网依赖）。
4. **3 层防作弊验证**：
   - 静态补丁守卫（禁止 `continue-on-error: true`、`#[ignore]`、`t.Skip`、`pytest.mark.skip`、`@Disabled`、`|| true` 等弱化检查）；
   - 保护区回滚与完整性校验（`protected-zone.tar` + `protected-tests.z` + 断言下限/抑制上限）；
   - 三端离线实跑门禁（`nop == 0` 且精确命中历史错误签名、`oracle == 1`、`developer == 1`，全程 `--network none`）。

### 3.2 硬性过滤门禁（一阶段扫描 + 二阶段因果深审）
- **纯因果与最小切片**：
  - `compare.status == "ahead"`（彻底剔除 `diverged`）；
  - 过滤默认分支（`main`/`master`/`develop`/`dev`/`trunk`/`canary`/`nightly`/`next` 及 `release/*`/`hotfix/*`）的 `push` 事件；
  - 要求 `right_attempt == 1`（排除靠人工反复 Re-run 碰运气变绿的 Flaky 跑次）；
  - 基础体量：`min_changes >= 3`、`num_commits <= 4`（连败跨度 `fail_streak >= 2` 或跷跷板放宽至 `<= 6`~`8`）、`num_files <= 25`（合并提交 `<= 8`）、`total_changes <= 1200`；
  - 入队体量（对齐 `ci-bench-test`）：`minimum_changed_files >= 2`（`> 1` 个实质代码或 CI/构建文件，不计纯文档与生成文件）、有效改动行 `>= 25`（约 `>= 35` 原始 diff 行，**同时计入源码与 CI/构建配置**）。
- **纯 Linux 托管容器门禁**：
  - 失败的实质性 Job 的 Runner `labels` 必须命中托管 Linux（`^ubuntu-(latest|\d+\.\d+)`）；
  - 剔除仅在 Windows / macOS / GPU (CUDA/ROCm) / `self-hosted` 失败的案例；
  - 剔除日志或目标 Job 依赖私有仓、私有 registry token、组织密钥（`AWS_ACCESS_KEY_ID`、`NPM_TOKEN`、`PYPI_API_TOKEN`、`401 Unauthorized`、`Resource not accessible by integration`）的案例。
- **低信号局部性 / 跨层因果深审（`Gemini 4 Neon`）**：
  - 要求报错与根因分离（非编译器直接指明行号的局部单点修改）；
  - 要求可验证的 `>= 3` 跳因果依赖链（`len(dependency_chain) >= 3`）+ 精确代码行/日志引用（`Citations` 校验）+ 回归约束说明；
  - 优先截取连败起点 `first_fail_sha -> pass_sha`（`prefer_first_fail_on_streak = true`），保留多轮级联掩盖效应。

### 3.3 13 类高难故障并行采集（原 5 类 + 扩展 8 类，逻辑 `OR` 平权 + 多标签叠加）

| 分组 | 类别标识 | 覆盖场景 |
|---|---|---|
| **基础 5 类** | `cascading_repair_streak` | 多轮连败级联跨层故障（`fail_streak >= 2`，优先取首次失败起点 `first_fail_sha`） |
| | `compiler_abi_codegen` | 32 位 `i686` 交叉编译、`mypyc`/LLVM/JIT 代码生成与 ABI 溢出约束 |
| | `multi_service_topology` | 多容器多方言数据库迁移与协议恢复（Postgres/pgvector/PostGIS/TimescaleDB、MariaDB、MySQL、ClickHouse、Redis/Valkey） |
| | `monorepo_multi_module` | 单仓库多模块/多 `go.mod`/多 crate/多 package 依赖与离线构建编排 |
| | `cross_layer_architecture` | CI/构建配置 + 业务源码跨层修改、架构依赖边界门禁、运行时缓存与时钟语义 |
| **扩展 8 类** | `cross_workflow_seesaw` | 同一 PR 多 Workflow 跷跷板回归（修好 W1 导致 W2 失败，最终全绿），Verifier 同时校验多条 Workflow |
| | `polyglot_ffi_idl` | `PyO3`/`maturin`、`pybind11`/`nanobind`、`cython`、`napi-rs`、`cgo`、Protobuf/gRPC/FlatBuffers/Arrow 跨语言契约 |
| | `wasm_cross_target` | WASM/WASI 组件模型（`.wat`/`.wit`）、`musl` 静态链接、`no_std` 异构目标 |
| | `sanitizer_memory_safety` | `ASan`/`UBSan`/`TSan`/`Valgrind`、SIMD 对齐与自定义内存分配器故障 |
| | `compiler_planner_solver` | SQL 查询优化器/下推、AST/SSA 类型推导与策略引擎求解（DataFusion、Polars、DuckDB、swc、oxc、OPA/CUE/CEL） |
| | `messaging_storage_sidecar` | `RabbitMQ/AMQP`、`NATS`、`Kafka`、`Memcached`、`MinIO/S3` 异步消息与存储 sidecar |
| | `protocol_concurrency_state` | Raft 共识、连接池租约、死锁/信号量、TLS/HTTP2/QUIC 流状态机 |
| | `property_stateful_simulation` | `Hypothesis`、`proptest`、`fast-check`、有状态模拟与 shrinking 反例 |

---

## 4. 新仓库重构架构与模块改造清单

### 4.1 声明式配置体系（`configs/`）
不再在 Python 脚本中硬编码仓库列表、时间窗、黑名单或过滤正则，统一收口到：
- `configs/mining.default.json`：
  - `window`: 滚动窗口天数（默认 `90` 天，或显式 `start..end`）；
  - `repo_selection`: `seed_repos`（融合原 189 仓 + `ci-bench-test` 重型系统/DB/构建工具仓）、`exclude_repos`（超大不可构建仓黑名单）、`discovery_queries`（按 topic/language 分桶的 GitHub Search 规则）、`min_stars`（默认 `>= 300` 或按配置指定）；
  - `mining`: `events`（`pull_request` + `include_non_default_branch_push: true`）、`enable_fix_pr_path_b: true`、`prefer_first_fail_on_streak: true`、`diff_limits`（`min_changes: 3`, `max_files: 25`, `max_changes: 1200`, `max_commits: 4`, `max_commits_streak: 6`, `max_merge_files: 8`）；
  - `filters`: `default_branches`、`trivial_workflow_patterns`、`trivial_job_or_step_patterns`、`trivial_commit_patterns`、`flake_log_patterns`、`secret_or_external_patterns`、`ci_build_file_patterns`、`self_hosted_runner_patterns`、`allowed_ubuntu_runner_pattern`（`^ubuntu-(latest|\d+\.\d+)`）。
- `configs/mining.systems_60d.json`：可选 60 天深度系统/数据库/编译器专项池。
- `configs/policy.json`：入队与验收门槛（`minimum_changed_files: 2`、`minimum_developer_effective_lines: 25`、`require_path_a_or_b_pr: true`、`exclude_tier2_backport: true`、`review_model: "gemini-4-neon-high"`、可选 `max_tasks_per_repo` / `max_tasks_per_category` 防单一仓库或单一类别刷屏）。

### 4.2 核心模块逐一改造

1. **`cwci/config.py`（新增）**：
   - 加载并校验 `configs/mining.*.json` 与 `configs/policy.json`，编译正则表供 `core.py`、`miner.py`、`auditor.py` 共享，彻底消除硬编码。
2. **`cwci/core.py`**：
   - 保留 `patch_summary()` 现有对源码文件的统计语义（兼容既有单测），同时新增 `substantive_patch_summary()` 与 `substantive_line_ceiling()`：将 `ci_build_file_patterns`（`.github/workflows/*.yml`、`Dockerfile`、`docker-compose*.yml`、`CMakeLists.txt`、`Makefile`、`Cargo.toml`、`pyproject.toml`、`go.mod`、`package.json`、`pom.xml`、`build.gradle*` 等，排除纯文档与生成文件）的实质增删行纳入文件数与有效行计数，**彻底解决纯 CI/CD 与 Docker 修复被误杀的问题**。
3. **`cwci/miner.py`（核心重构）**：
   - **替换旧版 `vet()`**：拆分为面向**离线编译**的轻量级预检 `vet_workflow_offline()`：
     - 不再因为矩阵含 `macos`/`windows`、`count > 12`、出现白名单外 Action 或非目标 Job 出现 `GITHUB_TOKEN`/`github.event` 而否决整条 workflow；
     - 仅校验 YAML 合法、非纯文档/发布/lint 命名、至少包含 1 个可运行在 Linux (`ubuntu-*`) 的非平凡 Job。
   - **前置 `job["labels"]` 托管 Linux 硬门禁**：
     - 在 `inspect_pair()` 检查每个失败的实质性 Job 的 `labels`，仅保留至少包含 1 个 `hosted_ubuntu`（`^ubuntu-(latest|\d+\.\d+)`）非平凡失败 Job 且不含 `self-hosted`/GPU 独占失败的候选。
   - **补全日志级私有认证/密钥拦截**：
     - 合并 `flake_log_patterns` + `secret_or_external_patterns`（含 `401 Unauthorized`、`Resource not accessible by integration`、`AWS_ACCESS_KEY_ID`、`NPM_TOKEN`、`PYPI_API_TOKEN`）。
   - **补全双路径挖掘**：
     - **路径 A**：支持 `pull_request` + 非默认分支 `push`，连败优先截取 `first_fail_sha -> pass_sha`（同时保留单步与跨 Workflow 跷跷板）；
     - **路径 B（新增）**：针对配置仓搜索近期已合并的 `fix(ci)` / `fix(build)` / `fix(docker)` / `fix(workflow)` 专项 PR，校验 `base.sha` 在 `ubuntu-*` 上有非平凡失败且 `head.sha` 使同一 workflow 首次运行即通过（`run_attempt == 1`）。
   - **接入 `exclude_repos` & 升级 `coverage` 策略版本号**：
     - 将 `coverage/*.json` 的 `policy` 版本从 `3` 升级为 `4`（`offline-linux-v4`），自动重扫此前被旧 `vet()` 误判为 `workflows: 0` 的全部顶级仓库。
4. **`cwci/auditor.py`**：
   - 默认审核模型固定为 `gemini-4-neon-high`；
   - `collect()` 统一使用 `substantive_changed_files()` 与 `substantive_line_ceiling()` 判定 `> 1` 文件与 `>= 25` 有效行；
   - 支持从 `configs/policy.json` 读取可选的单仓上限（如每仓最多入选 3–5 题）以保证 100 题库的高仓库多样性；
   - 保持 13 类高难标签并列平权路由与 `>= 3` 跳因果链闭环审计。
5. **`cwci/compiler.py` / `cwci/runtimes.py` / `cwci/packager.py`**：
   - 当某 workflow 含多 OS 矩阵时，仅编译其中 Linux (`ubuntu-*`) 相关 Job（保留完整 Linux 多维矩阵，剔除 macOS/Windows cell），确保放开 `vet()` 后下游能顺畅离线构建；
   - 保持 `render_task_instruction` 修复、3 层防作弊、Harbor 1.4 零剧透打包与 100 题自动停机不变。

---

## 5. 重构实施顺序与重启前验收清单

1. **Step 1（配置化改造）**：新增 `cwci/config.py`、`configs/mining.default.json`、`configs/mining.systems_60d.json`，将硬编码仓库池、黑名单、过滤正则全部外置。
2. **Step 2（补丁统计与扫描入口重构）**：更新 `cwci/core.py` 纳入 CI/构建配置文件有效行；重构 `cwci/miner.py` 替换旧 `vet()`、加入 `job["labels"]` 托管 `ubuntu-*` 硬门禁、补全 401/密钥日志拦截与非默认分支 `push`、升级 `coverage` 至 `policy: 4`。
3. **Step 3（接入路径 B 专项修复 PR 挖掘器）**：在 `cwci/miner.py` 增加 `fix(ci)/fix(build)/fix(docker)/fix(workflow)` 已合并 PR 的 `base.sha` 红 → `head.sha` 绿核验通道。
4. **Step 4（多 OS 矩阵 Linux 切片编译核验）**：核对 `cwci/compiler.py` 对混合 OS 矩阵（Linux + macOS/Windows）的裁剪逻辑，保证只保留并完整运行全部 Linux 矩阵组合。
5. **Step 5（单测 + 小规模干跑验收）**：
   - 补充覆盖新 `vet_workflow_offline()`、纯 CI/Docker 多文件补丁、`job["labels"]` 过滤、`exclude_repos`、401/密钥日志拦截、路径 B 挖掘的单元测试，确保全部单测通过；
   - 选 5 个此前被旧 `vet()` 误杀的顶级仓库（如 `open-policy-agent/opa`、`launchbadge/sqlx`、`python/mypy`、`go-gorm/gorm`、`vitejs/vite`）做一次干跑验证确认能够顺利扫出高难候选并编译通过；
   - 移除 `HardCI-300/harbor-intake/user-hold.json`，重新拉起全套 `cwci` 守护进程继续采集。
