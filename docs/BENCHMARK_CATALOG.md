# Benchmark Catalog (6 QA-Verified Real GitHub Actions CI Tasks)

All **6** tasks in [`harbor_tasks/`](../harbor_tasks) come strictly from **real upstream GitHub Actions CI failure → developer fix → success episodes** (`new_upstream_actions`, zero synthetic/constructed PR backports) across **5** public repositories. Every task passed causal audit (`stage2-checklist.json`) plus offline 3-control Harbor verification (`nop == 0`, `oracle == 1`, `developer == 1`, exact normalized historical diagnostic match).

| # | Task Slug | Repository | Paradigm | Stack | Jobs | Files | Eff. Lines | Causal Hops | Repair Commit |
|---:|---|---|---|---|---:|---:|---:|---:|---|
| 1 | `infisical-gateway` | `Infisical/infisical` | `new_upstream_actions` | `linux` | 1 | — | 21 | 3 | [`1d1bb13e`](https://github.com/Infisical/infisical/commit/1d1bb13e10fa1d8987ffaa36fba954c5e1f3da28) |
| 2 | `jnosql-807` | `eclipse-jnosql/jnosql` | `new_upstream_actions` | `java` | 1 | — | 16 | 3 | [`f9bdf9ce`](https://github.com/eclipse-jnosql/jnosql/commit/f9bdf9cea2f2f7bc59c5f84b0c2b6e0346165816) |
| 3 | `linuxfoundation-insights-76481363-e8a7f055-2c7dc34ac2-c1f42506e0` | `linuxfoundation/insights` | `new_upstream_actions` | `node` | 4 | 9 | 57 | 4 | [`e8a7f055`](https://github.com/linuxfoundation/insights/commit/e8a7f055518f10a23d2c81722bba9a6c0702d340) |
| 4 | `mng-dev-ai-agentrove-648724a1-75614505-fe832da422-9b906c4d0c` | `Mng-dev-ai/agentrove` | `new_upstream_actions` | `python` | 2 | 5 | 59 | 3 | [`75614505`](https://github.com/Mng-dev-ai/agentrove/commit/756145052929ac9e314d8defeae623af334a7e16) |
| 5 | `mng-dev-ai-agentrove-a34f0b00-c016e573-4ac9ceaba4-1c0a40bdf9` | `Mng-dev-ai/agentrove` | `new_upstream_actions` | `node` | 3 | 4 | 53 | 3 | [`c016e573`](https://github.com/Mng-dev-ai/agentrove/commit/c016e573a9eeddda2c8b8eda5da83cedaabeacea) |
| 6 | `tencentcloud-cubesandbox-fa21ae21-ff813eef-8ebbf832e3-63927c8754` | `TencentCloud/CubeSandbox` | `new_upstream_actions` | `node` | 2 | 13 | 103 | 3 | [`ff813eef`](https://github.com/TencentCloud/CubeSandbox/commit/ff813eef8a4feae5a479fcc1d919ceb6f810ce5a) |
