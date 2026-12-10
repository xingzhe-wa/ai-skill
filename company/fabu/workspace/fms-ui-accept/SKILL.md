---
name: fms-ui-accept
description: 一键自动化 UI 验收（只在本地 Mac 跑）：工单提交合到测试分支且测试环境镜像跟上后，用**独立 headless Chrome**（不碰用户浏览器、不抢键盘焦点）打开测试环境云控（test.psa-fms.fabu.ai），按 YAML 用例自动挑车、API 造场景、DOM 断言 + 截图、后端取证，出「过 / 没过 / 仅记录」验收单与导览。整单 7 个验收点约 2 分钟。触发：「验收一下 277814」「/ui-accept 277814」「277814 发布到测试了，跑一遍」「看看云控上的效果」。
---

# fms-ui-accept（一键 UI 验收）

方案与里程碑：`/Users/wa/workfile/code/fms-ui-console/docs/方案.md`（2026-12-02 定稿）。
核心：人只在开跑前确认一次（验收点 + 报文），其余全自动；产出让用户在测试验收前自己看一遍效果。

> **⚠️ 最重要的提速规则（2026-12-09 实测教训）**
> 单次验收 51 分钟，其中 **1137 秒（37%）是停下来等用户回答提问**——一次等 87 秒，一次等 **17.5 分钟**。
> 开跑后**绝不再问用户**。跑到一半遇到环境问题（车被别人的残留单占着 / routing 卡死 / 车不可用）：
> **自动换车绕开**，不要回头问。只有「所有合规车都不可用」才报错退出并一次性说明原因。
> 唯一的停点是开跑前的验收点确认。
产物在本地 `issues/fms/<slug>/ui-accept/`（`issues/` 不入库）：`facts.md/json`、`points.json → accept.json`、`shots/`、`sent/`、`accept.md`、`guide.html`。

## 两条执行路径（先读这段再动手）

| | **A · headless（默认，2026-12-09 起）** | B · 内置浏览器（v1，保留备用） |
|---|---|---|
| 怎么跑 | 独立 headless Chrome + YAML 用例，一条命令跑完 | 逐步操作内置浏览器（`console_ops.mjs`） |
| 抢焦点 | **不会**（无窗口，物理上不干扰键盘） | 会（真实坐标点击会激活 Chrome） |
| 耗时 | 7 个验收点约 2 分钟 | 单点 10–30 分钟（现场摸索） |
| 适合 | 断言可表达成 DOM/API 事实的（disabled、tooltip、弹窗文案、表格行、任务状态、报文） | canvas 拾取（BF 格选点）、录屏、需要人眼判观感的 |

**默认走 A。** 只有 A 表达不了（canvas 投影选点、录屏）才回退 B。

### A 路径怎么跑

```bash
# 权威源在工作区层：/Users/wa/fabu/code/.agents/skills/fms-ui-accept
# 各 Agent 目录（~/.dsh/skills、~/.claude/skills …）都是指向它的软链，从任一处进都一样
cd <skill 根>/scripts/headless
node run_case.mjs cases/<单号>.yaml --dir <issues/fms/<slug>/ui-accept>
```

> 首次或迁移到新机后，先 `cd <skill 根>/scripts/headless && npm i`（node_modules 不入库）。

用例 YAML 结构（照 `cases/278087.yaml` 抄）：

```yaml
issue: CPYF10-278087
vehicle: auto                 # auto = 自动挑车（推荐）
setup:                        # 全局前置，API 造干净起点
  - api: resetToOp
points:
  - id: P1
    page: 云控 · Job Monitoring · 车辆操作卡      # 在哪做
    action: ST + override 关时悬停 Charging      # 做什么
    expect: 置灰 + tooltip Please enable the override mode first   # 该看到什么
    setup:                    # 本点前置（API）
      - { api: setMode, mode: SYSTEM_MODE_ST }
    ui:                       # DOM 断言 + 截图
      - { op: openCard }
      - { op: assertMenuItem, code: vehicleOperate_singleCharging, disabled: true }
      - { op: assertTooltip, code: vehicleOperate_singleCharging, equals: "Please enable the override mode first" }
      - { op: shot }
    verify:                   # 后端取证（可选）
      - { api: solaceMessages, messageType: AHT_ASGN_NEW_JOB, expect: "processingStatus=SUCCESS" }
teardown:
  - api: resetToOp
```

支持的 `api`：`resetToOp` `setMode` `setOverride` `moveToPoint` `chargeInSt` `injectOtherJob` `ensureNoContainer` `wait` `waitChargingReady`

