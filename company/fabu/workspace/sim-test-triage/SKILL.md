---
name: sim-test-triage
description: Use when a PSA fms-server requirement or field issue reaches the verification stage and someone must decide which simulation test path fits before any test case is written — light cloud test with fms-simulate, an fms-e2e-platform YAML case, a world case (.scn on simulation_v2) or vehicle-side heavy simulation via sim-manager. Triggers include "这个需求怎么测", "要不要上仿真", "走轻仿真还是重仿真", "这条 issue 用哪种用例", or the issue-workflow moving from analyzed to verification.
---

# sim-test-triage（v0 预留版，2026-09-23）

## 一句话

先判「这次改动要谁做出反应」，再选路径；输出一段固定格式的**测试性质判定**，写进 `issues/<slug>/issue.md` 或 spec 的验证章节。本 skill 只判定、不执行；执行归 `issue-sim-verify`（fms-server）或 fms-platform MCP。

> 状态：v0。判定规则来自 `docs/simtest/` 的推演（总纲 §1.3 轻 / 重仿真对比），阈值和流程细节还没在真实需求上校准。文末「埋点」是留给学完体系后补的空位，遇到拿不准的判定就把案例记到那里。

## 四条路径（PSA Tuas 场景；Napier 不展开）

| 路径 | 假车是谁 | 港口 / TOS 是谁 | 用例形态 | 断言看什么 | 成本 | 适用 |
|---|---|---|---|---|---|---|
| **P1 单测** | 无 | 无 | JUnit 5 + Mockito | 方法返回 / 状态 | 分钟 | 每条改动的第一步，永远先做 |
| **P2 轻仿真云端** | fms-simulate（协议级假车：按路线走、到点上报，无规划无感知） | e2e 平台的 htms driver 发报文 | fms-e2e-platform YAML（`steps` + `jobFlow` / `teleport` / `restrictedArea`） | FMS 日志标记、派发字段（`JobFieldAssertion`）、装卸几何（`PhysicalAssertion`） | 分钟级，adhoc 立刻跑 | 改动在 FMS：派单、路线、状态机、报文字段、接口时序 |
| **P3 world 用例** | 仍是 fms-simulate（以 PLAYER 接进 world） | simulation_v2 world 扮演 TOS / ECS / 桥吊 / 船 | `.scn`（行为树），经 `submit_adhoc_case` 走 Runner B | world 行为树 Wait* / Check* / TUASCheck* 节点 | 十分钟级；`.scn` 生成靠本机脚本 | 需要港口设备状态变化、多步骤作业闭环、按现场报文时序复现；issue-sim-verify 默认走这里 |
| **P4 车端重仿真** | fabupilot 容器（真实车端软件：规划 / 控制 / 天线），由 sim-manager 申请；**不在场景仓的 19 服务栈里**，要用平台 `SIM_FLEET=external` 建一套无仿真车的环境再绑进来 | simulation_v2 world | `.scn`，车用 sim-manager `task_acquire_vehicles` 绑到该环境的 world-sim | world 行为树 + 车端日志（sim-manager `diagnose_vehicle` / `log_search`） | 小时级；机器资源紧 | 改动影响或依赖车端决策：避障、**车端自主**变道、绕行、倒车进位精度、planning BLOCK 这类车端原因（FMS 用 RouteNotify 换路线不算，那是沿路线走） |

不在范围：真车 / 现场验收。

## 判定问题（按顺序答，第一个命中的就是最低够用路径；往上加不往下减）

