# PSA 诊断平台与流水线 2026 年 12 月 OKR 规划与路线图

> **制定日期**：2026-11-30（2026-12-01 对齐基线至 `0.6.24`）  
> **基线版本**：`psa-pipeline` `0.6.24`（`0ca2342`，支持发布前暂停与 `--resume` 无损续跑；`dev13:8791` `repair.enabled=false`）、`fms-diagnose` `2.0.0`（`feat/psa-pipeline-diag` 过测试环境 `:30801`）、`fms-e2e-platform` `master`（`50.13/50.12/50.16:8100`）、`diag-registry` `8f3904d`、`diag-packs` `origin/feat/psa-topic-defs`（`ce88c6e`，待合 `origin/main`）  
> **执行主次节奏（已拍板）**：**O1 诊断与流水线解耦 + O2 E2E 仿真车复现接入为主线，O3 修复与验证仅做 1–2 单灰度收口**。

---

## 1. 背景与架构纠偏（为什么 12 月必须调整）

截至 2026-11-30，`psa-pipeline` 已演进到 `0.6.23`，但在「全平台暂停修复（`repair.enabled=false`）」期间，单进程服务持续吸收了大量本属「诊断平台」的职责（ONES 列表预热轮询、自动诊断扫描、自动回写 ONES、对话 WebUI、本地 `mcp/sit_logs` 采集与凭据维护、CRS 桥接），导致两个结构性问题：

1. **职责耦合过重**：与 `fms-diagnose`（已具备统一数据层、`MCP Gateway`、多类采集器、对话实时诊断、ONES 工作台、定时巡检、统一 `diag_cases` 问题记录）出现明显重叠，既增加了双份凭据/采集器维护成本，也让 `psa-pipeline` 越来越重。
2. **动态车辆任务类问题缺复现证据**：纯靠静态日志与代码阅读难以闭环验证车辆任务下发、状态机切换、路径/Buffer 冲突等时序问题；而 `fms-e2e-platform` 已具备 `vehicle-simulator` 起车/控车、`adhoc-cases` 免镜像重部署提交临时用例 + `retarget` + `expectLogs` 能力，但尚未接入诊断阶段。

### 目标分层（12 月起统一遵循）

| 层级 | 承载仓库 | 核心职责（应该做什么） | 明确边界（不再做什么） |
|---|---|---|---|
| **诊断平台层** | `fms-diagnose` + `diag-registry` + `diag-packs` | ① **统一数据层与采集器集成**（`fms-diag-collector`、`MCP Gateway`、JumpServer/Loki/Grafana/K8s/E2E 只读、端口事实与主题目录）；<br>② **三类基础诊断**：对话实时诊断、ONES 工单历史诊断、定时巡检；<br>③ **问题记录输出**：对话与巡检沉淀标准化 `IssueRecord`（含上下文快照、证据引用、初判），按需转交流水线 | 不维护重型多轮修复状态机、不直接执行沙箱改码与 MR 合并、不重复写同一 ONES 评论 |
| **仿真复现与验证底座** | `fms-e2e-platform` + `fms-simulate` | 环境生命周期与预约锁（423）、`vehicle-simulator` 临时仿真车调度、`.scn`/HTMS `adhoc-cases` 校验与执行、日志断言与时间线回放 | 不做工单状态编排与根因推理 |
| **流水线层** | `psa-pipeline` | 承接「问题记录 / 疑难 ONES 单」→ **深度根因分析（多轮源码+证据+E2E 仿真车复现）** → **修复方案与 `bwrap` 沙箱改码** → **单测/镜像/E2E 回归验证** → **MR 与合入观察** | 不再新建独立问题登记系统（74 号稿保持搁置）、不再扩张通用巡检/多港采集器、逐步收敛本地直连采集器到统一网关 |

---

## 2. 2026 年 12 月 OKR 细目

### O1（主线一）：完成「诊断平台 vs 流水线」职责解耦与问题记录交接闭环，给 `psa-pipeline` 瘦身

