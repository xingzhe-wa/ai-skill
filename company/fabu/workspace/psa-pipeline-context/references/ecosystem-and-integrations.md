# psa-pipeline 生态关联、参考源与跨仓集成契约（Deep Memory）

> 覆盖与 `psa-pipeline` 相关的全部 12 个参考与关联工程。跨仓改动前务必核对本文件的权威边界、分支发布规则与漂移守卫。

---

## 1. 权威边界总矩阵

| 仓库 / 系统 | 路径 | 技术栈 | 权威职责（SSOT） | 与 `psa-pipeline` 的关系 | 禁区 |
|---|---|---|---|---|---|
| **`psa-pipeline`** | `psa-pipeline/` | Python 3.12 stdlib + SQLite + React/Vite/TS | PSA 深度根因分析（含 E2E 仿真复现）、修复门禁（A1–A9/28 义务）、验证托管、MR 交付、执行器详情台 | 本尊（`dev13:8791`，基线 `0.6.24`，`repair.enabled=false`） | 不做第二个公司级平台；不自建港口事实/主题权威；不再扩张采集器、巡检与独立问题登记系统 |
| **`ones-issue-analysis`** | `fms/ones-issue-analysis/` | Python + Node（dsh/Cursor 控制台） | ONES 工单分析方法论、PSA Solace 手册（`handbook/`）、稳定规则复制上游 | ① 引擎每 30m 拉取 `cursor-console` 读 `handbook/`；② `vendor/console/` 10 份受控复制件；③ `console_owner.py` 在办互斥 | 不直接依赖本地路径；不绕过 `vendor.py` 改复制件 |
| **`fms-diagnose`** | `fms/fms-diagnose/` | FastAPI + ClickHouse + React/AntD + K8s | 公司级**诊断平台**：统一数据层与 MCP 凭据网关、多类采集器集成、三类基础诊断（对话实时诊断 / ONES 历史诊断 / 定时巡检）与统一问题记录（`diag_cases`）；多机 Claude 池参考源 | ① 0.6 代理联调已过测试环境 `:30801`（`feat/psa-pipeline-diag` + 双头审计 `X-Proxy-By`）；② 12 月解耦主线：向 `psa-pipeline` 投递标准 `IssueRecord` 并提供统一采集数据层；③ 选机必对照 `remote_claude.py`/`claude_pool.py`（P106） | 不硬编码 PSA 逻辑；不存流水线执行状态机；不直推 `main`/`test`（推即自动部署） |
| **`diag-registry`** | `fms/diag-registry/` | Python `diagreg` + YAML + JSON Schema | 港口/系统/环境/数据源/车号/功能开关/执行器声明的**事实单一权威**（`ports/psa.yaml`） | `psa-pipeline/diag/registry/psa.yaml` 是运行时投影副本 + PSA 专属 `x_*` 扩展，受 `tools/check_registry_drift.py` 守护 | 改事实先改权威再按字段同步；本地 `x_mutable` 勿与权威 `repairable` 混淆 |
| **`diag-packs`** | `fms/diag-packs/` | Python `diagpacks` + YAML | 诊断主题目录（`packs/psa/manifest.yaml` 9 主题 `topic_defs`）、13 个 `psa-*` 只读检查、领域知识、Skill | `psa-pipeline/diag/packs/` 只做流程级场景（2 个）+ `topics.snapshot.yaml` 轻量快照，受 `tools/check_packs_drift.py` 守护 | 不把 Case 状态机/修复门禁放进 `diag-packs`；不在本地长第二份主题目录 |
| **`diagnose-all`** | `fms/diagnose-all/` | Markdown Specs/Plans | 公司级统一诊断平台架构与闭环规划 SSOT（D1–D11、Step 0→5） | 定义 0.6+ 执行器 4 方法契约（`create/status/merge/cancel`）与单权威纪律 | 纯规划文档仓，不放运行代码 |
| **`ai-pipeline`** | `fms/ai-pipeline/` | FastAPI + SQLite + Codex/Claude + K8s | NP 修复执行器 + 需求到交付 + 夜间回归编排（`:30810`） | 平行兄弟执行器（NP→`ai-pipeline`，PSA→`psa-pipeline`）；其 HTTP 契约是 0.6 执行器接口模板 | NP 路径不读/不回落到 `psa-pipeline` |
| **`fms-e2e-platform`** | `fms/fms-e2e-platform/` | Go + Postgres + React + Docker Compose | 权威测试验证系统（环境/版本/预约 423 锁/临时用例校验/Run/裁决/回归） | `pipeline/verify/` 通过 Streamable HTTP MCP（`POST /api/v1/mcp`）对接 `50.13:8100` 与 `50.16:8100` | 只经 `pipeline/verify/plat.py` 访问；禁 `forceReservation`；禁借专用环境（`multi-routing`/`obstacle-probe`） |
| **`fms-simulate`** | `fms/fms-simulate/` | Go 1.25 + Protobuf + Solace/gRPC + React | 轻量运动学车队模拟器 + 只读回放 | 跑在 `fms-e2e-platform` `tuas` 场景栈内（量具，非被测物）；PSA 仿真保真修复会改它 | — |
| **`antenna-monitor`** | `fms/antenna-monitor/` | Go + `eino` + MCP | 国内云控港口（`mb`/`yz_cs`/`ms`）自主巡检与只读证据 MCP | 无直接耦合，通过 `diag-registry` 接入 `fms-diagnose` MCP 网关 | 不面向 PSA/NP |
| **`antenna-server-go`** | `fms/antenna-server-go/` | Go 1.25 + CGO/libgeos + Redis/MySQL/Oracle | 国内云控港口车队服务（SUT） | 无直接耦合（PSA 用 Java `fms-server` + `esb_bridge`） | 不面向 PSA |
| **`dsh-superagent-prototype`** | `dsh-superagent-prototype/` | TS/Node + Cordis + DSH | 编排架构母本（Service/Router/Worker、Effects、Outbox、Slots、Wait 归源、`off/observe/auto`） | 机制蓝图与 `docs/design-gate.md` **G1 门禁基准**（Python 重写，零代码复制） | 严禁加原文没有的 Worker↔Worker 链（P1） |
| **`LoopForge`** | `LoopForge/` | Go 1.26 + Gin/GORM/MySQL + React + Docker | 可重复交付 SOP 引擎 + 多 CLI 调度 + `runeval` 评估回写 + 外部用量上报 | **仅作流程模型参考**（7 项模型落地到 `pipeline/workflow.py`）；远期参考 `runeval` 与 `/api/insights/v1/ingest` | **绝不引入其 Go/MySQL/宿主机 `docker.sock` 运行时** |

