---
name: e2e-sim-repro
description: >-
  Standard operating procedure, MCP contract, and safety guardrails for reproducing FMS/PSA
  vehicle task behavior issues on fms-e2e-platform using temporary simulation vehicles
  (vehicle-simulator / sim_spawn_vehicle) and adhoc cases (fromCase + retarget, .scn, expectLogs),
  capturing reproduction evidence into psa-pipeline (.pipeline/repro_evidence.json), and reusing
  the exact reproduction case for post-fix verification (baseline red -> fix green). Activate when
  diagnosing dynamic vehicle/job/routing/buffer anomalies that require simulation reproduction or
  when implementing/debugging E2E reproduction integration in psa-pipeline, fms-e2e-platform, or
  diag-packs.
---

# E2E 仿真车复现取证与验证衔接（`e2e-sim-repro`）

在诊断涉及**车辆任务行为、状态机切换、路径/Buffer 冲突、多车争用**的 PSA/FMS 问题时，按本技能通过 `fms-e2e-platform` 受控起仿真车复现并沉淀标准证据，且支持无缝复用为修复后的回归验证用例。

> 完整 MCP 工具分层、字段形状、`adhoc-cases` 约束与 `.pipeline/repro_evidence.json` 契约见 [references/mcp-and-adhoc-contract.md](./references/mcp-and-adhoc-contract.md)。

---

## 1. 适用判定（何时触发仿真车复现）

**应触发**：
- 静态日志/源码分析后仍存在关键动态假设未闭环（如「任务下发后车辆未前进」「Buffer/路线决策异常」「多车/吊机时序争用」「TOS/HTMS 复位/旁路告警后状态残留」）；
- 问题需要验证某组输入条件下是否稳定复现指定错误日志、拒绝行为或卡死状态；
- 已进入修复前阶段，需要一条在基线上必红的复现用例作为后续修复验证的红→绿对照。

**禁止触发**：
- 纯配置核对、纯文案/字段缺失、纯外部系统报文未发出（可由静态日志直接定性）；
- 现场 LIVE 环境实车排查（**严禁对任何 LIVE/生产环境发起写操作或起仿真车**）；
- 尚未完成基础日志时间窗核对与初步假设收敛前（避免盲目试跑浪费环境锁）。

---

## 2. 六步标准复现流程

### Step 1：选环境与强预约锁（防抢占、避专用环境）
1. 调 `list_environments` 获取 `fms-platform-13`（`50.13:8100`）或 `fms-platform-16`（`50.16:8100`）空闲环境。
2. **硬过滤**：严格读取 `psa-pipeline/vendor/console/env-rules.json`，跳过所有专用验收环境（当前为 `fms-platform-16` 的 `multi-routing`、`obstacle-probe`）。
3. 调 `reserve_environment(env, holder=<case_id>, ttlMin=60..120)` 拿锁，**严禁传 `forceReservation`**。遇 `423`（`locked`）不重试、直接换下一个候选环境或排队。
4. 调 `get_environment` 记录环境当前镜像版本快照（用于证据溯源与异常还原）。

### Step 2：核查车队状态并按需起临时仿真车
1. 调 `sim_vehicles(env)` 查看当前仿真车与残留作业。
   - **关键避坑**：若某车的 `detailError` 非空，表示「未能查到明细」，**绝不能**当成「该车无作业」（见 `simproxy.go`）。
2. 如需干净初始态，仅针对本次要用的临时车执行 `sim_reset_job_state`；若无合适空车或需特定出生点/类型，调 `sim_spawn_vehicle` 起临时仿真车：
   - 车名必须满足正则 `^[A-Za-z0-9][A-Za-z0-9_.-]{3,31}$`（**禁止连字符开头**，防参数注入）；
   - 记录本次创建的临时车名列表 `spawned_vehicles`，供 `finally` 清理阶段逐台 `sim_remove_vehicle`。

### Step 3：构造 `adhoc` 复现用例（优先克隆 + 显式 `retarget`）
1. **优先路径（`fromCase`）**：从环境仓库已有用例（仅限 `scenarios/`、`worldcases/`、`world-batch-*/`）克隆并显式指定 `retarget`：
   - 单车复现用 `retarget: "auto"` + `vehicle: "<目标仿真车>"`；
   - 多车映射用 `retarget: "mapping"` + `actorRenames`（只认 `.scn` 中 `scenario_actor_states` 声明的车演员）。
   - **严禁只改 `spec.vehicle` 而不配 `retarget`**（会导致报告写 B 车、世界驱动 A 车的假阳性）。
