# GLM-5.3 评测错题取证与高难题特征分析报告

- **生成时间**：2026-12-07 11:30 CST
- **评测配置**：GLM-5.3，单题上限 `50 min (3000s)` / `150 steps`，反作弊剥离 `AGENTS.md` / `CLAUDE.md`
- **评测范围**：已发布纯 Engine B 题目 **21 题 × 3 设置 = 63 次完整评测**（`runs_nolog`、`runs_wfonly`、`runs_offline_log`）

---

## 1. 全局得分与失分概览

### 1.1 三设置通过率汇总

| 评测设置 | 设置说明 | 通过 / 总题数 | 通过率 | `0` 分数 |
|---|---|---:|---:|---:|
| `runs_nolog` | 无日志，提供仓库名、workflow 名与 Linux Job ID | 16 / 21 | 76.2% | 5 |
| `runs_wfonly` | 无日志，仅提供 workflow 文件名，不提供 Job ID | 17 / 21 | 81.0% | 4 |
| `runs_offline_log` | 公平离线日志（提供 `nop` 真实离线失败日志） | 17 / 21 | 81.0% | 4 |
| **合计** | **全部 63 次评测（已剔除 `opentofu@088ccd28` 旧探针误判）** | **50 / 63** | **79.4%** | **13** |

- **题目得分分布**：`0/3` 共 **1 题**｜`1/3` 共 **4 题**｜`2/3` 共 **2 题**｜`3/3`（全对）共 **14 题**。

### 1.2 13 个 `0` 分样本的失败形态分类

| 失败形态 | 次数 | 占比 | 涉及样本 |
|---|---:|---:|---|
| 未超时，提前交卷但真实失败 | 9 | 69.2% | `graphile/crystal` (×3，见第 2 节说明)、`LangBot #16` (×2)、`verdaccio` (×2)、`pydantic/monty #19` (`offline_log`)、`uiua` (`nolog`) |
| 达到 150 步上限后失败 | 1 | 7.7% | `PrefectHQ/fastmcp` (`offline_log`) |
| 达到 50 分钟（3000s）超时 | 3 | 23.1% | `pydantic/monty #19` (`nolog`)、`kividb #21` (`nolog`、`wfonly`) |

---

## 2. 诚信取证说明（边界与环境隐患标注）

逐条核查全部 7 道出过 `0` 分题的 `result.json`、`gha_verdict.json`、`ci_evaluation.log` 与 `codex.txt` 后，以下 **2 题存在环境或边界因素**，分析真实模型能力时需单独区分：

### 2.1 `graphile/crystal@2fb81e11`（记分 `0 / 0 / 0`）—— 疑似旧容器并发资源崩溃

- **现象**：`runs_wfonly`（2091s）与 `runs_offline_log`（1370s）中，`[Linting / ESLint]` 执行 `yarn build` **已成功通过**，`Prettier` 与 `Documentation checks` 也**全过**，全日志无任何 TypeScript 编译报错；唯独并行执行 `yarn build` 的 `[Linting / Benjie's depcheck script]` 报 `Process completed with exit code 129`（`SIGHUP` / 旧版 `4 CPU / 12g` 并发构建崩溃）。`runs_nolog`（2667s）亦报同一 `exit code 129`。
- **判断**：大概率属于旧版容器并发资源竞争问题，而非模型代码写错，**不作为真高难题模板参考**。

### 2.2 `PrefectHQ/fastmcp@88699377`（记分 `1 / 1 / 0`）—— 误改锁文件触发离线缺包

- **现象**：`runs_offline_log`（2416s，撞 150 步上限）修改 `fastmcp_slim/` 3 个源码文件的同时改动了 `uv.lock`，将 `fastapi` 升至离线缓存中不存在的 `0.141.1`，导致 `Setup uv` 报 `Failed to download fastapi==0.141.1 (Network connectivity is disabled)`；而在未改 `uv.lock` 的 `runs_nolog` 与 `runs_wfonly` 均通过。
- **判断**：属于模型误改锁文件导致的工程失误，而非核心 bug 解不出。

---

## 3. 真正打挂 GLM-5.3 的 5 道硬核题深度拆解

剔除第 2 节的 2 个边界项后，以下 **5 道题（共 9 个 `0` 分）** 均为 **100% 真实模型推理/编码失败**，集中暴露出 GLM-5.3 的 **4 类核心短板**。

### 3.1 短板一：深层语义不变量 / 编译器与虚拟机内核 bug（给日志也照样错）

#### 案例 A：`pydantic/monty@cf8c2906`（#19，得分 `0 / 1 / 0`）