**等状态收敛一律用声明式 `wait`，禁止在外层写 shell 循环轮询**（实测踩过：`for i in seq 1 15; do sleep 10; run_case.mjs --dry-run; done` 白耗 419 秒 = 全单 14%）：

```yaml
      - { api: wait, until: "opMode=SYSTEM_MODE_ST", timeoutSec: 30 }
      - { api: wait, until: "override=true", timeoutSec: 15 }
      - { api: waitChargingReady }     # ST + override 开 + 无 DISPATCH 单
```

内核已内置轮询（`api.waitFor`），`setMode`/`setOverride` 本身就会等状态生效——**不要再套一层 sleep**。
支持的 `op`：`openCard` `assertMenuItem` `assertTooltip` `clickMenuItem` `assertModal` `assertNoModal` `confirmChargingStation` `shot` `gotoUserActivity` `filterActivity` `assertTableRow`
支持的 `verify`：`jobOrders` `solaceMessages` `userActivity` `getVehicle`

**默认不指定车**：`pick_vehicle.mjs` 自动挑「在线(心跳10s) + 无活跃测试 + 无告警 + 近 1h 无他人操作」的车；用例里有充电动作时会额外排除「有箱」的车；要造位置任务时要求位姿非 (0,0)。全被占时**报错退出不抢车**。

跑完产出：`accept.json`（含 `observed` 状态）+ `shots/` + `result.json`，可直接接 `accept_report.py render` / `make_guide.py`：

```bash
python3 scripts/accept_report.py render --dir $D
python3 scripts/make_guide.py --dir $D
```

详细的架构、9 条踩坑、**环境副作用红线**见 `scripts/headless/README.md`。

### 状态语义（compare 时别搞混）

- `pass` 断言通过，必须有截图
- `fail` 断言失败，带错误与失败截图
- `observed` **只记录事实、口径待产品拍板**（如"切模式后 override 是否复位"）。**不算过**——防止把"记录到了"误读成"行为正确"

## 前置

- 本地工作区有 `psa-ahtfms/fms-display`、`psa-ahtfms/fms-server`、`fabu-deploy`（判据只 `git fetch`）。
- PyYAML：拉单用 `/Users/wa/.config/fms-ui-accept/venv/bin/python3`（本机其它 python 没装 yaml）。
- A 路径：`scripts/headless/` 下已 `npm i`（playwright-core + js-yaml）；首次登录用备忘里的 LDAP 账号自动登，登录态存独立 profile `~/.cache/fms-accept-v2/profile-chrome`。
- B 路径：内置浏览器登录过云控一次（登录态在它的持久 profile）。

## 七步流程

| 步 | 做什么 | 用什么 |
|---|---|---|
| ① 事实 | 拉单子 → 跑判据（合到测试分支 + 镜像跟上） | `ones_issue_pull.py CPYF10-<单号>`（需求单拉不了 / 撞同号 DP 单就带前缀，再不行从开发机拷 issue.md）→ `deploy_state.py <单号> [--wait 20]` |
| ② 确认 | **唯一停点**：验收点表 + 报文清单 + 登录提醒，等用户点头 | 见下节 |
| ③ 准备 | 验收点要的数据：后端接口造数 / 发报文 | 接口走云控后端；报文走 `solace_sim.py`（dry-run 过的参数直接发，留痕 `sent/`） |
| ④ 演示 | 逐条验收点：操作 → 等 → 判定 → 截图 | **A（默认）**：`node scripts/headless/run_case.mjs cases/<单号>.yaml --dir $D`——API 造场景 + headless DOM 断言 + 后端取证，一条命令跑完。**B（备用）**：`scripts/console_ops.mjs`（登录 / 点船身 / Adjust / pickBF / Confirm / 截图，见 `reference.md`），仅用于 canvas 选点 / 录屏 |
| ⑤ 导览 | 验收单 + 截图打成自包含导览文件（HTML 单文件 + PDF），给测试 / 产品翻 | `make_guide.py --dir $D`；每条验收点的人读步骤从 `steps` 生成（单一真相）；录屏（webm）降级为可选：动作清单在 `steps/recording-<单号>.json`，驱动 `scripts/record_segments.mjs` |
| ⑥ auto rerun | **把验收点文档的步骤自动跑一遍**：solace（dry-run 闸门保留）/ loki 轮询 / 云控 API / Debug 重放；按步骤类型分层探活（云控断时 api/replay 记「网络欠账」继续跑其余）；结论与 notes/ 证据自动回写、重出 accept.md + guide | 直接可粘贴的两行：`cd <仓根>` 然后 `python3 scripts/autorun.py --dir issues/fms/<slug>/ui-accept`（可选参数 `--only 2,6` 只跑部分点、`--dry-run` 只解析不执行，都不带方括号）；步骤 schema 见文件头；ui/manual 类跳过并标记 |
| ⑦ 验收单 | `set` 结论 → `render` → `check` | `accept_report.py`；pass 必须有截图，没过的带说明 |
| ⑦ 沉淀 | 新机制写进 `reference.md`，跑通的操作固化成 steps / console_ops 方法 | 第二次还要用的进库，只此一次的留在会话里 |

