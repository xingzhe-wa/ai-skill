# `fms-e2e-platform` MCP 工具分层与复现契约参考

> 核对源码基线：`fms/fms-e2e-platform` `internal/platform/mcptool/annotations.go`、`internal/platform/simproxy/simproxy.go`、`docs/adhoc-cases.md`，以及 `psa-pipeline/pipeline/verify/plat.py`、`vendor/console/env-rules.json`（2026-11-30）。

---

## 1. 平台实例与禁碰环境

| 平台标识 | 地址 | 用途说明 | 严禁占用的专用环境（`env-rules.json`） |
|---|---|---|---|
| `fms-platform-13` | `http://192.168.50.13:8100/api/v1/mcp` | `dev`, `sit1–sit6` | — |
| `fms-platform-16` | `http://192.168.50.16:8100/api/v1/mcp` | `dev1`, `dev2`, `sit`, `smoke1` | `multi-routing`、`obstacle-probe`（release 上线验收专用，**全动作禁止**） |
| `fms-platform-12` | `http://192.168.50.12:8100/api/v1/mcp` | 登记于 `diag-registry/shared/tools.yaml` | 接入前须先核对环境列表与占用规则 |

- **传输协议**：Streamable HTTP MCP（`POST /api/v1/mcp`，`initialize` → `notifications/initialized` → `tools/call`），带 `Authorization: Bearer <token>`，走内网直连（`_NO_PROXY`）。
- **错误三分法**（`pipeline/verify/plat.py`）：
  - `locked`：HTTP `423` 或工具报错含 `423` → 不重试，直接换环境或排队；
  - `down`：超时 / 网络不通 / `408` / `429` / `5xx` → 退避重试（默认 3 次，15s 起翻倍）；
  - `rejected`：其余 `4xx` / 参数或解析错误 → 不重试，原样回传。

---

## 2. 仿真复现相关 MCP 工具清单（按注解分层）

### 2.1 只读工具（`readOnlyHint: true`，诊断台与流水线均可自动放行）
- 环境与配置：`list_environments`, `get_environment`, `environment_stats`, `get_env_config`, `get_service_env`, `get_sim_config`
- 车辆与地图状态：`list_vehicles`, `sim_vehicles`, `world_state`, `hdmap_query`
- 用例与预检：`list_cases`, `resolve_cases`, `validate_scenario`, `list_adhoc_cases`, `validate_adhoc_case`
- 运行与取证：`list_runs`, `get_run`, `run_log`, `get_run_diff`, `get_case_report`, `get_case_timeline`, `get_verdicts`, `container_logs`, `file_logs`

### 2.2 受控写工具（仅允许在带 `reservation` 锁与 `finally` 清理的编排层调用）
- **环境锁（幂等）**：`reserve_environment`（同一 `holder` 重复调=续约，禁 `forceReservation`）、`release_environment`（重复释放 no-op）
- **仿真车控制**：
  - 追加型：`sim_spawn_vehicle`、`sim_autoreset`（幂等）
  - 破坏型（`destructiveHint: true`）：`sim_remove_vehicle`、`sim_reset_job_state`
- **临时用例与执行**：
  - 追加型：`submit_adhoc_case`、`trigger_run`
  - 破坏型：`cancel_run`、`delete_adhoc_case`
- **仅修复验证阶段使用（诊断复现阶段禁止）**：`set_versions`（换镜像）、`deploy_environment`、`sync_scene`、`set_env_config`、`set_service_env`

---

## 3. `sim_vehicles` 与 `sim_spawn_vehicle` 关键细节

