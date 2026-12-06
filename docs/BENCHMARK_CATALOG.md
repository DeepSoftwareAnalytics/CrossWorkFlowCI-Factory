# CrossWorkFlowCI-Factory Pure-Linux Harbor Benchmark Catalog

> 存储路径：`harbor_tasks/`
> 统一规范：Harbor `0.27.0`（`schema_version = "1.4"`）、**100% 真实 GitHub Actions CI 错误**（零构造题）、**零剧透 `instruction.md`**、**完整未删减原始 GHA 失败日志**（只读 `/ci_context/logs/`）、剥离 git history（`orphan baseline`）、**支持内核级 `[agent] network_mode = "allowlist"`**（配合 `scripts/egress_bridge_override.yaml`）、**`[verifier] network_mode = "no-network"`**、全部通过 `cwci lint-tasks` 与 **`nop=0.0` / `oracle=1.0` / `developer=1.0`** 三端 QA 门禁。

---

## 高难纯 Linux CI/CD 题目清单（11 题 / 10 仓库 · 多容器 / 级联多提交 / 多 Workflow 回归）

| # | Task Slug | 仓库 & 架构拓扑 | 失败 → 修复范围 | GitHub Actions 失败 Run & Compare | QA (`nop`/`oracle`/`developer`) |
|---|---|---|---|---|---|
| 1 | `beclab-olares-5e4f9b11-f82c07dc-edf3b318a9-gha` | `beclab/Olares`<br>Runner.Client (Separate-Verifier) | **7 files / 36L** | [Fail Run](https://github.com/beclab/Olares/actions/runs/34451315547) · [Compare](https://github.com/beclab/Olares/compare/5e4f9b115603...f82c07dc1fe2) | `0.0` / `1.0` / `1.0` |
| 2 | `gnolang-gno-ae92badc-5f478585-392c4213d5-gha` | `gnolang/gno`<br>Runner.Client (Separate-Verifier) | **3 commits / 12 files / 50L** | [Fail Run](https://github.com/gnolang/gno/actions/runs/44673356472) · [Compare](https://github.com/gnolang/gno/compare/ae92badc96c8...5f478585d0f9) | `0.0` / `1.0` / `1.0` |
| 3 | `go-gorm-gorm-a40a670a-ce74a586-6b37cd55fb-gha` | `go-gorm/gorm`<br>Runner.Client (Separate-Verifier) | **5 files / 100L** | [Fail Run](https://github.com/go-gorm/gorm/actions/runs/42789583524) · [Compare](https://github.com/go-gorm/gorm/compare/a40a670a7835...ce74a586190f) | `0.0` / `1.0` / `1.0` |
| 4 | `graphile-crystal-2fb81e11-1f4f6efe-61831d3825-gha` | `graphile/crystal`<br>Runner.Client (Separate-Verifier) + 4 Jobs | **8 files / 1256L** | [Fail Run](https://github.com/graphile/crystal/actions/runs/40502503525) · [Compare](https://github.com/graphile/crystal/compare/2fb81e11d3b8...1f4f6efe28df) | `0.0` / `1.0` / `1.0` |
| 5 | `haivision-srt-dacf3845-c25a91f5-35e3033a06-gha` | `Haivision/srt`<br>Runner.Client (Separate-Verifier) | **3 commits / 7 files / 44L**（`streak=2`） | [Fail Run](https://github.com/Haivision/srt/actions/runs/47329549789) · [Compare](https://github.com/Haivision/srt/compare/dacf384556cc...c25a91f565da) | `0.0` / `1.0` / `1.0` |
| 6 | `nvidia-nemo-labs-oo-agents-a7a616fc-c2ced3e8-54c9ba027f-gha` | `NVIDIA-NeMo/labs-OO-Agents`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **6 files / 46L** | [Fail Run](https://github.com/NVIDIA-NeMo/labs-OO-Agents/actions/runs/40705229734) · [Compare](https://github.com/NVIDIA-NeMo/labs-OO-Agents/compare/a7a616fc5459...c2ced3e8aa12) | `0.0` / `1.0` / `1.0` |
| 7 | `openfrontio-openfrontio-2135e26a-4f9d37ff-5b6661f2b9-gha` | `openfrontio/OpenFrontIO`<br>Runner.Client (Separate-Verifier) | **7 files / 97L** | [Fail Run](https://github.com/openfrontio/OpenFrontIO/actions/runs/35416209591) · [Compare](https://github.com/openfrontio/OpenFrontIO/compare/2135e26ae6fc...4f9d37ffecbd) | `0.0` / `1.0` / `1.0` |
| 8 | `opentofu-opentofu-088ccd28-8e309ee7-0568d12013-gha` | `opentofu/opentofu`<br>Runner.Client (Separate-Verifier) | **7 files / 197L** | [Fail Run](https://github.com/opentofu/opentofu/actions/runs/35895999134) · [Compare](https://github.com/opentofu/opentofu/compare/088ccd28d5eb...8e309ee757e6) | `0.0` / `1.0` / `1.0` |
| 9 | `opentofu-opentofu-d54ac27b-b1ee70bf-62bdbbfb04-gha` | `opentofu/opentofu`<br>Runner.Client (Separate-Verifier) | **4 files / 115L** | [Fail Run](https://github.com/opentofu/opentofu/actions/runs/40941253743) · [Compare](https://github.com/opentofu/opentofu/compare/d54ac27b2f72...b1ee70bfff18) | `0.0` / `1.0` / `1.0` |
| 10 | `tencentcloud-cubesandbox-fa21ae21-ff813eef-10ea937fa1-gha` | `TencentCloud/CubeSandbox`<br>Runner.Client (Separate-Verifier) + **4 Workflows / 4 Jobs** | **13 files / 103L** | [Fail Run](https://github.com/TencentCloud/CubeSandbox/actions/runs/43697272425) · [Compare](https://github.com/TencentCloud/CubeSandbox/compare/fa21ae21262f...ff813eef8a4f) | `0.0` / `1.0` / `1.0` |
| 11 | `uiua-lang-uiua-2cc8f585-fa6a2565-e51c1919f8-gha` | `uiua-lang/uiua`<br>Runner.Client (Separate-Verifier) | **5 files / 119L** | [Fail Run](https://github.com/uiua-lang/uiua/actions/runs/45730757171) · [Compare](https://github.com/uiua-lang/uiua/compare/2cc8f585e1c0...fa6a256509ec) | `0.0` / `1.0` / `1.0` |
