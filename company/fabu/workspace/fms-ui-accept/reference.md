# fms-ui-accept · 云控知识库（实战提炼，改前先核对源码）

2026-12-02 首跑 277814 攒下的。以后摸到新机制就往这里加；「第二次还要用的进这里，只此一次的留在会话里」。

## 登录

- LDAP 登录用全局备忘 `~/.gemini/config/GEMINI.md` 的「公司内网通用账号」（用户 2026-11-26 授权；密码不进任何项目文件 / 回复）。
- 登录态存在内置浏览器（iab）的持久 profile，登录一次后常驻；`console_ops.ensureConsole()` 自动处理，停在登录页说明 session 过期，交还用户。
- 云控地址 `http://test.psa-fms.fabu.ai`（https 不通），登录后落 `/map`。

## 地图与选点机制（源码：fms-display/src/pages/JobMap/VesselCard/TravelBufferModal.tsx）

- 点击必须先**射中一条 lane**，`onChange` 才带落点触发；落点再判是否在 BF 格多边形内。
- **BF 格（BF2001–2127）本身就是 lane**：世界 x 3879.6–3894.7（整条带 15m 宽），每格沿 y 4m、间隔 2m；BF2001 中心 ≈ (3887.1, 27058.5)，相邻格 y 间距 6m。数据在 `window.mapUnit.sceneElements`（name 匹配 `/^BF2\d{3}$/`）。
- 世界坐标 → 屏幕：`scene = utm − portCenter`，`portCenter = (3810, 26570)`（`fms-display/src/renderer/Constants/configs.ts`），用**选点对话框**的 orthographicCamera 矩阵投到 CSS 像素。投影必须用 Modal 里的画布（`.ant-modal canvas`，1990×1008）；底图画布更大（2440×1360），拿错投影就废。
- 渲染器实例从 React fiber 找：画布元素往上找 `__reactFiber$`，hooks 链里找带 `orthographicCamera` 的对象（`console_ops.mjs` 的 `renderer()`，缓存在 `window.__mr`）。
- **泊位走廊之外的点击静默无效**（不射中 lane 就什么都不发生）；走廊上不在 BF 格内的点击 → "Exceeded the berth buffer range"。
- 格子在默认缩放下只有 ~6px 宽：人手盲点几乎必失败，**一律走 `pickBF()`（投影 + 微扫）**。这也是给开发/产品的 UX 观察：参考的 override 选点在可用性上值得他们自测。

## 校验分工（谁弹什么提示）

| 校验 | 在哪 | 提示 |
|---|---|---|
| 范围（BF2001–2127 多边形） | 前端 onPick | Exceeded the berth buffer range. Please re-select. |
| egress/ingress 间距 ≥48m | 后端（Confirm 后 axios 拦截器） | Travel buffer spacing is insufficient. Please re-select. |
| 船头距最近 QC ≥21.5m / 船尾 ≥26.5m | 后端（同上） | Insufficient distance to egress/ingress. Please re-select in the bow/stern direction. |
| 成功 | 前端 | Travel buffer adjusted successfully（弹窗两行值 + vessel_start/end_wharfmark_q 同步换算更新） |

## 确认过的实测坐标（277814 当时，泊位组合变了会漂）

- 右舷船 8001 船身：屏幕 (520–670, 100–160)；点 (610, 185) 开弹窗。
- 弹窗 Adjust（egress 行 / ingress 行）：屏幕 (774, 538) / (774, 596)——优先用 `clickAdjust()` 的 DOM 定位，坐标是兜底。
- BF 格投影（初始全港视野，zoom=1）：整条带是 y≈230 的横线，BF2010≈x206、BF2045≈x415、BF2055≈x475、BF2085≈x654、BF2090≈x685、BF2100≈x744；格距 ~6px。

## 云控手动验收入口（2026-12-02 277545 实测）

- **Debug 菜单**（顶栏 Debug，路由 `/debug/...`，skipPermission）子页：
  - `debug/message-log` — **Solace Message Log**：分页列表（可按 trans_id 筛）+ 完整报文详情 + **单条 Replay**（`POST /solace-message-log/replay/{id}`，弹窗可填 vehicleName 换车重发）+ 批量 replay。消息日志有记录 = FMS 已收到该消息（fms 落库）。
  - `debug/operate-log` — Operate Log（审计流水）；`debug/solace-queue` — Solace 队列监控；`debug/panel` / `global-monitor` 等。