- **车名校验**：`^[A-Za-z0-9][A-Za-z0-9_.-]{3,31}$`（至少 4 字符、首字符必须字母或数字）。
- **车名 ↔ 仿真器 ID 映射**：由平台按环境 `deploy/env/test.env` 自动处理（`VEHICLE_SIMULATOR_VEHICLE_ID_PREFIX` + 去掉 `VEHICLE_SIMULATOR_VEHICLE_NAME_PREFIX` 后的车号，如 Tuas `IGV3001` → `1900363001`），调用方直接传标准车名，不要手拼仿真器 ID。
- **`sim_vehicles` 关键字段**：`id`, `name`, `type`, `x`, `y`, `heading`, `speed`, `status`, `jobId`, `taskId`, `systemMode`, `powerMode`, `nsControlMode`, `vsControlMode`, `stopReason`, `blockedBy`, **`detailError`**。
  - **必查 `detailError`**：非空代表本次未拉到车辆详情（网络失败或超过 enrich 上限），此时 `jobId`/`taskId` 为空串不代表空闲。

---

## 4. `submit_adhoc_case` 与 `validate_adhoc_case` 契约

### 方式 A：从仓库用例克隆 + 改车（推荐）
```json
{
  "fromCase": "world-batch-jobs/常规作业--卸船循环作业_45尺箱.yaml",
  "retarget": "auto",
  "vehicle": "IGV7067",
  "note": "复现 CPYF10-xxxxxx 任务下发后车辆未前进"
}
```

### 方式 B：内联 YAML + `.scn` 附件 + 日志断言
```json
{
  "yaml": "apiVersion: fms.fabu.ai/v1\nkind: Scenario\nmetadata:\n  id: adhoc.cpyf10-xxxxxx-repro\n  title: \"[adhoc] 复现任务下发未前进\"\nspec:\n  vehicle: IGV7067\n  world:\n    scn: adhoc/adhoc.cpyf10-xxxxxx-repro/case.scn\n  expectLogs:\n    - service: jobflow\n      pattern: \"<现场关键报错或拒绝特征>\"\n      min: 1\n",
  "files": {
    "case.scn": "<.scn JSON 原文>"
  },
  "retarget": "auto",
  "vehicle": "IGV7067",
  "note": "复现 CPYF10-xxxxxx"
}
```

- **可用 `expectLogs.service` 逻辑名（PSA/Tuas）**：`routing`、`simulator`、`system`、`jobflow`、`scheduling`、`world-sim`、`redis`。
- **提交后必查响应**：确认 `attachments[].jsonValid == true` 与 `retarget` 自述无误，再调用 `validate_adhoc_case` 核验 `ok: true && envChecked: true`，最后用响应返回的 `run.arg` 调 `trigger_run(env, kind="scenario", arg=...)`。

---

## 5. 标准复现证据产物草案（`.pipeline/repro_evidence.json`）

> 落地到 `psa-pipeline` 代码前须先在 `pipeline/workflow.py` 的 `ARTIFACTS` 中登记，并配套 `test_workflow.py` 对账。

```json
{
  "schema": "psa-repro-evidence/1",
  "case_id": "C-20261205-001",
  "source_ref": "CPYF10-280001",
  "created_at": "2026-12-05T10:20:00+08:00",
  "platform": {
    "server": "fms-platform-13",
    "env": "sit2",
    "reservation_holder": "C-20261205-001",
    "env_versions_snapshot": {}
  },
  "simulation": {
    "spawned_vehicles": ["IGV7991"],
    "reused_vehicles": [],
    "case_id": "adhoc.cpyf10-280001-repro",
    "case_file": "adhoc/adhoc.cpyf10-280001-repro/case.yaml",
    "from_case": "",
    "retarget": {"mode": "auto", "vehicle": "IGV7991", "actorRenames": {}, "opVehicles": ["IGV7991"]},
    "validate": {"ok": true, "envChecked": true, "webuiImage": ""}
  },
  "run": {
    "run_id": 1234,
    "label": "repro-C-20261205-001-r1",
    "status": "completed",
    "verdict": "reproduced",
    "expect_logs_summary": [],
    "timeline_excerpt": [],
    "log_excerpt_path": "notes/repro/run-1234.log"
  },
  "cleanup": {
    "vehicles_removed": true,
    "job_state_reset": true,
    "reservation_released": true,
    "errors": []
  },
  "reusable_for_verify": true
}
```