---

## 2. 核心 Workflow 参考源深读

### 2.1 `fms/ones-issue-analysis` → 诊断方法论、规则复制与知识闭环

1. **6 阶段单调状态机**：`pulled → analyzed → unit-green → repro-red → verified → delivered`（`issue.md` frontmatter，`issue_state.py` 推进）。`psa-pipeline` 复用了同一套问题目录布局，由服务在方案过关后推进 `analyzed`、验证全绿后推至 `verified`。
2. **拉单与取证纪律**：
   - `ones_issue_pull.py`（`psa-pipeline` 从引擎 `fms-server` 检出直接 import）拉取富文本内嵌 + 字段附件两套存储，自动提取 `live_images`、分钟级 `log_cover`（含 10,000 行截断检测）与 6 级可信度 SGT `event_time`。
   - **LIVE 铁律**：PSA 生产真车日志不在公司 Loki，只能靠客户 Splunk 导出与车端导出；SIT 全部为仿真车（`IGV70xx`），日志在 `psa10` Loki（保留 3–7 天，走 `psa-sit-logs`）。
   - **归属核对**：甩锅给外部系统（车端/NS/routing/TOS）必须逐跳比对发收报文、核对决策到发送的代码门禁并复现。
3. **受控复制件（`vendor/MANIFEST.json` 10 份）**：
   - `triage.py` + `triage-rules.json`（含 PSA 本地词扩展）、`event_time.py`、`commit_rules.py` + `commit-rules.json`、`branch-rules.json`、`branch_rule.py`（`bare: true`）、`ones_fast.py`（`bare: true`）、`verifyrec.py`、`env-rules.json`。
   - 核对命令：`python3 tools/vendor.py check`；含 `local_changes` 的禁止直接 `take` 覆盖。