- **User Activity**（用户操作追踪看板）：Fault Diagnosis 菜单下 `…/userActivity`；审计 API：`GET /fabu-api/system/operateLog/userActivity`。
- **旁路字典**：`GET /fabu-api/system/bypass/search`（bypassId / bypassCode / enabled）；signal_id 必须是 BYPASS 表启用着的 bypass_id（uint32）。
- **登录**：`POST /fabu-api/system/user/login`（用户名/密码），返回 `data.token`；后续请求 `Authorization: Bearer <token>`。axios baseURL = `/fabu-api`。
- **FMDS**（Vehicle Console）：路由 `/fmds`，hidden（从地图 / 车辆列表点车进入）；车辆告警 / 旁路状态 / 控制面板在这。

## 验收过的实测行为（277545，2026-12-02）

- aht_rst_alrm / aht_byp_alrm 消息类验收：4 过 / 2 欠（网络）。测试 broker 实际订阅**含**这两个 trans_id（场景仓 solace-config.json 没有——配置漂移，换环境要补订阅）。
- signal_id 传字符串 → JsonFormat 拒（`Not an uint32 value`）；传未启用 id → 字典拒（`unknown or disabled bypass_id=[…]`）——两者都是有效校验用例。
- 拒绝日志形态：校验拒 = WARN（reason=…）+ AbstractHtmsMessageHandler ERROR（正常表现）；解析拒 = ERROR 里没原因，去 error.log 抓 `InvalidProtocolBufferException` 行。
- Loki 窄化用 handler 类名（如 `|= "AhtBypAlrmHandler -"`），业务词会被告警心跳（bypassesCount）刷屏。

## 验收过的实测行为（277814，2026-12-02）

- 范围外 toast ✓；BF2085（离 ingress 29m）→ 间距拒 ✓；BF2010（邻左船 QC）→ QC 拒（bow direction）✓；BF2045/BF2100 调整成功 ✓。
- 后端拒绝后 selectedBuffer 保留、Confirm 仍亮，可直接换格再确认。
- 首轮验收：7 过 / 1 没触达（#8 权限项需无权限账号）。

## 步骤脚本

- `steps/steps-277814.json`：主路径（开弹窗 → egress BF2045 → ingress BF2100 → 截图断言），用 `console_ops.runSteps()` 回放；回归时分钟级跑完，不重新摸索。
- 校验分支（#5–7）不在主脚本里：按需往 steps 里插 `pickBF`(边界格) + `confirmModal`。注意：范围外选点会清掉已选格，插在主路径之前做。

## 工具边界

- 浏览器一律走内置浏览器（iab）：录屏（M2）只有它支持；用户的 Chrome 桥接不支持录屏。
- `node_repl` 的调用走 DeferredToolCall 通道（2026-12-02 实测直发会异常）。

## 双箱（2×20）DI 全链实测（2026-12-08，IGV7059，CPYF10-278151）

- 权威报文序照 e2e：`fms-e2e-platform/flows/job-di-twin-prod.yaml`（同 slot→YC_HT_REDOCK 换端）、`job-di-twin-yard-two-bays-go-slot.yaml`（两贝→aht_send_go_slot_dtl）。成品报文体：`issues/fms/278151/ui-accept/bodies/`。
- `simulate_htms_message.py` 原生不支持 redock/go_slot/双 detail：`--trans-id aht_redock|aht_send_go_slot_dtl --body-file`（任意 trans_id 大写直发）+ `--body-file` 自定义 body。redock body 只需 aht_id/aht_m/ht_job_id/dest_locn_m/dock_posn_c/door 字段（toPos 由 handler 从在案单回填）；go_slot body 只要 aht_id + ht_job_id。
- **车辆前置两查**：① `GET /system/vehicle/listAll` 看 opMode——SYSTEM_MODE_ST 会让 asgn/rmv_job 静默拒（消息 SUCCESS 但无效果）；切回 `POST /system/vehicle/changeMode {"vehicleName","opMode":"SYSTEM_MODE_OP"}`。② Loki 查 fms-scheduling `[GhostLock] found_buf_id is none`——buffer 调度坏时所有 buffer_required 任务卡死，直接 `buffer_required=false` 绕过。
- **到位上报缺口（2026-12-08 实测）**：车停稳在目的点（route FINISH、位置=目的点）但 instruction 进度缺失 → 任务停在 MOVDEST 不转 CNTRHDLD → mount M/O 被「Skip finishing…task type does not match」跳过。FMS 侧断言（派工参数）不受影响；「到位后才能发」的步骤会卡死，记「没触达-环境」。清箱缓存可用 O 报文（按 cntr_n 清，不受相位门影响）。
- 断言读 jobflow 日志（Loki 直查 `http://192.168.3.98:3100`，网关 502 时它最稳）：SMALL 第二箱=`NoDoorDir SMALL mode second offload box handed to routing, evidence=seq=2`；redock=`Redock NoDoorDir offload docks by current vehicle heading`；monitor 修正=`Applied routing arrival direction` / `route keeps vehicle heading`；朝向约束下发才有的日志=`目的地车辆行驶方向`（缺席=未下发）。
- 本机 Chrome 对 `*.fabu.ai` 一律 ERR_BLOCKED_BY_CLIENT（裸 IP、--host-resolver-rules 都拦不掉）：UI 走 `http://192.168.3.170/`（相对路径 API 同源）。

