---
name: fms-splunk-query
description: 根据客户/现场需求或 ONES 工单，结合 PSA FMS 源码链路与协议契约生成 Splunk 查询（SPL）的驱动技能。只要用户要生成、修改或优化 FMS/PSA 的 Splunk 语句，按车号+时间窗拉某类作业/清场/上下行全链路日志，或按口径统计全车作业量、call-in 明细与异常激增排查时立即启用——哪怕用户只用口语描述业务现象、没提协议或字段名。
---

# FMS Splunk 查询生成驱动（Code-Anchored Dual-Tier SPL Driver）

> **核心原则**：Splunk 是 Schema-on-Read（查询时解析），**写 SPL 前必须先锁口径粒度并从当前分支源码/协议核对字段**，禁止凭记忆拼字段或混用版本过时的日志正则。
> **关联门禁**：排查环境路由问题（公司内网 Loki vs 现场 SIT vs LIVE Splunk）先遵守 `psa-env-log-triage`；涉及完整工单取证先遵守现行环境事实。

## 一、为什么不能直接写 SPL（4 条设计支点）

1. **Fact Grain 先行**：同一业务在代码里有箱（`DestLocDetails`）、任务（`job_task_id`）、作业单（`ht_job_id`）、指令（`event_id`）四层粒度；不先对齐「最终一行代表谁」，聚合数一定会算多或算少。
2. **Contract-First 源码锚定**：普通日志中文文案随版本演进，`FMS_INDICATOR_EVENT`、`.proto` 与 Handler 源码才是字段唯一权威（SSOT）。
3. **Macro-Micro 双层联动**：全量统计负责发现全局激增/异常热点，单车链路负责锁定单车 + 时间窗看因果细节；两层共用同一套主键与术语口径。
4. **防 Splunk 采集与分词陷阱**：`fms-jobflow` 每分钟约 1.3 万行定时广播、测试环境 `message` 是双元素多值、`vector` 采集可能重放整行、proto 可选 `false` 可能在 JSON 里省略——不在模板里内置防线就会漏单或卡死查询。

---

## 二、4 阶段驱动管线（严格按序推进）

### Stage 1｜语义定界与 Fact Grain 收敛

接到需求后，先将口语翻译为 4 项精确边界：

1. **Fact Grain（行粒度与去重主键）**：明确一行代表 1 次指令（`event_id`）、1 次移动任务（`job_task_id`）、1 张作业单（`ht_job_id`）还是 1 个箱子。
2. **业务入口集合**：列出覆盖哪些 `trans_id` / 事件源（例如 `aht_send_call_in_dtls` 是否含 `aht_asgn_new_job`，或只看某一类 `event_type`）。
3. **前置排除项**：如 `buffer_required_i=true`（去 buffer 暂存）、`PREPDOCKG`（湾内二次对位）、`AUXILMOVDEST`（充电/修车辅助）。
4. **Macro 与 Micro 需求范围**：是否既要全量统计（趋势图 + 明细表），也要单车全链路追踪（含心跳折叠）。

> **分叉门禁**：若上述 1–3 存在 **≥2 种**合理业务解释（如「按箱算」vs「按 call-in 算」、「含未选贝排队」vs「仅已入贝」），必须先用 `ask_question` 单轮收敛口径再查码写 SPL。

---

### Stage 2｜Schema-on-Read 源码锚定

在动手写任何管道之前，先读 [`references/schema-and-pitfalls.md`](references/schema-and-pitfalls.md) 核对基础元信息与防坑清单，再按以下优先序查阅当前工程代码（通常位于 `psa-ahtfms/fms-server` 与 `psa-ahtfms/fms-protocol`）：

| 优先序 | 数据源 | 适用场景 | 核对文件 |
|---|---|---|---|
| **1（首选）** | `FMS_INDICATOR_EVENT` | 行程、派工上下文、到达/锁车、装卸、告警、bypass、遥控指令、操作审计 | `fms-server/doc/indicator/fms-indicator-event-contract-v1.json` + `MessageIndicatorEventPublisher.java` / `TripIndicatorEventPublisher.java` |
| **2（补充缺省字段）** | HTMS 入/出站原始 JSON（`Received htms message:` / `send <trans_id> message to htms:`） | 指标事件未透出的字段（如 `buffer_required_i`、`block_m`、`bay_m`、`dest_loc_details[]` 数组、按 `event_id` 去重） | `fms-protocol/proto/htms/*.proto` + 对应 `*Handler.java` |
| **3（中间决策）** | 业务链路普通日志 | 仅用于指标与报文看不到的中间跳过/重试原因（如 `endfeed clear request >>`、`selected end feed bay`） | 目标 `ServiceImpl` / `Handler` 源码及 `fms-server/docs/specs/*-log-points.md` |