4. **知识层与回流闭环（0.4.15 + 0.5.3.9）**：
   - `/ones-learn` 与知识簿实体在独立仓 `git.fabu.ai/wuan/ones-knowledge`（不在 `ones-issue-analysis` 内）。
   - **读路径**：引擎拉取 `ones-issue-analysis@cursor-console`（读 `handbook/tooling/aliases.json` 与 `handbook/docs/*.md`，扫描前 40 行 `🟠 **代码核对**` 过时标记）+ `ones-knowledge@master`（`concepts.json` / `skeleton.json` / `tickets/*/summary.json`）→ `knowledge.build` 生成 ≤2000 字参考段注入首轮（引用写 `kind: doc`，不可单独撑「已确认」）。
   - **回流路径**：结论达「已确认」时 `pipeline/sediment.py` 确定性生成 `.pipeline/sediment.json` → 研发采纳冻结指纹 → `GET /sediments?state=adopted` → `ones-knowledge/tools/collect.js` 收入 `sources/<key>/psa-pipeline/sediment.md` → `/ones-learn` 写回知识簿（守住「单一知识权威」与「采纳制」）。

### 2.2 `fms/fms-diagnose` → 对照、多机路由基准与 0.6 接入

1. **已借鉴进 `psa-pipeline` 的核心设计（设计稿 37 & P106）**：
   - 诊断定性守则 7 条、4 小时窗外证据退回、`deployed_versions` 镜像落后提交检查（仅算 `fms-server` 服务，P75）、每轮当前 SGT 时间、`VERIFY_RULES`（修复单测验证要求）。
   - 自动诊断 `autodiag.py` 对照其 `issue_watch.py`；沉淀稿 `sediment.py` 对照其 `knowledge.py`。
2. **`remote_claude.py` & `claude_pool.py` 逐项对照（改 `pool.py`/`remote.py`/`process.py`/`router.py` 前必核）**：
   - **对齐项**：远端内联 `_USAGE_PY` 本机查 `/api/oauth/usage`（令牌不出机器，缓存 3m）；流内监听 `rate_limit_event`；`_AUTH_MARKERS` 兜底识别 OAuth 过期；换机文案 `switch_note`；跑通清除故障标记 `clear_down` → `clear_bad`；`--setting-sources project` + 显式补执行机代理；stdin EOF 看门狗杀整组防孤儿。
   - **有意分歧项**：
     - **选机算法**：NP 用 `pace()`（按剩余时间占比算余量速度）优先，且池满自动退回 CPA；`psa-pipeline` 按 IP 顺序取 ≥ `min_left`（5%）+ **单级主机亲和**（`case_hosts.json`），且**不跨家降级**（不变量 8）。
     - **登录失效冷却**：NP 统一 `10 分钟`；`psa-pipeline` 设 `AUTH_BAD_S = 6 小时`（因 `dev13` 本身无 Claude 号且排首位，P106）。
     - **换机会话续接**：NP 不搬会话文件（换机退回纯文本历史）；`psa-pipeline` 照 `cc-relay` 搬运 `~/.claude/projects/<cwd>/<sid>.jsonl` 与子代理目录并 `--resume`，且四台同绝对路径无需路径改写。
     - **状态模型**：NP `diag_cases.py` 是读时动态推算状态；`psa-pipeline` 是 SQLite + `workflow.py` 显式状态机，支撑强门禁。
