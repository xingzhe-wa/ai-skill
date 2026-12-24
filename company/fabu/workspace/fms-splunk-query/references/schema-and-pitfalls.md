# FMS Splunk 字段Schema、版本差异与避坑参考

> 完整通用模板索引见 `psa-ahtfms/fms-server/doc/splunk-troubleshooting-queries.md` 与 `splunk-htms-export.md`；本文件只保留每次写 SPL 高频查阅的权威锚点与实证坑位。

## 1. 环境与日志信封结构

| 项 | PSA LIVE 生产（2026-12 实证） | 公司测试环境（如 `test-fabu-fms`） |
|---|---|---|
| `index` | `ops_gtosplus_fms` | `ops_gtosplus_fms` |
| `kubernetes.namespace_name` | `tll-fabu-fms` | `test-fabu-fms`（以实际部署为准） |
| `sourcetype` | `httpevent` | `httpevent` |
| `kubernetes.container_name` | `fms-jobflow` / `fms-system` / `fms-diagnostic` | 同左 |
| `message` 字段形态 | 单值字符串 | **双值相同数组**，第一行后必须加 `\| eval message=mvindex(message, 0)` |

日志行标准头：`<日期> <时间> <服务> <级别>  <traceId> [<线程>] <logger> - <正文>`。
- `traceId` 仅覆盖单次线程处理（HTTP/JMS/定时任务），不跨 Solace/车端透传；`NON_TRACE_ID` 不可按 traceId 配对。
- 采集层 `vector` 偶发重复采集，统计前须按业务主键或 `_time + msg` 做 `dedup`。

## 2. 车号与 HTMS 报文锚点规则

- **双锚点原则**：HTMS 报文多带 `aht_m`（如 `IGV3026`）和 `aht_id`（`190036` + 4 位车号数字 = `1900363026`），但部分报文（如 `aht_go_to_prk`）只带 `aht_id`。索引层统一写 `(IGV3026* OR 1900363026)`。
- **不带车号的常见行**：`车辆已锁定`、`装卸操作已完成`、部分 HTTP 写操作（`/jobTask/cancel` 只带 `taskId`）、gRPC 响应行——严禁把车号放进这些查询的第一行，应优先用自带 `vehicle_id` 的 `FMS_INDICATOR_EVENT`（如 `job_event`），或先拉全量再按 `job_id`/`job_task_id`/`traceId` 关联。
- **HTMS JSON 冒号空格**：入站 `Received htms message:` 的 JSON 冒号后可能有空格，写 `rex` 时冒号后带 `\s*`；`FMS_INDICATOR_EVENT` 与 `ProtoUtils.toJson` 为紧凑 JSON，但用 `spath` 最稳。

## 3. 核心业务字段与常见认知陷阱（源码核对）

1. **`AHT_SEND_CALL_IN_DTLS`（`fms-protocol/proto/htms/job_message.proto` + `JobOrderFactory.java`）**：
   - `gtosplus_ops_header.event_id`：一次 call in 唯一键（双箱打包在同一个 `dest_loc_details[]` 内时共享同一 `event_id`）。
   - `job_type_c` 才是装/卸动作（`MNT` 装车 / `OFFLD` 卸车，未传默认 `MNT`）；`op_type_c` 是作业大类（`LO` 装船 / `DI` 卸船 / `IY` 堆场倒箱 / `OV` 打点 / `CH` 充电）。
   - `buffer_required_i` 为 proto2 `optional bool`，传 `true` 表示先去 buffer 暂存，去目的地时显式传 `false` 或省略——过滤必须写 `(isnull(buf_req) OR lower(tostring(buf_req))="false")`。
   - 位置字段在 `dest_locn_m.locn_o`：`block_m`（如 `N224`，不含 `EF` 前缀）、贝位同时兼容 `coalesce(bay_m, endfeed_bay_m)`；`LocationUtil.getLocationCode` 会拼成 `EFN224` 或 `EFN224#1`。
2. **`FMS_INDICATOR_EVENT` 的 `job_context`（`MessageIndicatorEventPublisher.java`）**：
   - 每次 `SolaceNsMessageProducer.sendJobTaskCommandMessage`（含正常派单、选贝建新任务、同步路径重发、模式切回）都会打一条 `job_context`。
   - 按入贝移动任务统计时，按 `job_task_id` 去重，且显式限定 `in(job_task_type, "JOB_TASK_TYPE_MOUNTMOVDEST", "JOB_TASK_TYPE_OFFLDMOVDEST")`，避免把 `PREPDOCKG`（二次对位）和 `AUXILMOVDEST`（充电/维修等辅助任务）混入装卸。
3. **EF 路口清场版本漂移（`fms-1.9` vs `fms-1.13+`）**：
   - **1.13+（含 `CPYF10-277534`）**：`esb_bridge` 计时连续无障碍物满 15s 才报 `is_clear=true`；日志格式为 `endfeed clear request >> <received|skipped|finished> >> <中文描述> >> ... isClear=... isBlock=...`（`skipped` 常见 `reason=blocked` / `counting` / `not clear` / `no dispatching EF job order` / `bay already assigned` / `not waiting at endfeed`）。不再出现 `>> start` / `>> waiting` / `>> reset`。
   - **1.9 旧版**：FMS 自身计时，`>> received` 不带 `isBlock` 与中文描述，会出现 `>> start` / `>> waiting` / `>> reset`。
4. **高频定时噪声黑名单（勿忘排除，否则 10000 行仅覆盖约 10 分钟）**：
   - `"send quay crane to"` / `"send yard crane to"` / `"send vessel info to"` / `"send container info to"` / `"send stop point to"`
   - `"send route notify"` / `"[notifyRouting]"` / `"vehicleTrajectoryStatus length"` / `"开始执行定时任务"`
   - `"vehicleBasicStatus"` / `"vehicleDetailedStatus"` / `"Refreshing online vehicle names"` / `"filter remote vehicles"`
   - 告警刷屏：`"alarmEventStatus"` / `"handleAlarm"` / `"vehicle_alarm_event_status"`
   - WS/监控：`"用户:recorder"` / `"WS_TYPE_VEHICLE_GROUP"` / `"solace queue alert"`