---

## headless 执行内核（2026-12-09 起，278087 实战）

工具在 `scripts/headless/`，详细说明见它自己的 `README.md`。这里只记「以后还会用到」的关键机制。

### 为什么换 headless（用户明确要求）

v1 用真实 Chrome + 真实坐标点击 → **Chrome 被激活，键盘焦点被抢走**，用户正在打字的内容会跑进云控筛选框。这不是偶发，是那种载体的必然后果。headless 无窗口，物理上不可能干扰键盘。
实测提速：278087 单次 151 分钟 → **116 秒**（约 78×）。

### 三层拆分（重要：别再把 API 能验的事拿 UI 去验）

| 层 | 验什么 | 手段 | 速度 |
|---|---|---|---|
| L1 后端事实 | 任务作废、asgn 是否放行、User Activity 落库、报文收到 | 云控 API + Solace Message Log + Loki | 秒级 |
| L2 前端事实 | disabled 属性、tooltip 文案、弹窗文案、表格行 | headless Playwright DOM 断言 + 截图 | 数秒 |
| L3 视觉事实 | 地图渲染、颜色、布局、canvas 拾取 | 截图交人抽查 / BF 投影（走 v1） | — |

278087 的 7 个点里 5 个纯 L1/L2。**先问「这个点能不能用 API/DOM 表达」，再考虑点 UI。**

### 云控后端常用接口（造场景/取证，比 UI 快一个数量级）

| 用途 | 接口 |
|---|---|
| 登录 | `POST /system/user/login` {username,password} → `data.token` |
| 在线车（心跳 10s 内） | `GET /system/vehicle/listOnlineVehicleNames` |
| 车辆详情（含 opMode/override/jobType） | `GET /system/vehicle/{id}`；列表 `/system/vehicle/listAll` |
| **车辆实时状态+位姿+告警+jobInfo** | `GET /system/debug/query/vehicle/{name}`（返回的大字段是 JSON 字符串，要二次 parse） |
| 切模式 | `POST /system/vehicle/changeMode` {vehicleName, opMode} |
| 开关打点 | `POST /system/vehicle/override` {vehicleName, override} |
| 打点/去点 | `POST /system/jobOrder/moveToPoint` {vehicleName, location:{utmX,utmY}} |
| ST 充电 | `POST /system/jobOrder/moveToChargingSt` {vehicleName, chargingName} |
| 老充电（非 ST） | `POST /system/jobOrder/moveToCharging` |
| 任务单 | `GET /system/jobOrder/page?current=1&size=N&vehicleName=X` |
| Solace 报文日志（**验证 asgn/call_in 是否落地**） | `GET /system/solace-message-log/page?...&vehicleName=X&messageType=AHT_ASGN_NEW_JOB`，看 `processingStatus` |
| User Activity | `GET /system/operateLog/userActivity?...`；活动名列表 `/userActivity/activities` |
| 活跃测试执行 | `GET /system/liveOperation/execution/list`（**同时覆盖 TestSite 和 LiveOperation**，状态 NOT_STARTED/RUNNING/PAUSED） |

### 选车的真实判据（源码口径）

- **在线** = 车端心跳 10s 内（`VehicleServiceImpl.refreshOnlineVehicleNames:1078`，`System.currentTimeMillis() - header.messageTime < 10s`）。
  `listAll` 返回 1029 台，大量是没车端进程的历史数据——**按它挑车会挑到死车**。
- `listOnlineVehicleNamesWithoutSTAndTask` 名字骗人：实际返回的是「**只有 ST 模式**且无 TestSite/LiveOperation 任务」的车，不是"排除 ST"。
- **纯仿真车**看 `version` 含 `simulator`（如 `v1.0.0-simulator`，共 392 台）；其余是挂某人开发分支固件（`tuas-v5.1/xxx`、`cpyf9-xxx-rc-dev/xxx`），可能是同事正在调试的对象。
- **空壳仿真车位姿是 (0,0)**（IGV7001/IGV7002 实测）→ 能断言 UI，但**不能造位置相关任务**（见副作用红线）。