0. **改动落在哪个仓已经确定了吗？** 没确定（"可能是 FMS 目标点偏了，也可能是车端参数"）→ 还没到验证阶段，先切分假设再回来：用 fms-platform MCP `hdmap_query kind=target` 对照 FMS 下发的目标点与地图停车点、用 P1 单测打 FMS 侧逻辑；切分不出来才按 P4 起判，并把案例记进埋点。
1. **改动落在哪个仓？** fms-server → 从 P2 起判；simulation_v2 的天线助手 / TOS 模拟 → P3；fabupilot（planning / control / antenna）→ P4。
2. **验证时车需要做什么？** 只要「沿 FMS 下发的路线走（含 FMS 用 RouteNotify 换路线）、到点上报、锁车握手」→ P2 够；要与桥吊 / 场桥 / 船 / 锁站的**运行状态**互动 → P3；要车**自己决策**（遇障、让行、选道、倒车对位）→ P4。
3. **决定车行为的信息从哪来？** 在 TOS→FMS 的报文字段里（job_json、dock_posn、cntr_size…）→ P2，YAML 的 `jobFlow.params` 能直接给；在设备**运行时状态**里（吊具当前位置、船头船尾、可用贝实时变化）→ P3，要 world 扮演设备去改状态。
4. **触发缺陷所需的输入时序能否用固定序列表达？** 能（报文 A → 等标记 → 报文 B）→ P2，YAML `flows` 就是固定序列；要按条件分支、按秒级间隔、或与车位置联动才触发 → P3，`.scn` 行为树能编排。注意区分：现场日志里 FMS **输出**的时序（如 1 秒内连发两条 RouteNotify）是断言对象，不是触发条件。
5. **断言要看谁的日志？** FMS 容器（fms-jobflow / fms-system）→ P2；world 的行为树结论 → P3；车端 planning / control 日志 → P4。
6. **是否涉及地图边界？**（箱区首末贝、车道尽头、路口旁、buffer 点）→ 不改变路径，但用例设计前先问地图：今天用 fms-platform MCP `hdmap_query`（bays / heading / target），目标接 go_hdmap_service 的 `hdmap-sim`（`yard_bays` / `describe_lane` / `resolve_target_point`）。只构造边界值，不枚举。

判不出来时取**更重**的路径，并把案例记进埋点。

## 环境事实（影响用例设计，来自 fms-scene-tuas，见 docs/simtest/20260923-00-framework.md §1.1.1）

- 一套环境 = 19 个服务；容器名 `<服务>-<环境名>`；FMS 镜像随版本通道（stable / v1.1 / v1.2 / v1.3）换，仿真侧镜像不联动。
- **默认只起 4 台 IGV**（闲置车挡路会让用例超时）：多车用例先查 `sim_vehicles`，不够用 `sim_spawn_vehicle`。
- world-sim 是 simulation_v2 的 **tuas 段（antenna 路线）**：`.scn` 里桥吊 / 龙门吊指令经 Solace 直连，Napier 的 ecn4 节点在这里没用。
- 地图服务是 `psa/fms-hdmap`（Python 版，地图烧在镜像内），只有 gRPC；今天问地图只能走平台 `hdmap_query`。
- world 用例全链路（实测 COMPLETE）：teleport → `TUASAsgnJobAction` → Solace `AHT_ASGN_NEW_JOB` → jobflow 建单 → routing 规划 → fms-simulate 行驶 → 状态回流 world；integration_test 的 tuas 语料 1863/1870 走这条环——P3 用例优先从这批里改，不从零写。

## fms-simulate 能做 / 不能做（P2 / P3 的能力边界，来自 docs/simtest/recon/20260923-fms-simulate.md）

| 能 | 不能 |
|---|---|
| 收 `RouteNotify` 后按 `route_id` / `route_cut_time` 判断路线变更并切换（7 步工作流第 3 步） | 无规划、无感知：不会避障、不会因场桥腿过近而 BLOCK |
| 到点发 `VEHICLE_REACHED_TARGET` / `VEHICLE_LOCKED`；锁站、堆高机、桥吊握手自服务 | 无告警 / 电源 / 底盘模型：告警快照恒空，RESET 类命令只应答 |
| 以 PLAYER 接入 world，位置同步回 world（P3 用它） | 不会自主变道（`.env` 的 lane change 只是执行 FMS 给的短变道） |
| e2e 平台 `PhysicalAssertion` 能断「装卸那一刻车相对目标贝位 / 桥吊」的几何（`target: TargetRef`），即能断到贝位 | 交通灯不支持 |