2. **自定义路径（内联 `yaml` + `files`）**：
   - `metadata.id` **必须**以 `adhoc.` 开头；
   - 世界用例的 `.scn` 必须通过 `files` 附件随本次请求提交，`spec.world.scn` 写作 `adhoc/<metadata.id>/<附件名>`；
   - **禁止 `kind: External`**；单次提交总大小 ≤ 1 MiB；
   - 按现场真实证据构造车数/机数/箱型/动作间隔，**禁止用示例默认值凑数**（防复现形态失真）。
3. **强制带 `spec.expectLogs` 断言**：
   - 诊断复现阶段写 `min: 1`（确认现场症状/报错/状态卡住确实被逼出来）；
   - 若直接作为修复前红灯对照用例，写正向修复期望或症状 `max: 0`，确保在基线上**明确失败（red）**。

### Step 4：环境解析器预检（必做）
1. 提交后、运行前**必须**调用 `validate_adhoc_case(env, id)`。
2. 仅当返回 `ok: true` 且 `envChecked: true` 时才放行；若 `ok: false` 修正 YAML 或换环境；若 `envChecked: false`（如 `webui-outdated`），在证据中显式标注或切换至新镜像环境，不可静默忽略。

### Step 5：单跑触发与取证沉淀
1. 调 `trigger_run(env, kind="scenario", arg="<caseFile>", label=<versioned_label>)`（临时用例**禁止**放进 `suite`）。
2. 服务层异步轮询 `get_run`（**严禁在 LLM 会话内 `sleep` 空等**，遵守 `dsh` / `psa-pipeline` 长等待归服务原则）。
3. 运行结束后拉取并打包证据：
   - `get_case_report`（裁决、断言明细、`retarget` 自述）
   - `get_case_timeline`（任务/状态时间线）
   - `container_logs` / `file_logs`（按需截取命中窗口）
4. 写入标准复现证据产物 `.pipeline/repro_evidence.json`（含 `env`、`versions`、`spawned_vehicles`、`case_file`、`retarget`、`run_id`、`verdict`、`log_hits`、`cleanup_status`），供诊断结论作为实证引用。

### Step 6：强制清理与释放（`finally` 必执行）
无论运行成功、失败、超时或人工取消，都必须按序执行清理并记账：
1. 若运行仍在进行 → `cancel_run`；
2. 逐台删除本次新建的临时仿真车 → `sim_remove_vehicle`；
3. 清理受影响车队的残留作业态 → `sim_reset_job_state`；
4. 按需清理超量临时用例（`delete_adhoc_case`，默认平台 50 条/7 天淘汰，重要复现用例留待修复验证）；
5. 释放环境锁 → `release_environment`。

---

## 3. 复现即验证：无缝衔接修复阶段（O3）

同一条在诊断阶段验证有效的 `adhoc` 用例，直接复用到 `psa-pipeline/pipeline/verify/`：
1. **基线红灯门禁（`repro_baseline`）**：在未带修复的基线镜像上必须能稳定复现问题（症状 `min: 1` 命中，或修复后断言在基线上明确挂掉）；**在基线上也通过的用例视为无效复现，必须打回重写**。
2. **修复绿灯门禁**：换上修复镜像后跑同一条 `adhoc` 用例（断言 `max: 0` / 正向行为通过）+ 对照回归用例全绿，记录入验证账本。

---

## 4. 安全与工程红线（开发接入代码时必守）

1. **单一通路与零密钥泄露**：在 `psa-pipeline` 中所有平台调用必须经 `pipeline/verify/plat.py`（Streamable HTTP MCP、内网 `_NO_PROXY`、Bearer 令牌仅驻服务内存），**绝不把平台令牌暴露给 Worker 进程、`bwrap` 沙箱、命令行或日志**（不变量 5/6）。
2. **门禁前置**：凡在 `psa-pipeline` 新增诊断态 E2E 触发节点、待办或 `.pipeline/repro_evidence.json` 产物，必须先填 `docs/design-gate.md`（G1–G10）并在 `pipeline/workflow.py` 登记（`test_workflow.py` 对账）。
3. **只读 vs 受控写分层**：`fms-diagnose` 的 `MCP Gateway` 默认只放行 `readOnlyHint: true` 的 E2E 查询工具；涉及 `sim_spawn_vehicle` / `submit_adhoc_case` / `trigger_run` 等写工具，必须收口在带 `reservation` + 清理闭环的服务编排层执行，不得直接裸露给无围栏的自由对话会话。