- **仓库与 CI 特点**：Rust 实现的 Python 字节码虚拟机（VM）；单 `ci.yml` 包含 `test-rust`（含 `monty-datatest` 数据驱动测试）、`test-rust-crates`、`test-python`、`test-js`、`build-wasm`、`bench-test`、`lint` 等十余个跨语言 job。
- **失败实证**：
  - `runs_offline_log`（仅 **513s / 8.5 分钟**主动交卷，102 items）：仅修改 2 个测试文件（`crates/monty/tests/repl.rs`、`crates/monty/tests/suspend_positions.rs`），未修改 VM 字节码执行器的引用计数管理，导致 `monty-datatest` 真实 panic（引用计数多出未释放的 `"f": 1`）：
    ```text
    panicked at crates/monty-datatest/src/main.rs:2929:9:
    [refcount__callable_iterator.py] ref-counts mismatch
    -{"data": 2, "src": 1, "it": 1, "out": 2, "stop": 2}
    +{"stop": 2, "f": 1, "it": 1, "out": 2, "src": 1, "data": 2}
    ```
  - `runs_nolog`（3005s 超时，265 items）：同样仅改上述 2 个测试文件并残留二进制产物 `crates/monty-js/artifacts`，方向全错并耗尽 50 分钟。
- **核心错因**：面对字节码 VM 底层引用计数不变量，模型只修表层测试现象，未能定位并修复跨模块状态机根因。

#### 案例 B：`uiua-lang/uiua@2cc8f585`（得分 `0 / 1 / 1`）

- **仓库与 CI 特点**：Rust 数组编程语言编译器与文档站点；`validate.yml` 的 `test_site` 会真实编译并执行文档中的全部代码块（`markdown::text_code_blocks`）。
- **失败实证**：
  - `runs_nolog`（**840s / 14 分钟**主动交卷，73 items）：模型误判为 `site/primitives.json` 残留了 `&fetch` 的 `experimental` 标记，仅改 1 个 JSON 文件后自以为修复完成；实际未修底层网格渲染器，CI 真实 panic：
    ```text
    thread 'markdown::text_code_blocks' panicked at src/grid_fmt/metagrid.rs:231:13
    thread 'markdown::text_code_blocks' panicked at site/src/markdown.rs:771:25
    ```
- **核心错因**：被局部自测误导，未触及底层编译器/渲染模块真实缺陷。

---

### 3.2 短板二：真实数据库 Sidecar + 历史迁移链（方言与状态演进陷阱）

#### 案例 C：`langbot-app/LangBot@489d94c5`（#16，得分 `0 / 0 / 1`）

- **仓库与 CI 特点**：Python 多租户后端服务 + SQLAlchemy / Alembic 迁移；`test-migrations.yml` 启动真实 **PostgreSQL sidecar**，校验带历史数据的完整 `upgrade -> downgrade -> upgrade` 迁移链。
- **失败实证**：
  - `runs_nolog`（**1038s / 17 分钟**主动交卷，239 items，仅改 `src/langbot/pkg/persistence/mgr.py`）：踩中 PostgreSQL 严格布尔类型校验：
    ```text
    asyncpg.exceptions.DatatypeMismatchError:
    column "enabled" is of type boolean but default expression is of type integer
    ```
  - `runs_wfonly`（**815s / 13 分钟**主动交卷，172 items，仅改 `0061_scheduled_tasks.py`）：漏掉历史迁移表创建顺序依赖：
    ```text
    asyncpg.exceptions.UndefinedTableError:
    relation "workspaces" does not exist
    ```
  - 仅在 `runs_offline_log` 直接给出完整 PostgreSQL 迁移报错堆栈时通过。
- **核心错因**：容器内缺乏可一键复现的外部 PostgreSQL 迁移环境，模型静态推断难以同时兼顾数据库方言约束与历史迁移拓扑顺序。

---

### 3.3 短板三：大型 Monorepo 跨包构建与运行时环境耦合（易归因跑偏、破坏配置）

#### 案例 D：`verdaccio/verdaccio@785e58fb`（得分 `1 / 0 / 0`）

- **仓库与 CI 特点**：TypeScript / Node `pnpm` 多包 Monorepo（`packages/api`、`packages/ui-components`、`packages/auth`、`packages/config` 等）；CI 覆盖跨包 Build、Lint & Format 与分包 Vitest UI 测试。
- **失败实证**：
  - `runs_wfonly`（**2816s / 47 分钟**交卷，216 items，改了 8 个文件）：模型归因跑偏，直接改动 `packages/api/package.json`、`packages/ui-components/package.json` 依赖和 `.github/workflows/ci.yml`，导致 `[CI / Build]` 与 `[CI / Lint & Format]` 全部失败（`ERR_PNPM_TARBALL_FETCH_TARBALL`）。
  - `runs_offline_log`（**1918s / 32 分钟**交卷，201 items，改了 4 个测试/配置文件）：即便提供离线日志，模型仍错误将锅甩给 `jsdom` origin 和 `whatwg-fetch`（改动 `vitest.config.mjs`、`vitest/setup.ts`、`AuthProvider.test.tsx`、`api.test.ts`），最终 `[CI / Test / ubuntu-latest / Node 24 / ui]` 依然真实失败（`ERR_PNPM_RECURSIVE_RUN_FIRST_FAIL`）。
- **核心错因**：跨包依赖与测试运行时边界复杂，模型无法定位真正根因，反复试错最终改偏或破坏构建配置。

