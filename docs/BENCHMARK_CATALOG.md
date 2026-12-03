# CrossWorkFlowCI-Factory Pure-Linux Harbor Benchmark Catalog

> 存储路径：`harbor_tasks/`
> 统一规范：Harbor `0.27.0`（`schema_version = "1.4"`）、**100% 真实 GitHub Actions CI 错误**（零构造题）、**零剧透 `instruction.md`**、**完整未删减原始 GHA 失败日志**（只读 `/ci_context/logs/`）、剥离 git history（`orphan baseline`）、**支持内核级 `[agent] network_mode = "allowlist"`**（配合 `scripts/egress_bridge_override.yaml`）、**`[verifier] network_mode = "no-network"`**、全部通过 `cwci lint-tasks` 与 **`nop=0.0` / `oracle=1.0` / `developer=1.0`** 三端 QA 门禁。

---

## 高难纯 Linux CI/CD 题目清单（11 题 / 10 仓库 · 多容器 / 级联多提交 / 多 Workflow 回归）

| # | Task Slug | 仓库 & 架构拓扑 | 失败 → 修复范围 | GitHub Actions 失败 Run & Compare | QA (`nop`/`oracle`/`developer`) |
|---|---|---|---|---|---|
| 1 | `fyne-io-fyne-2f356175-54999eb5-2bbd6347a9-5de83c718f` | `fyne-io/fyne`<br>Go 1.22.0 + Go 1.27.2 + **2 Workflows / 3 Jobs** | **4 files / 21L** | [Fail Run](https://github.com/fyne-io/fyne/actions/runs/38071475677) · [Compare](https://github.com/fyne-io/fyne/compare/2f35617573df...54999eb5f1e8) | `0.0` / `1.0` / `1.0` |
| 2 | `gravitl-netmaker-091a4a8a-54697ba8-f131da4502-5b72c7f866` | `gravitl/netmaker`<br>Go 1.26.0 + 3 Jobs | **6 files / 109L** | [Fail Run](https://github.com/gravitl/netmaker/actions/runs/37571721634) · [Compare](https://github.com/gravitl/netmaker/compare/091a4a8aeff2...54697ba89a9a) | `0.0` / `1.0` / `1.0` |
| 3 | `infisical-gateway` | `Infisical/infisical`<br>Linux Offline CI | **4 files / 21L** | [Fail Run](https://github.com/Infisical/infisical/actions/runs/34163729813) · [Compare](https://github.com/Infisical/infisical/compare/b2c403e3264f...1d1bb13e10fa) | `0.0` / `1.0` / `1.0` |
| 4 | `jnosql-807` | `eclipse-jnosql/jnosql`<br>Linux Offline CI | **1 files / 16L** | [Fail Run](https://github.com/eclipse-jnosql/jnosql/actions/runs/38084743110) · [Compare](https://github.com/eclipse-jnosql/jnosql/compare/61eb6bb2618e...f9bdf9cea2f2) | `0.0` / `1.0` / `1.0` |
| 5 | `linuxfoundation-insights-76481363-e8a7f055-2c7dc34ac2-c1f42506e0` | `linuxfoundation/insights`<br>Node 24 + **4 Workflows / 4 Jobs** | **9 files / 57L** | [Fail Run](https://github.com/linuxfoundation/insights/actions/runs/46642606734) · [Compare](https://github.com/linuxfoundation/insights/compare/76481363cd2c...e8a7f055518f) | `0.0` / `1.0` / `1.0` |
| 6 | `mng-dev-ai-agentrove-648724a1-75614505-fe832da422-9b906c4d0c` | `Mng-dev-ai/agentrove`<br>Python 3.12 + 2 Jobs | **5 files / 59L** | [Fail Run](https://github.com/Mng-dev-ai/agentrove/actions/runs/42457580122) · [Compare](https://github.com/Mng-dev-ai/agentrove/compare/648724a14e42...756145052929) | `0.0` / `1.0` / `1.0` |
| 7 | `mng-dev-ai-agentrove-a34f0b00-c016e573-4ac9ceaba4-1c0a40bdf9` | `Mng-dev-ai/agentrove`<br>Node 20 + 3 Jobs | **4 files / 53L** | [Fail Run](https://github.com/Mng-dev-ai/agentrove/actions/runs/40588247517) · [Compare](https://github.com/Mng-dev-ai/agentrove/compare/a34f0b00eb42...c016e573a9ee) | `0.0` / `1.0` / `1.0` |
| 8 | `openfrontio-openfrontio-2135e26a-4f9d37ff-a80574b822-9946f81a2f` | `openfrontio/OpenFrontIO`<br>Node 24 + 2 Jobs | **7 files / 97L** | [Fail Run](https://github.com/openfrontio/OpenFrontIO/actions/runs/35416209591) · [Compare](https://github.com/openfrontio/OpenFrontIO/compare/2135e26ae6fc...4f9d37ffecbd) | `0.0` / `1.0` / `1.0` |
| 9 | `opentofu-opentofu-088ccd28-8e309ee7-c7c2cfadf3-9803a00294` | `opentofu/opentofu`<br>Go 1.27.1 | **6 commits / 7 files / 197L** | [Fail Run](https://github.com/opentofu/opentofu/actions/runs/35895999134) · [Compare](https://github.com/opentofu/opentofu/compare/088ccd28d5eb...8e309ee757e6) | `0.0` / `1.0` / `1.0` |
| 10 | `sei-protocol-sei-chain-0ada2eba-6d8f4ad5-abaa57bda2-ad4d14144b` | `sei-protocol/sei-chain`<br>Go 1.27.4 | **5 files / 59L** | [Fail Run](https://github.com/sei-protocol/sei-chain/actions/runs/44114842784) · [Compare](https://github.com/sei-protocol/sei-chain/compare/0ada2eba9c83...6d8f4ad549f1) | `0.0` / `1.0` / `1.0` |
| 11 | `tencentcloud-cubesandbox-fa21ae21-ff813eef-8ebbf832e3-63927c8754` | `TencentCloud/CubeSandbox`<br>Node 22 + **2 Workflows / 2 Jobs** | **13 files / 103L** | [Fail Run](https://github.com/TencentCloud/CubeSandbox/actions/runs/43697272425) · [Compare](https://github.com/TencentCloud/CubeSandbox/compare/fa21ae21262f...ff813eef8a4f) | `0.0` / `1.0` / `1.0` |