**本阶段完成判据**：所有将放进 SPL 的字段名、枚举值、正则捕获组与版本差异均在源码中亲眼核对到 `file:line`。

---

### Stage 3｜Macro-Micro 双层 SPL 合成

按以下标准结构成对产出（仅当用户明确只要其中一层时可省略另一层）：

1. **Macro 全量产出（两条同源同口径）**：
   - **明细表**：严格满足 Stage 1 锁定的 Fact Grain（一台车/一次目标事件一行），带 `dedup` 主键、可读业务维度列与时间格式列；
   - **聚合趋势表**：与明细表共享前半段过滤与 `dedup` 逻辑，末端用 `timechart span=1h ...` 或 `stats ... by ...` 统计异常激增，并附 1–2 个常用下钻改法（按区/按车排名）。
2. **Micro 单车全链路产出（一条）**：
   - **双锚点**：索引层与精确过滤同时覆盖车号（如 `IGV3026*`）与数字 ID（`190036` + 数字，如 `1900363026`）；提醒用户时间窗需比关注时刻**提前 15–30 分钟**防跨窗截断。
   - **因果时间线**：用 `eval stage=case(...)` 归并出可读环节名 + 一行 `summary`，按 `sort 0 _time` 输出。
   - **心跳折叠**：对高频周期上报（如 EF 清场 15s 心跳、车辆状态、告警）用签名拼接 + `streamstats current=f last(sig) as prev_sig by <主体>` 只留变化行，并显式标出如何关闭折叠看全量原始拍。

**必须遵守的 5 条 SPL 写法护栏**：
- **索引层禁放标点**：`#`、`/` 等符号在 Splunk 分词下行为不稳定，绝不放第一行索引词（如只能搜 `"EF"` 或 `"EFN224"`，精确判 `#` 放进管道 `where like(..., "%#%")`）。
- **索引层前置剪枝**：第一行必须含高区分度词（`"FMS_INDICATOR_EVENT"` / `"Received htms message: "` / 具体事件名），避开附录 B 高频广播模板。
- **数组与多值处理**：JSON 嵌套数组（如 `dest_loc_details{}`）用 `spath` 提取后显式用 `mvindex(..., 0)`、`mvjoin(...)`、`mvcount(...)` 处理，禁止直接对未提取数组做单值等式。
- **optional 布尔兜底**：proto2/proto3 默认 `false` 可能省略不打，判假必须写 `(isnull(flag) OR lower(tostring(flag))="false")`。
- **测试环境多值解包**：凡查询 `test-fabu-fms` 等测试环境，提醒在第一行后加 `| eval message=mvindex(message, 0)`。

---

### Stage 4｜黄金样本核验与输出交付

1. **正则与样本核验**：涉及 EF 清场、`AHT_SEND_CALL_IN_DTLS` 或核心提取模式时，运行 [`scripts/verify_spl_fixtures.py`](scripts/verify_spl_fixtures.py) 确认正则与 JSON 路径无误；若有用户提供或现场导出的 `.json` 日志，也可直接传入脚本实测回放：
   ```bash
   python3 /Users/wa/fabu/code/.agents/skills/fms-splunk-query/scripts/verify_spl_fixtures.py [可选: /path/to/splunk_export.json]
   ```
2. **双层人话交付**：
   - **第一层（人话摘要）**：3–5 句直接说明每条 SPL 的用途、核心去重/统计口径与排障怎么配合用；
   - **第二层（SPL + 源码依据）**：可直接复制执行的 SPL 代码块（标出「改这里」占位符）、字段与正则来源的精确 `file:line`、未覆盖边界（如未纳入的 `trans_id` 入口）以及是否直连过 Splunk 实跑的诚实声明。