3. **0.6 诊断半接入现状与 12 月解耦演进（设计稿 61 + [okr-202612-roadmap.md](./okr-202612-roadmap.md)）**：
   - **已过测试环境灰度（2026-11-26，`:30801`）**：`diag-registry` `8f3904d` 已快进 `main`（声明 `features.diagnose.via: psa-pipeline`）；`fms-diagnose` `feat/psa-pipeline-diag`（`998b993`/`b951e62`）合并进 `test` 自动部署，7 项验收全过；`psa-pipeline` `0.6.7` 已开 `auth.enforce=true` 与 `X-Proxy-By: fms-diagnose` 双头审计。生产 `:30800` 尚未切换（遗留项见 61 号稿 §10）。
   - **12 月解耦目标（详见 `diag-pipeline-handoff` Skill）**：不再让 `psa-pipeline` 继续吸收诊断平台功能。明确由 `fms-diagnose` 承担**统一数据层、采集器集成（Collector / MCP Gateway）、对话实时诊断、ONES 历史基础诊断、定时巡检**，对话与巡检输出标准化 **`IssueRecord`** 投递给 `psa-pipeline`；`psa-pipeline` 聚焦**深度根因分析（含 E2E 仿真复现）、修复与验证**。

---

## 3. `fms-e2e-platform` 仿真复现与验证托管契约

- **对接实例**：`platform.13`（`192.168.50.13:8100`：`dev`, `sit1–sit6`）与 `platform.16`（`192.168.50.16:8100`：`dev1`, `dev2`, `sit`, `smoke1`；专用环境 `multi-routing`、`obstacle-probe` 经 `vendor/console/env-rules.json` 严格跳过）；另有 `platform.12`（`50.12:8100`）登记在 `diag-registry/shared/tools.yaml`。
- **协议与工具分层**：唯一客户端 `pipeline/verify/plat.py` 走 Streamable HTTP MCP（`POST /api/v1/mcp`），Bearer 令牌只留服务进程内存，内网直连（`_NO_PROXY`）。平台提供 66 个带注解 MCP 工具（`internal/platform/mcptool/annotations.go`：37 只读 + 30 写，含 `destructiveHint`/`idempotentHint`）。错误分类：`locked`（423 不重试直接换环境）、`down`（408/429/5xx 指数退避重试 3 次）、`rejected`（其余 4xx 不重试）。
- **场景 A — 诊断态仿真车复现（12 月 O2 主线，详见 `e2e-sim-repro` Skill）**：
  - 针对涉及车辆任务行为的动态时序问题，经预约环境走 `sim_vehicles`（核查 `DetailError`）→ `sim_spawn_vehicle` 起临时仿真车 → `submit_adhoc_case`（`fromCase`+`retarget` 或内联 YAML+`.scn`+`spec.expectLogs` `min: 1`）→ `validate_adhoc_case` 预检 → `trigger_run(kind="scenario")` → 拉取 `get_case_report`/`get_case_timeline`/`container_logs` 沉淀为 `.pipeline/repro_evidence.json` → `finally` 强制 `sim_remove_vehicle` + `sim_reset_job_state` + `release_environment`。
- **场景 B — 修复后验证托管（`pipeline/verify/`，12 月 O3 灰度收口）**：
  - `list_environments` → `reserve_environment(holder=case_id, ttlMin=120, 无 force)` → `get_environment` 留底 `.pipeline/env-backup/` → `set_versions` 切换基线/修复镜像 → 复用诊断态 `adhoc` 复现用例（验证基线红灯 `repro_baseline` → 修复后绿灯 `max: 0`）+ 对照回归 → 结束/停止前 `cancel_run` + 按留底还原 + `release_environment`。
- **注意现状**：读类接口已通，写类接口仅经 `fake_platform.py` 验证，12 月 O2/O3 首次在真平台核验返回形状；`diag-packs/packs/e2e-platform/manifest.yaml` 需补齐 `psa` 适用声明。

---

## 4. `dsh-superagent-prototype` 与 `LoopForge` 借鉴边界

