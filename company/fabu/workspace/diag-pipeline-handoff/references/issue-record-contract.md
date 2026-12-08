# 诊断平台 ↔ 流水线交接契约与解耦清单参考

> 核对源码基线：`fms/fms-diagnose/backend/app/{diag_cases.py,ones_external_diag.py,integrations/psa_pipeline.py,mcp_gateway.py}` 与 `psa-pipeline/pipeline/{server.py,auth.py,autodiag.py,workflow.py}`（2026-11-30）。

---

## 1. 现状 HTTP 契约（`0.6` 已在测试环境 `:30801` 跑通）

- **鉴权与双头审计**（`psa-pipeline` `0.6.7` + `fms-diagnose` `998b993`）：
  - `Authorization: Bearer <PSA_PIPELINE_TOKEN>`（环境变量注入，不进日志）
  - `X-Actor: <url-encoded username>`（校验正则 `[A-Za-z0-9._@-]{1,64}`，非法 400）
  - `X-Proxy-By: fms-diagnose`（WebUI Cookie 请求会忽略伪造此头；Bearer API 写入审计 `via`）
- **现有接口**：
  - 查重：`GET /cases?view=all&source=ones&q=<ones_key>`（需严格比对 `source_ref` 大小写不敏感全等，防模糊搜索误命中）
  - 建单：`POST /cases` `{entry: "ticket", source: "ones", source_ref: "<ones_key>", conversation_id: "fmsdiag-<case_id>", text: "", start: true}`
  - 详情与结论：`GET /cases/<id>`、`GET /cases/<id>/doc?name=conclusion.json`（取 `what.summary_zh`）
  - **已知小差异提醒**：`psa-pipeline` `0.6.16` 起详情 URL 同时支持 `/c/<onesId>` 与 `/c/C-YYYYMMDD-NNN`，但 `fms-diagnose/integrations/psa_pipeline.py` 的 `CASE_ID_RE` 目前仅匹配 `C-\d{8}-\d{3,}`；扩展问题记录入口时需统一对齐。

---

## 2. 目标标准问题记录交接契约（`IssueRecord` v1，12 月 O1 落地）

面向「对话实时诊断」「定时巡检」「ONES 基础诊断」统一向 `psa-pipeline` 移交深度分析/修复任务的 payload 草案：

```json
{
  "schema": "fms-issue-record/1",
  "idempotency_key": "fmsdiag:patrol:psa:sit:20261205-001",
  "origin": {
    "kind": "chat | patrol | ones",
    "diag_case_id": "internal:PSA-20261205-001",
    "source_ref": "CPYF10-280001",
    "conversation_id": "fmsdiag-internal-PSA-20261205-001",
    "diag_url": "http://<fms-diagnose>/cases/internal:PSA-20261205-001"
  },
  "scope": {
    "port": "psa",
    "system": "fms",
    "env": "psa-fms-sit",
    "is_live": false
  },
  "problem": {
    "title": "IGV7067 任务下发后停在 buffer 入口未前进",
    "summary": "实时对话/巡检初判：jobflow 已下发任务但路由段返回空路径，需查源码与起仿真车复现",
    "time_window_sgt": {
      "start": "2026-12-05T09:50:00+08:00",
      "end": "2026-12-05T10:05:00+08:00"
    },
    "entities": {
      "vehicles": ["IGV7067"],
      "containers": [],
      "job_ids": ["JOB-99102"]
    }
  },
  "triage": {
    "topic_id": "task-stuck",
    "preliminary_category": "suspected_fms_bug",
    "needs_sim_repro": true,
    "suspected_services": ["fms-scheduling", "fms-routing"]
  },
  "evidence_refs": [
    {
      "kind": "gateway_query | log_excerpt | db_check | e2e_run",
      "label": "SIT jobflow 10:00-10:05 关键日志",
      "ref": "fmsdiag://evidence/ev-88312",
      "digest": "sha256:..."
    }
  ],
  "handoff": {
    "requested_mode": "deep_rca | rca_and_repro | rca_and_repair",
    "created_by": "wuan",
    "start": true
  }
}
```

