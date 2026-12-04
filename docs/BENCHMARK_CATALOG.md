# CrossWorkFlowCI-Factory Pure-Linux Harbor Benchmark Catalog

> 存储路径：`harbor_tasks/`
> 统一规范：Harbor `0.27.0`（`schema_version = "1.4"`）、**100% 真实 GitHub Actions CI 错误**（零构造题）、**零剧透 `instruction.md`**、**完整未删减原始 GHA 失败日志**（只读 `/ci_context/logs/`）、剥离 git history（`orphan baseline`）、**支持内核级 `[agent] network_mode = "allowlist"`**（配合 `scripts/egress_bridge_override.yaml`）、**`[verifier] network_mode = "no-network"`**、全部通过 `cwci lint-tasks` 与 **`nop=0.0` / `oracle=1.0` / `developer=1.0`** 三端 QA 门禁。

---

## 高难纯 Linux CI/CD 题目清单（2 题 / 2 仓库 · 多容器 / 级联多提交 / 多 Workflow 回归）

| # | Task Slug | 仓库 & 架构拓扑 | 失败 → 修复范围 | GitHub Actions 失败 Run & Compare | QA (`nop`/`oracle`/`developer`) |
|---|---|---|---|---|---|
| 1 | `opentofu-opentofu-088ccd28-8e309ee7-c7c2cfadf3-9803a00294` | `opentofu/opentofu`<br>Go 1.27.1 | **6 commits / 7 files / 197L** | [Fail Run](https://github.com/opentofu/opentofu/actions/runs/35895999134) · [Compare](https://github.com/opentofu/opentofu/compare/088ccd28d5eb...8e309ee757e6) | `0.0` / `1.0` / `1.0` |
| 2 | `tencentcloud-cubesandbox-fa21ae21-ff813eef-8ebbf832e3-63927c8754` | `TencentCloud/CubeSandbox`<br>Node 22 + **2 Workflows / 2 Jobs** | **13 files / 103L** | [Fail Run](https://github.com/TencentCloud/CubeSandbox/actions/runs/43697272425) · [Compare](https://github.com/TencentCloud/CubeSandbox/compare/fa21ae21262f...ff813eef8a4f) | `0.0` / `1.0` / `1.0` |