| 编号 | Key Result（可量化验收标准） | 涉及仓库 | 交付物 / 验收方式 |
|---|---|---|---|
| **KR1.1** | **定稿解耦边界与标准 `IssueRecord` 交接契约，收口 0.6 生产接入阻塞项** | `psa-pipeline`<br>`fms-diagnose`<br>`diag-registry`<br>`diag-packs` | ① 落地 `diag-pipeline-handoff` Skill 与标准 `IssueRecord` schema；<br>② 核对并清零 61 号稿 §10 遗留项（生产切 `registry` 方案、Secret/URL、归档单处理、防重复 ONES 评论门控）；<br>③ 同步 `diag-packs` 主干 9 主题快照（更新 `topics.snapshot.yaml` 指向 `main`） |
| **KR1.2** | **打通「诊断平台（对话实时诊断 / 定时巡检）→ 问题记录 → 流水线深度分析」最小链路** | `fms-diagnose`<br>`psa-pipeline` | ① `fms-diagnose` 支持 PSA 对话实时诊断与定时巡检生成统一 `IssueRecord`（复用 `diag_cases` / `internal_issues` 模型，不另起炉灶）；<br>② `psa-pipeline` `POST /cases` 支持接收标准 `IssueRecord`（携带来源、初步判类、已采证据引用、幂等键），`fms-diagnose` 一键/规则转交后可在流水线直接承接并免重复初查；<br>③ 至少完成 **1 条对话产出问题记录 + 1 条巡检产出问题记录**端到端交接演练 |
| **KR1.3** | **统一数据层首刀：PSA 采集器接入 `fms-diagnose` 网关并试点由 `psa-pipeline` 消费** | `fms-diagnose`<br>`psa-pipeline`<br>`diag-packs` | ① `fms-diagnose` 统一承载 PSA 的 SIT 日志 / 只读采集通道（经 `MCP Gateway` 短令牌 + 审计）；<br>② `psa-pipeline` 诊断准备/取证链路增加统一数据层适配开关（优先走诊断台采集能力，保留本地 `psa-sit-logs` 故障回退），实测 **≥5 张单**取证一致且无双份凭据漂移；<br>③ 明确 `psa-pipeline` 内 `autodiag.py` 与诊断台基础 ONES 诊断的分工开关（避免双边同时触发与双边回写） |

### O2（主线二）：接入 `fms-e2e-platform` 仿真车复现能力，打通车辆任务行为类问题的可复现深度诊断

| 编号 | Key Result（可量化验收标准） | 涉及仓库 | 交付物 / 验收方式 |
|---|---|---|---|
| **KR2.1** | **补齐 PSA E2E 能力声明与诊断态仿真复现安全围栏** | `diag-registry`<br>`diag-packs`<br>`psa-pipeline` | ① `diag-packs/packs/e2e-platform/manifest.yaml` 补齐 `psa` 适用声明与只读/受控写分层清单；<br>② 按 `psa-pipeline/docs/design-gate.md`（G1–G10）完成诊断态 E2E 写接口门禁设计：所有调用唯一经 `pipeline/verify/plat.py`、强制跳过 `env-rules.json` 专用环境（`multi-routing`/`obstacle-probe`）、强制 `reserve_environment`（禁 `forceReservation`、遇 423 换环境）、超时/异常强制 `sim_remove_vehicle` + `sim_reset_job_state` + `release_environment` 清理 |
| **KR2.2** | **在 `psa-pipeline` 深度诊断中落地「起仿真车 → 跑 `adhoc` 场景 → 沉淀复现证据」闭环** | `psa-pipeline`<br>`fms-e2e-platform`（按需） | ① 落地 `e2e-sim-repro` Skill 及服务侧复现执行器封装：支持 `sim_vehicles` 核查（防 `DetailError` 误读）→ `sim_spawn_vehicle` 临时起车 → `submit_adhoc_case`（`fromCase`+`retarget` 或内联 YAML+`.scn`+`spec.expectLogs`）→ `validate_adhoc_case` 环境解析器预检 → `trigger_run(kind="scenario")` → 拉取 `get_case_report`/`get_case_timeline`/`container_logs`；<br>② 产物按 `pipeline/workflow.py` 登记为显式产物 `.pipeline/repro_evidence.json`，可直接作为结论 `evidence` 引用 |
| **KR2.3** | **高频车辆任务场景真实工单复现验收** | `psa-pipeline` | ① 覆盖已有 2 类高频场景（「任务下发后车辆未前进」「buffer 与路线决策异常」），形成标准可复用 `adhoc` 复现模板与断言规范；<br>② 在真实 `fms-e2e-platform`（`50.13` / `50.16` 非专用环境）完成 **≥3 张真实 PSA 工单**的「问题输入 → 起仿真车复现红灯 → 产证据支撑根因结论 → 环境洁净还原」闭环 |

### O3（灰度收口）：以「复现即验证」为抓手，完成 1–2 单真实环境修复与验证灰度闭环