---

### 3.4 短板四：超大型多 Workflow / 多 Job 系统仓库，无日志时搜索空间爆炸

#### 案例 E：`kividbio/kividb@57787119`（#21，得分 `0(T) / 0(T) / 1`）

- **仓库与 CI 特点**：Rust 高性能 KV 数据库（含 `io_uring`、24 节点集群、向量检索）；包含 2 个 workflow（`ci.yml` + `linux-verification.yml`）、9 个 Linux job、1,096 个集成测试。
- **失败实证**：
  - `runs_nolog`（**3005s 超时**，93 items，**0 个有效修复**）：无日志时盲跑全量 `cargo nextest`，陷入 `src/vector/flat.rs` 慢测试死胡同。
  - `runs_wfonly`（**3005s 超时**，130 items）：后期改对了 `scripts/key_utf8_allowlist.txt`，但编译 `cargo nextest archive --features lua,tls` 自测耗时过长撞上 50 分钟超时。
- **局限反思**：在 `runs_offline_log` 下，因 `matrix_pin` 固定单分片导致 `nop` 仅剩 `[CI / lint]` 报错，模型看到日志后仅改 1 个白名单文件即可通过。此类题“无日志难、有日志易”，抗日志硬度不如 `monty` 和 `verdaccio`。

---

## 4. 真难题 vs 14 道 `1/1/1` 简单题特征对照

| 对比维度 | 易被 GLM-5.3 `1/1/1` 通过的题（14 题） | 真正能打挂 GLM-5.3 的硬核题（5 题） |
|---|---|---|
| **仓库领域** | 普通工具库、单模块 SDK、常规 CRUD 业务代码 | 编译器 / 字节码 VM / 解释器（`monty`、`uiua`）、多包 Monorepo 基础设施（`verdaccio`）、带真实 DB 迁移链的后端（`LangBot`）、存储/数据库引擎（`kividb`） |
| **CI 结构** | 单一 `pytest` / `go test` / `vitest`，无服务容器，报错直接指明文件与行号 | 数据驱动全量测试（`monty-datatest`）、真实 DB Sidecar 迁移/集成测试（PostgreSQL/MySQL）、Monorepo 跨包 Build+Lint+UI 联动、多 workflow 长链路 |
| **根因隐蔽度** | 报错堆栈直接指向出错函数，局部改 1–2 个文件即全绿 | 症状远离根因，需跨多文件维护隐式不变量（引用计数、迁移拓扑顺序、跨包类型/运行时协议），局部补丁必挂 |
| **本地复现门槛** | 在 `/app` 跑 1 秒单测即可 100% 复现 CI，极易快速试错收敛 | 依赖外部 DB sidecar、完整多包构建链或长链路集成测试，难以低成本本地复现 |
| **抗日志硬度** | 无日志也能迅速定位并一次通过 | 最高一档（`monty`、`verdaccio`）即便提供完整 `offline_log` 依然做错 |

---

## 5. 后续高难题靶向收集策略

为持续稳定压低 GLM-5.3 通过率并满足“每 3 题至少 1 题 `0/0/1` 或 `0/0/0`”的质量红线，后续收题与筛选重点锁定以下方向：

### 5.1 优先收割的 3 类黄金仓库（即使给日志也易错）

1. **编译器 / 字节码虚拟机 / 解释器 / 类型检查器 / 静态分析器**
   - 代表：`pydantic/monty`、`uiua-lang/uiua` 及同类 Rust / C++ / Go 语言基础设施与编译器仓库。
   - 优势：数据驱动测试与隐式语义不变量多，模型极易只改表面测试而在 `offline_log` 下照样失败。
2. **带真实数据库或中间件 Sidecar 的状态演进与并发题**
   - 代表：`LangBot`（PostgreSQL + Alembic 迁移）、`mautic`（MySQL 8.4 + MariaDB + SimpleSAMLphp）、分布式 KV / 消息队列 / 存储引擎。
   - 优势：无日志下本地难以复现真实 DB 方言和并发状态，`nolog` / `wfonly` 失分率极高。
3. **大型多包 Monorepo 跨包构建与集成测试题**
   - 代表：`verdaccio`、`gronxb/hot-updater`、`BytePioneer-AI/codex-host` 等跨子包 / 跨语言（Rust+TS / Python+Rust）仓库。
   - 优势：跨包协议、构建链路与运行时环境高度耦合，模型容易改偏方向或破坏构建。

### 5.2 质量与诚信防线

1. **避免 `nop` 仅挂 `lint` / 白名单的弱题**：入库前优先确认 `nop` 阶段存在真实核心单元、集成、迁移或构建测试失败，而非仅靠修改 1 个静态配置/白名单即可绕过。
2. **严守“绝不掺水”取证红线**：凡出现 `exit code 129`、超时 flake、防作弊探针异常或锁文件缓存异常的 `0` 分，必须逐条查实底层日志，确保每一个计入统计的 `0` 分都 100% 是模型真实错误。
