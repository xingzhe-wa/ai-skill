---
name: diag-pipeline-handoff
description: >-
  Architecture boundary gate, collector convergence rules, and standardized IssueRecord handoff
  contract between the Diagnosis Platform (fms-diagnose + diag-registry + diag-packs: unified
  data layer, collectors, real-time chat diagnosis, ONES historical diagnosis, scheduled patrol)
  and the Execution Pipeline (psa-pipeline: deep root-cause analysis, E2E sim reproduction,
  sandbox repair, verification, MR delivery). Activate whenever designing or modifying cross-repo
  PSA diagnosis integrations, adding new collectors/patrols/intake sources, converting chat or
  patrol findings into issue records, or decoupling psa-pipeline from fms-diagnose.
---

# 诊断平台与流水线解耦及问题记录交接（`diag-pipeline-handoff`）

本技能守护 **「诊断平台做统一数据层、采集器与三类基础诊断并输出问题记录；流水线做深度根因分析（含仿真复现）与修复验证」** 的清晰架构边界，防止 `psa-pipeline` 继续膨胀成第二个诊断平台。

> 完整接口契约、标准 `IssueRecord` JSON Schema、防重复回写矩阵与解耦迁出清单见 [references/issue-record-contract.md](./references/issue-record-contract.md)。

---

## 1. 架构归属判定门禁（动代码前必过）

凡涉及 PSA 相关新需求，先按此表判定代码落点——**禁止把应归诊断平台的功能继续写进 `psa-pipeline`**：

| 需求类型 | 权威落点 | 说明与禁区 |
|---|---|---|
| 港口/环境/车号/通道/执行器声明 | `fms/diag-registry`（`ports/psa.yaml`） | 事实单一权威；`psa-pipeline/diag/registry/psa.yaml` 仅作受守卫投影 |
| 只读诊断检查脚本、主题目录（`topic_defs`）、通用 Skill、采集器 SDK | `fms/diag-packs` | 能力单一权威；不放 Case 状态机与修复门禁 |
| 统一数据层、MCP 凭据网关、多类采集器集成（Collector / JumpServer / Loki / Grafana / K8s / E2E 只读） | `fms/fms-diagnose` | 凭据统一收口在诊断平台网关（短令牌 + 只读门禁 + 审计）；`psa-pipeline` 不再新增独立采集器 |
| **三类基础诊断**：对话实时诊断、ONES 工单历史基础诊断、定时巡检 | `fms/fms-diagnose` | 对话实时诊断与定时巡检可输出标准化**问题记录**（复用 `diag_cases` / `internal_issues`） |
| 承接问题记录/疑难 ONES 单 → **深度根因分析（多轮源码+证据+E2E 仿真车复现）** → **修复方案与 `bwrap` 沙箱改码** → **单测/镜像/E2E 验证** → **MR 交付** | `psa-pipeline` | 聚焦深度分析与修复验证闭环；**不再自建独立问题登记入口**（74 号稿保持搁置） |

---

## 2. 问题记录交接标准流程（`fms-diagnose` → `psa-pipeline`）

### Step 1：诊断平台完成基础诊断并生成标准 `IssueRecord`
- **来源三通道**：
  1. **对话实时诊断**（`chat`）：实时定位确认存在系统缺陷或需深度源码/仿真排查时，一键沉淀为标准 `IssueRecord`；
  2. **定时巡检**（`patrol` / `e2e_watch` / `alarm`）：巡检发现可复现异常或持续故障时，按去重规则自动/半自动产出标准 `IssueRecord`；
  3. **ONES 工单历史诊断**（`ones`）：ONES 工作台分流至 `psa-pipeline` 做深度根因/修复。
- **携带上下文包（避免流水线重复拉取基础事实）**：`origin_kind`、`issue_record_id`、`port/env`、`summary`、`time_window_sgt`、`entities`（车号/箱号/任务号）、`preliminary_verdict`（初判类别与置信度）、`evidence_refs`（指向诊断台统一数据层已采证据或日志快照引用）、`idempotency_key`。

### Step 2：双头代理鉴权与幂等投递
- `fms-diagnose` 经 `backend/app/integrations/psa_pipeline.py` 内网直连调用 `psa-pipeline`：
  - 请求头必须齐备：`Authorization: Bearer <PSA_PIPELINE_TOKEN>` + `X-Actor: <诊断台登录用户>`（符合 `[A-Za-z0-9._@-]{1,64}`）+ `X-Proxy-By: fms-diagnose`；
  - 机器人线（`user.get("bot_line")`）默认禁止直接触发重型流水线（403），须经规则白名单或人工确认；
  - **投递前必须先查重**（按 `source_ref` 或 `idempotency_key` 查询 `GET /cases`）：已有在办流水线单则直接关联展示，**禁止重复 `POST /cases` 带 `start: true` 触发多余诊断轮**。

### Step 3：流水线深度根因分析与 E2E 仿真复现
- `psa-pipeline` 承接 `IssueRecord` 后：
  - 直接消费附带的初判与证据引用，跳过重复基础巡查；
  - 涉及车辆任务行为时，按 `e2e-sim-repro` Skill 启动仿真车复现并落 `.pipeline/repro_evidence.json`；
  - 产出结构化结论 `conclusion.json`；仅在研发显式授权（及修复灰度开关放行）时进入沙箱修复 → 验证 → MR。

### Step 4：单权威状态回显与防重复写 ONES
- **状态单权威**：`fms-diagnose` 的 `diag_cases.py` 坚持「读时现算推演状态」，**绝不在 ClickHouse 复制一份 `psa-pipeline` 状态机**；只存外链与轻量索引，详情直达 `<PSA_PIPELINE_URL>/c/<case_id>`。
- **ONES 评论单一写手（防双写）**：同一张 ONES 工单在同一时刻只能由**一方**负责自动回写评论：
  - 当项目声明 `features.diagnose.via: psa-pipeline` 且由流水线承接深度诊断时，ONES 回写权归 `psa-pipeline`（A9 可选门禁 / 76 号稿自动回写）；`fms-diagnose` 侧对该类 PSA 单仅展示状态与摘要，**禁止再写同一 ONES 评论**。

---

## 3. 统一数据层与采集器收敛规则

在将 `psa-pipeline` 的直连采集器逐步收敛到 `fms-diagnose` 统一数据层时，遵守四条纪律：
1. **读路径先走网关，写路径留流水线**：日志/DB/Redis/K8s/E2E 只读查询优先经 `fms-diagnose` `MCP Gateway`（短令牌 + 只读门禁 + 统一审计）；代码沙箱修改、E2E 仿真起车与换镜像仍由 `psa-pipeline` 在门禁与预约锁保护下执行。
2. **双轨灰度、可回退**：`psa-pipeline` 切换消费诊断台统一数据层时，必须保留配置开关与本地 `psa-sit-logs` 回退路径，经 ≥5 张真实单比对证据一致性后再收紧直连通道。
3. **凭据零复制**：新接入的 JumpServer / Loki / Collector 凭据只配置在 `fms-diagnose` 网关，不再同步分发到 `dev13–16` 的 `psa-pipeline-config/config.json`。
4. **外仓变更守规矩**：改 `fms-diagnose`、`diag-registry`、`diag-packs` 均只推开发分支，严禁直推 `main`/`test`；改 `psa-pipeline` 入口或产物前先过 `docs/design-gate.md`（G1–G10）并在 `pipeline/workflow.py` 登记。