| 编号 | Key Result（可量化验收标准） | 涉及仓库 | 交付物 / 验收方式 |
|---|---|---|---|
| **KR3.1** | **打通 `0.5` 遗留真平台写接口与 GitLab 接入，实现「复现用例直通验证账本」** | `psa-pipeline` | ① 同步 `vendor/console/` 3 份漂移文件（`commit-rules.json`、`branch-rules.json`、`ones_fast.py`）并通过 `tools/vendor.py check`；<br>② 配齐 `gitlab` 只读/MR 配置并录只读样本（`tools/record_gitlab.py`）；<br>③ 把 O2 产出的 `adhoc` 复现用例接入 `pipeline/verify/`（基线红灯 `min: 1` / `repro_baseline` → 修复后绿灯 `max: 0`），首次在真平台核验预约/换镜像/触发/还原返回形状 |
| **KR3.2** | **低风险白名单单灰度恢复修复链路并完成 1–2 单端到端交付** | `psa-pipeline` | ① 将全局 `repair.enabled` 演进为支持**按单/白名单灰度开启**（默认仍关，不放开全量自动开工）；<br>② 选取 **1–2 张真实低风险 PSA 缺陷单**跑通：根因结论 → A1 开工 → A2 方案认可 → 沙箱改码 → A6 推分支 → 单测与修复镜像 → A3 真平台 E2E 验证（前红后绿）→ A7 建 MR + A8 `observe` 观察记录 |
| **KR3.3** | **建立诊断与复现质量基线并跑通知识回流首次采纳** | `psa-pipeline`<br>`ones-knowledge` | ① 运行 `tools/diag_quality.py` 形成周度质量台账（新增「仿真复现触发数 / 复现成功率」口径）；<br>② 评审现有 12 份待采纳沉淀稿（`sediment.json`），完成首批采纳并经 `collect.js` → `/ones-learn` 回流知识簿，消除「0 采纳」断点 |

---

## 3. 12 月四周执行排期（W1–W4）

| 周次 | 时间窗口 | O1（解耦）重点 | O2（E2E 仿真复现）重点 | O3（灰度收口）重点 | 里程碑检查点 |
|---|---|---|---|---|---|
| **W1** | 12/01–12/05 | 定稿解耦边界与 `IssueRecord` 契约；补齐 `CURRENT.md` 到 `0.6.23`；核对 61 号稿 §10 生产阻塞项 | 完成 `e2e-sim-repro` 门禁设计（`design-gate.md` G1–G10）；补齐 `diag-packs/e2e-platform` 的 PSA 声明；真平台只读 + `sim_vehicles` 实测 | 同步 `vendor/console/` 3 份漂移规则；配齐 `gitlab` 配置并录只读样本 | 契约定稿 + E2E 门禁过审 + 漂移清零 |
| **W2** | 12/08–12/12 | `fms-diagnose` 实现 PSA 对话/巡检生成 `IssueRecord` 并调 `psa-pipeline` 交接；`psa-pipeline` `POST /cases` 接入标准问题记录 | 在 `psa-pipeline` 实现仿真复现编排器（预约→起车→`submit_adhoc_case`→`validate_adhoc_case`→`trigger_run`→清理）与 `.pipeline/repro_evidence.json` 登记 | 首次在真平台核验 `pipeline/verify/` 写接口返回形状并修正偏差 | 问题记录交接首通 + E2E 仿真复现首跑通 |
| **W3** | 12/15–12/19 | 统一数据层首刀：`fms-diagnose` 承载 PSA SIT 日志采集通道，`psa-pipeline` 试点切换消费并保留回退；明确自动诊断防重策略 | 用 2 类高频场景模板完成 **≥3 张真实工单**仿真复现验收，调优 `retarget`、`expectLogs` 与清理可靠性 | 落地按单/白名单修复灰度开关；启动第 1 张真实低风险单「根因→复现红→修复→验证绿→建 MR」 | 统一采集首刀落地 + 3 张真单仿真复现绿灯 |
| **W4** | 12/22–12/31 | 灰度稳定观察与清理耦合债；更新跨仓文档与生产上线清单 | 固化复现模板、异常兜底与质量统计口径 | 完成第 2 张灰度单闭环；首批 `sediment` 沉淀稿采纳回流；产出 12 月质量复盘与 2027 Q1 规划 | OKR 终验 + 月度质量台账与下季路线 |

---

## 4. 关键风险与硬约束

1. **禁止一边解耦一边继续往 `psa-pipeline` 塞平台功能**：12 月起凡涉及新采集器、通用巡检、通用问题登记表单、跨港能力，一律落到 `fms-diagnose` / `diag-packs` / `diag-registry`，不得再写入 `psa-pipeline`。
2. **E2E 仿真复现严守环境隔离红线**：
   - 绝对禁止碰 `vendor/console/env-rules.json` 专用环境（`fms-platform-16` 的 `multi-routing` / `obstacle-probe`）和任何现场/LIVE 环境；
   - 严禁传 `forceReservation`；遇 423 必须换环境或排队；
   - 所有 `sim_spawn_vehicle` / `submit_adhoc_case` 必须绑定 `reservation` 并在 `finally` 路径完成 `sim_remove_vehicle` + `sim_reset_job_state` + `release_environment`。
3. **防双边重复触发与双边写 ONES**：`fms-diagnose` 与 `psa-pipeline` 必须遵守「同一 ONES 单号单一回写责任人」与幂等去重键，避免自动化开启后重复发评论。
4. **外仓分支与提交门禁**：`fms-diagnose`、`diag-registry`、`diag-packs`、`fms-e2e-platform` 均仅推开发分支，严禁直推 `main`/`test`；全部仓库变更遵循全局提交门禁，人工确认后方可执行 `git commit` / `git push` / 发布。