### 踩过的坑（全部已在代码里处理）

1. **登录态必须 `launchPersistentContext(profileDir)`**；`browser.newContext()` 是临时的，第二次跑就掉登录页。
2. **`goto` 后要等"落定态"**：可能落 `/login` 也可能地图；只等 `vehicle-tree` 会超时。
3. **操作卡是 antd Dropdown，点菜单项会触发 onClose 把卡关掉** → 截图必须在点击前；下一个点先 `dismissOverlays`。
4. **上一点的 Warning 弹窗会遮挡下一点所有点击**（症状：`locator.click: Timeout 30000ms`）→ 每点开始前清浮层，这是 P3→P4 连续失败的真因。
5. **P6 跳到 UserActivity 页** → 后续点要 `ensureOnMap` 回地图。
6. **车辆树默认只显示 Powered On** → 搜不到先勾 All。
7. **TestSite 只能在 ST 起**，首点距车 <5m、朝向差 <30°；报「位置/朝向都不匹配」可能实际是模式不对。且每次重试要**重读位置**（缓存/车辆会变）。
8. **车上有箱 → 充电 110103**。
9. `js-yaml` 在 ESM 下是命名导出：`import * as yaml from 'js-yaml'`，不是 default。

### 环境副作用红线

见 SKILL.md 同名章节。一句话：**无位姿车不许派位置任务**，否则触发 `FMS_BUFFER_SELECT_FAILED`(CRITICAL)，FMS 自身告警不走超时清理（`VehicleAlarmServiceImpl:506` skip `alarmType=FMS`），空壳车永远恢复不了 → 永久污染。2026-12-09 已误伤 IGV7001/IGV7002 各一条，切 TN/OP、改 override 都清不掉，需人工处理。

## 提速复盘（2026-12-09，session 63f7b48d 实测 51 分钟）

用会话记录逐条核对了 1548 条事件（239 次工具调用），**不是工具慢，是流程在等人**：

| 耗时 | 秒 | 占比 | 根因 |
|---|---|---|---|
| **等人回答提问** | **1137** | **37%** | 2 次提问：一次等 87s，一次等 **1050s（17.5 分钟）** |
| 循环轮询等待 | 419 | 14% | `for i in seq 1 15; do sleep 10; run_case.mjs --dry-run; done` |
| 查 Loki | 165 | 5% | 32 次 curl |
| 纯 sleep | 152 | 5% | 13 次 |
| 发 Solace | 123 | 4% | 25 次 |
| 跑 python 脚本 | 76 | 3% | 17 次 |
| 杂项 bash | 30 | 1% | 60 次 |
| **headless 用例** | **0.1** | **0%** | ← 一次都没真跑（都在 `--dry-run`） |

**结论：headless 内核本身不慢，是没被用起来。**

### 三条硬规则（已写进 SKILL.md）

1. **开跑后禁问**。跑到一半遇到车被占/卡死/不可用 → **自动换车**，不回头问。只有「所有合规车都不可用」才报错退出。
2. **禁止外层 shell 轮询**。等状态收敛用声明式 `wait: {until: "field=value", timeoutSec: N}`；`setMode`/`setOverride` 本身就等生效。实测算过：外层 `for+sleep` 白耗 419 秒。
3. **默认 `vehicle: auto`**。手工 `--vehicle` 会先做健康检查，不健康自动换（实测：指定有告警的 IGV7001，2 秒内换到 IGV3013 并跑通）。

### 车"健康"的正确判据（踩过的坑）

**用车端指令缓存 `jobInfo`，不是 DB 的 `fmsJobStatus`。**

测试环境 DB 里有大量**僵尸 DISPATCH 单**（`jobInfo=None`，车早没指令了，单子还挂着，有的挂 90 分钟）。
第一版健康检查按 DB 判 → 12 台在线车全被误杀 → 报「连续 3 台都不可用」。
改成看 `/system/debug/query/vehicle/{name}` 的 `jobInfo`（车端真实指令）+ 活跃告警，才对。

### 这个会话里其他可省的

- 7059 被 chenshaojie 的残留单卡死（routing 失败 10783 次）→ **应该直接换车**，而不是问用户要不要清理别人的单（那次问了 17.5 分钟）。
- 用户回「你就按照 /fms-ui-accept 去执行就好」= **明确授权自主执行**，此后不该再问执行方式。