### 4.1 源自 `dsh-superagent-prototype` 的 10 项机制
1. Service / Router / Worker 三层分离（Router `--tools ""` 比 DSH 更严）。
2. 无 Worker↔Worker 通信，Worker `ask` 原文转人。
3. 事务性持久化待办队列 `effects.py`（`Later` 推迟、`seq+generation` 合并、3 次失败报健康错）。
4. 有序幂等发件箱 `outbox.py` + `receipts`。
5. 同单串行合批 + 超时重排 2 次第 3 次转人。
6. 并发槽位预留研发位（2 + 1）。
7. 长等待归服务轮询（验证 `verify_tick`、CI `merge_poll`），绝不在会话内 `sleep`。
8. `off / observe / auto` 三态模式（用于合入与自动诊断）。
9. 互斥视图分组 `groups.py`、故障挂起 `hold.json`、重启恢复提示与精简卡片（≤2000 字）。
10. 设计门禁 **G1** 直接以 `dsh-superagent-prototype/docs/*` 为基线核验。

### 4.2 源自 `LoopForge` 的 7 项显式模型（已落 `pipeline/workflow.py`）与远期借鉴
- **已落地（WF-2a/2b，只描述不驱动 + 对账测试）**：`WorkflowDefinition`（`STATES`/`TRANSITIONS`/`NODES`）、`NodeSpec`、`ArtifactContract`（49 产物 + 33 `NOT_ARTIFACTS`）、`Human Gate`（`GATE_NOTES` A1–A9 + 15 `HUMAN_INPUTS`）、`GateResult` 四值终态（`pass/rework/fail/human` 映射 `RESULT_CONTRACTS`）、`OnFailure` 双层预算（`FAILURE_POLICIES` + `LIMITS` 唯一来源，耗尽升级转人）、`DefinitionSnapshot`（版本记录）。
- **明确不借**：Go/MySQL/Docker Compose 运行时与宿主机 `/var/run/docker.sock` 挂载。
- **远期机会**：
  - **WF-2c**：旁路 `.pipeline/artifacts.jsonl` + `defs.jsonl` + `tools/run_evidence.py` 只读证据清单。
  - **质量评测闭环**：参考 `LoopForge/internal/runeval/`（`facts.go` → `apply.go`）结合 `tools/diag_quality.py` 与 `events/<id>.jsonl` 蒸馏准确率/打回率并反哺规则。
  - **用量汇总**：若公司采用 LoopForge 看板，可对接 `POST /api/insights/v1/ingest`。
  - **K8s 沙箱（WF-5/6）**：远期演进为 per-run K8s Job/Pod + `NetworkPolicy` + 最小 `ServiceAccount`。

---

## 5. 当前主线与风险雷达（2026 年 12 月 OKR 视角）

1. **主线一（O1 诊断与流水线解耦）**：`psa-pipeline` 已到 `0.6.23`（`CURRENT.md` 需补齐 `0.6.20–0.6.23` 快照），单进程耦合偏重；12 月定稿解耦边界与标准 `IssueRecord` 交接契约，打通 `fms-diagnose` 对话实时诊断 / 定时巡检 → 问题记录 → `psa-pipeline`，并完成 PSA 采集器向 `fms-diagnose` 统一数据层收敛的首刀（详见 `diag-pipeline-handoff` Skill）。
2. **主线二（O2 E2E 仿真车复现接入）**：针对车辆任务行为类问题，在 `psa-pipeline` 深度诊断中受控接入 `fms-e2e-platform` 临时起车与 `adhoc-cases` 复现取证，覆盖 2 类高频场景并完成 ≥3 张真单闭环（详见 `e2e-sim-repro` Skill）。
3. **灰度收口（O3 修复与验证 1–2 单试点）**：先同步 `vendor/console/` 3 份漂移规则、配齐 `gitlab` 配置，将 O2 产出的 `adhoc` 复现用例直通 `pipeline/verify/` 首次真跑通写接口，再通过按单/白名单修复开关完成 1–2 张低风险真单闭环；同步完成首批 `sediment` 沉淀稿人工采纳回流。
4. **0.6 生产接入与 DX 主题收口**：测试环境 `:30801` 已验收，生产 `:30800` 遗留 6 项（61 号稿 §10）随 O1 一起收口；`diag-packs` `main` 已有 `9c39658`（9 主题 `topic_defs`），同步更新 `diag/packs/topics.snapshot.yaml` 来源指向 `main`。
5. **未来现场版（`site mode`）**：保持中远期规划，需配合 `diag-packs --edition site` 与 WebUI 裁剪。