### 字段与行为约束
1. **`idempotency_key` 强幂等**：相同 `idempotency_key`（或相同 ONES `source_ref`）重复投递返回已有 Case，**不重复启动新诊断轮**。
2. **`is_live: true` 强隔离**：LIVE 生产问题记录进入流水线后，自动禁用 SIT Loki 通道（既有 `sit_logs_allowed` 守卫）并默认提示仿真复现须基于脱敏参数在独立 E2E 仿真环境构造，严禁触碰任何生产通道。
3. **`evidence_refs` 只传引用与摘要**：原始日志/附件通过诊断台统一数据层只读拉取或按需落盘，不把数 MB 原始日志塞进建单 JSON。

---

## 3. 防重复与单权威矩阵

| 关注点 | 唯一权威方 | 另一方行为约束 |
|---|---|---|
| 港口/环境/采集通道事实 | `fms/diag-registry` | `psa-pipeline` 只做投影副本 + `check_registry_drift.py` |
| 诊断主题与通用只读检查 | `fms/diag-packs` | `psa-pipeline` 只留 2+ 流程级深场景 + `check_packs_drift.py` |
| 统一问题记录台账（对话/巡检/告警/工单汇总） | `fms-diagnose`（`diag_cases.py`） | `psa-pipeline` 不再新建独立问题登记台（74 号稿保持搁置） |
| 深度根因/仿真复现/修复/验证/MR 状态机 | `psa-pipeline`（SQLite + `workflow.py`） | `fms-diagnose` 只做读时状态映射 + 外链，不复制状态机 |
| PSA ONES 评论自动回写 | 明确单一责任方（经配置开关二选一） | 当 `psa-pipeline` 负责某 ONES 单回写时，`fms-diagnose` 绝不重复发评 |
| 原始凭据（JumpServer / Loki / Collector / Platform） | 采集类归 `fms-diagnose` MCP Gateway；E2E 写类留 `psa-pipeline` 服务端内存 | 绝不进命令行、日志、沙箱或跨仓复制 |

---

## 4. `psa-pipeline` 耦合债分阶段迁出清单（供 12 月及后续迭代核对）

| 现有耦合模块（`psa-pipeline`） | 当前痛点 | 解耦去向与阶段 |
|---|---|---|
| `pipeline/tickets.py` + `autodiag.py`（ONES 全量预热与自动扫描） | 与 `fms-diagnose` `ones_workbench` / `issue_watch` 重叠，开启自动诊断时易双边触发 | **12 月（O1）**：先加互斥策略与统一 `IssueRecord` 入口，保留开关；**后续**：将工单扫描/巡检触发收归 `fms-diagnose`，流水线纯被动承接交接 |
| `mcp/sit_logs/`（本地 JumpServer/Loki 采集 MCP） | 凭据维护在 `dev13–16` 本地配置，与 `fms-diagnose` `gw_jmslogs`/`gw_grafana` 重复 | **12 月（O1 KR1.3）**：首刀接入 `fms-diagnose` 统一采集网关（带回退开关）；验证稳定后逐步下线直连凭据 |
| `pipeline/intake_ticket.py`（`sys.path` 动态 import `fms-server/.claude/skills/`） | 强耦合 `fms-server` 仓库内脚本路径 | **后续**：由诊断平台统一拉单/预备上下文后通过 `IssueRecord` 传入，或收敛为显式版本化包 |
| `pipeline/process.py`（单文件同时编排准备、诊断、沉淀、自动回写、状态切修复） | 修改诊断逻辑容易牵动修复状态机 | **12 月（O1/O2）**：新接入的 `IssueRecord` 适配与 E2E 仿真复现拆独立子模块，严守 `workflow.py` 声明与 `design-gate.md` |