## ② 一次确认（格式）

给用户的东西：判据结果一句话（哪个仓、哪个镜像含本单提交）；验收点表（页面 · 做什么 · 该看到什么）；报文清单（topic + 要点；没有就写「不需要发报文」）；两行说明——(a) 点头后开右侧内置浏览器，全程不再停，停在云控登录页时要用户登录一次（验证码 / MFA 用户自己过）；(b) 需要换账号的验收点（角色权限类）标「需换账号」，本次不自动验。
验收点从 `facts.md` 的单子正文拆；对称面要单独成条（防只做了单向）；拆不出、拿不准的问，不替用户定义需求。**每条验收点必须带 `howto`（编号步骤：在哪发 / 完整命令原文 / 去哪验证）**——导览是给手动验收的人照抄的，「去哪发、topic 是什么、发完去哪看」要写死在点里，不能指望读者猜（云控入口见 `reference.md`：Debug → Solace Message Log 可筛选 + 重放换车号）。需要整章入口说明的写 `<ui-accept>/manual.html`，make_guide 自动注入导览开头。点头后不再停，判不了的在验收单里标「待复核」。证据支持文本文件（notes/*.txt 日志留档），导览按代码块渲染。

### 开跑后禁问（判定表）

| 跑到一半遇到 | 怎么做 | **不要** |
|---|---|---|
| 目标车被别人的残留单/任务占着、routing 卡死、不可用 | **自动换一台合规车**继续跑，报告里记「原定 X 不可用（原因），改用 Y」 | 停下来问用户要不要清理 |
| 自动选车选不到合规车 | 报错退出，一次说清每台车排除原因 + 建议（等几分钟 / 手工指定） | 反复重试或降级去抢别人的车 |
| 某个验收点断言失败 | 记为 fail + 失败截图，**继续跑后面的点** | 中断整轮去问 |
| 验收点口径本身有歧义（工单两处矛盾） | 该点记 observed（只记录事实），报告里点名矛盾处 | 停下来等产品拍板 |
| 云控/登录态过期 | 重新登录一次；仍失败则报错退出 | 问用户 |

**判定原则**：能自己决定的（选车、重试、换车、标记）一律自己决定；只有「信息只有用户知道」才问，且必须在**开跑前**问完。

## 判定与证据

- 每条「过」背后必须有 `shots/` 里存在且非空的截图（`accept_report.py` 拦）。
- agent 初判、用户事后复核：验收单每条写明「agent 初判 X」；用户改结论就更新验收单。
- 页面没变化只做三层定位，归「没触达」：broker 订阅（场景仓 `fms-scene-tuas/deploy/solace/solace-config.json` 是权威）→ `solace_message_log`（fms-system 的 `SolaceMessageLogController`）→ handler 注册表（Loki `{namespace="fms"} |= "<trans_id>"`）。定位到为止，不修。

## 内置浏览器要点

- **先看 `reference.md`（云控知识库）再动手**：选点机制、投影方法、校验分工、实测坐标都在里面；canvas 一律走 `console_ops.pickBF()`（投影 + 微扫），不要人手猜像素。
- 再读 `built-in-browser` 技能；`goto` 后显式 `waitForLoadState(domcontentloaded)`；等**具体文本 / 元素**出现，不固定 sleep；读页面优先 DOM 快照，截图只在判定时拍。
- 录屏是内置浏览器独有的能力（M2）；单段 ≤90 秒、动作清单 DSL。

## 排查清单

| 现象 | 处置 |
|---|---|
| `本地没有这张单` | 先 `ones_issue_pull.py CPYF10-<单号>`；需求单 / 同号 DP 单带前缀；还不行从开发机 `ssh <host> cat .../issues/fms/<slug>/issue.md` 拷本地（正文有就够） |
| `闸门没过：…=pending` | `deploy_state.py --wait 20` 每分钟重核；超过半小时看 fabu-deploy 有没有写回 |
| `…被别的分支的构建覆盖` | 该服务跑的不是测试分支构建，本单效果经过它验不了；验收单写明，不绕 |
| 云控停在登录页 | 交还用户登录一次（验证码 / MFA 用户自己过），登录态此后常驻 |
| 撞同号单（如 277814 也是自动驾驶 DP 单） | 拉单带 `CPYF10-` 前缀 |
| `拒绝发送：这组参数还没有成功的 dry-run` | 先不带 `--send` 跑一遍（M3） |
| 页面元素点不动 / 找不到 | 重新快照，不盲试坐标；canvas 用先截图确认再点 |
| **A**：`locator.click: Timeout 30000ms` | 上一点残留的弹窗遮挡。执行器已自动 `dismissOverlays`；手工改用例时记得每点自己清浮层 |
| **A**：掉回登录页 / `vehicle-tree` 超时 | 登录态必须走 `launchPersistentContext`；`goto` 后要等"落定态"（可能是 `/login` 也可能是地图），不能只等 `vehicle-tree` |
| **A**：`没有合规可用车（保守降级）` | 正常保护，不是 bug。看它列出的每台车排除原因；等几分钟或 `--vehicle` 手工指定（需自己确认位姿非 0,0） |
| **A**：`跳过 IGVxxxx：有活跃告警 / 车端有在跑指令` | **正常**，自动换车机制在工作，不会中断问你。连续 3 台都不行才报错 |
| **A**：日志里大量 `DISPATCH` 单但 `jobInfo=None` | 测试环境的**僵尸单**，不影响选车（健康判据看 `jobInfo` 不看 DB 状态） |
| **A**：`造 TestSite 指令失败` | TestSite 只能在 ST 模式起，且首点距车 <5m、朝向差 <30°。执行器已按实时位置+朝向四方向重试 |
| **A**：充电返回 110103 | 车上有箱，不能充电。`ensureNoContainer` 先查，或换车 |
| **A**：`injectOtherJob` 造不出非 OV 指令 | 真机形态下 TestSite 需要车停稳在位；仿真车上不稳定。可改用 Solace 注入 asgn 报文（M3） |

## 边界

- M1 已在 277814 上全链跑通（2026-12-02）：判据 → 一次确认 → 内置浏览器演示 → 截图 → 验收单（7 过 / 1 没触达-权限项）。
- **A 路径（headless）已在 278087 上验证**（2026-12-09）：7 个验收点 2 次连跑均 6 过 / 1 仅记录 / 0 没过，112–116 秒，零焦点干扰。
- M2（录屏 / steps 回放录制）、M3（Solace 段跑真单）、M4（打成 ZCode 插件 + MCP 工具箱）没做；到点再做。
- `ui_steps.mjs` / `console_ops.mjs` 是 B 路径（内置浏览器）；默认用 A。
- 不回写 ONES、不改代码、不跑回归。

## ⚠️ 环境副作用红线（2026-12-09 实测教训）

**绝不在无位姿(0,0)的空壳仿真车（如 IGV7001/IGV7002）上派发位置相关任务。**
实测后果：OP 模式下派 MOVE_BUFFER → 锁不到 buffer → 触发 `FMS_BUFFER_SELECT_FAILED`(CRITICAL)。
该告警由 FMS 自己生成，**不走车端上报超时清理**（`VehicleAlarmServiceImpl:506` 显式 skip `alarmType=FMS`），
只能靠「成功锁到 buffer」恢复；空壳车永远走不到 → **永久残留，污染共享测试环境**，切 TN/OP、改 override 都清不掉。
`pick_vehicle.mjs` 已用 `needPosition` 硬过滤这类车；**手工指定 `--vehicle` 时也要自己确认该车位姿非 (0,0)**。

其他约束：
- 测试环境是**共享**的，没有车辆占用/预约机制。选车靠"近 1h 无他人操作"推断，撞车只能事后追溯；工具在全被占时**报错退出**而不是硬抢。
- 只用自己的操作（`operateUser == 自己`）和系统写入（`operateUser 为空`）都不算"他人占用"——否则上一轮自己的操作会把车全锁死（实际踩过）。
- 收尾必须复位：`teardown` 把车切回 `OP + override=false`，删掉临时 TestSite 模板。