## 输出格式（照抄进 issue.md / spec）

```markdown
## 测试性质判定（sim-test-triage v0）
- 路径：P2 轻仿真云端（+ P1 单测）
- 依据：改动在 fms-jobflow 的 call_in handler；车只需到点上报；断言看 fms-jobflow 日志的 TASK_ARVBUFF / dock_position 字段
- 环境：fms-platform `list_environments` 选 ready 的（smoke1）；版本 = 修复前镜像先红
- 用例形态：YAML，复制 scenarios/job.cycle.di-40.yaml，改 jobFlow.params
- 地图边界：W201 用 hdmap_query kind=bays 取最小 / 最大贝各一条
- 断言口径：修复前必须红（哪个标记 / 字段）；修复后绿；对照用例（不该受影响的邻近形态）绿
- 不走其他路径的理由：不涉及设备运行状态（吊具位置来自报文字段）、不依赖车端决策
```

## 与现有 skill / 工具的关系

- fms-server `issue-workflow`：本判定应在 `phase: analyzed` 之后、`issue-sim-verify` 之前产出；`issue-sim-verify` 目前默认 P3，判定为 P2 时可以只提 YAML adhoc 用例，不写 `.scn`。
- fms-platform MCP：P2 / P3 全程可用 `validate_scenario` → `submit_adhoc_case` → `trigger_run` → `get_run`；P3 卡住用 `world_state` + `fail_current_case`。
- sim-manager MCP：只有 P4 用（`task_acquire_vehicles` / `vehicle_update` / `diagnose_vehicle`）；车名要从 FMS 的 `IGV7067` 映射到 sim-manager 的实例名 `tuasigv7067_test`。

## 埋点（学完体系后补；每次拿不准的判定把案例追加到这里）

- [ ] P2 与 P3 的分界是否真的在「设备状态互动」？找 3 条已跑过的 e2e 用例（YAML 与 world 各一半）反推。
- [ ] P4 的真实成本：`SIM_FLEET=external` 建环境 + sim-manager 申请一辆 fabupilot 车绑到 world-sim 再跑完一条用例要多久、谁有权限、`mode: full` 在 e2e 平台上是否已能自动走通。
- [ ] `.scn` 生成从本机脚本（`gen_<编号>_scn.py`）改成可移植方式（平台 REST / MCP 或模板库）之后，P3 的成本列要改。
- [ ] 地图 MCP 接上后，判定问题 5 改为直接调 `hdmap-sim`。
- [ ] 双箱用例的断言口径：`PhysicalAssertion` 按箱号（`cntr`）各断一次还是两个贝位同时断；首末贝各一条是否够覆盖「首末贝都正确」。
- [ ] Q0 的「切分假设」是否该独立成一步（例如放进 issue-analysis 的待办）而不是塞在本 skill。
- [ ] 案例记录（2026-09-23 试跑，三条都能判但各有一处靠假设）：
  - A｜ONES 276900 换路线后仍走旧路，FMS 1 秒内连发两条 RouteNotify｜判 P2（改前误判 P3，因旧 Q3 没区分输入 / 输出时序）｜待核：触发它的输入序列是否固定
  - B｜双箱卸船按吊具 Centre/Left/Right 定 W201 停靠位｜P2 或 P3 取决于吊具位置是报文字段还是桥吊运行态（新增 Q3 就是为它）｜待核：HTMS 报文里有没有吊具位置字段
  - C｜W207 倒车进位离场桥腿过近 planning BLOCK，原因未定｜Q0 先切分：hdmap_query 对照目标点差 0.5 m 与否；切不开才 P4｜待核：world 里场桥腿是否作为障碍物存在
