# headless 执行内核 —— fms-ui-accept 的默认执行路径

> 归属：`<工作区权威源>/.agents/skills/fms-ui-accept/scripts/headless/`（2026-12-09 收编进 skill，2026-12-09 迁入工作区权威源）
> 各 Agent 目录（`~/.dsh/skills`、`~/.claude/skills` …）都是指向权威源的软链
> 上层流程见 `../../SKILL.md`，云控机制/接口见 `../../reference.md`

用**独立 headless Chrome**（不碰用户的 Chrome、不抢焦点）跑完「造场景 → 断言 UI → 后端取证 → 出验收单」。

## 为什么换掉 v1

v1 用用户的真 Chrome + 真实坐标点击，两个硬伤：
1. **抢键盘焦点**：Chrome 窗口被激活，用户正在打字的内容会跑进云控输入框（用户 2026-12-09 明确反馈）。
2. **慢**：每个动作一次工具往返，且踩坑（标签争夺、卡片被关闭、虚拟滚动下拉）反复重试。278087 单次耗时 151 分钟。

实测：278087 的 7 个验收点 **106–116 秒**，连跑 3 次结果一致（6 过 / 1 仅记录 / 0 没过），全程无窗口、零干扰。

## 用法

```bash
cd <skill 根>/scripts/headless        # 软链目录或权威源都可以
D=<控制台仓>/issues/fms/<slug>/ui-accept

node run_case.mjs cases/278087.yaml --dir $D              # 全量
node run_case.mjs cases/278087.yaml --dir $D --points P1,P3  # 只跑指定点
node run_case.mjs cases/278087.yaml --dir $D --vehicle IGV3013  # 指定车（需自己确认位姿非0,0）
node run_case.mjs cases/278087.yaml --dir $D --headed     # 有头调试（会开窗口）
```

首次要装依赖：`npm i`（playwright-core + js-yaml）。

产物：`$D/accept.json`（接 accept_report.py）+ `$D/shots/*.png` + `$D/result.json`。
没给 `--dir` 时落到 `cases/../out/<单号>/`。

## 架构

| 层 | 职责 | 文件 |
|---|---|---|
| API | 造场景 / 取证（切模式、开关 override、发充电、查任务、查报文、查 UserActivity） | `api.mjs` |
| UI | headless 登录、开操作卡、读 disabled、拿 tooltip、点菜单、选桩、看板筛选 | `lib.mjs` |
| 选车 | 在线车 + 位姿 + 告警 + 占用综合打分，保守降级 | `pick_vehicle.mjs` |
| 执行 | 用例 YAML → 逐点 setup/ui/verify → 验收单 | `run_case.mjs` |

## 选车规则（保守）

硬条件（全满足才用）：车端心跳 10s 内在线 · 无活跃 TestSite/LiveOperation · alertState=OK · status=INITIALIZED · 近 1h 无**他人**操作。
- `operateUser` 为空（系统写入）和自己（自己的验收操作）**不算占用**，否则上一轮自己的操作会把车全锁死——这个坑实际踩到过。
- `needPosition=true`（要造打点/TestSite/充电等位置任务）时，必须位姿非 (0,0)。
- **没有任何合规候选 → 直接报错退出，不抢别人的车。**

## 踩过的坑（都已在代码里处理）

1. **登录态必须 `launchPersistentContext`**：`browser.newContext()` 是临时的，第二次跑就掉登录页。
2. **`goto` 后要等「落定态」**：可能是 `/login` 也可能是地图，只等 `vehicle-tree` 会超时。
3. **操作卡是 antd Dropdown，点菜单项会触发 onClose 把卡关掉**：截图要在点之前；下一个点必须先 `dismissOverlays`。
4. **上一点的 Warning 弹窗会遮挡下一点的所有点击**：症状是 `locator.click: Timeout 30000ms`。必须在每个点开始前清浮层。
5. **P6 会跳到 UserActivity 页**：后续点要先 `ensureOnMap` 回地图。
6. **车辆树默认只显示 Powered On**：搜不到车时先勾 All。
7. **TestSite 只能在 ST 模式起**，且首点距车 <5m、朝向差 <30°；错误信息「位置/朝向都不匹配」实际可能是模式不对。
8. **车上有箱时充电被 110103 拒**：`ensureNoContainer` 先查。

## ⚠️ 环境副作用红线（2026-12-09 实测教训）

**绝不要在无位姿(0,0)的空壳仿真车（如 IGV7001/IGV7002）上派发位置相关任务。**

实测后果：OP 模式下派 MOVE_BUFFER → 锁不到 buffer → 触发 `FMS_BUFFER_SELECT_FAILED`(CRITICAL)。
该告警由 FMS 自己生成，**不走车端上报超时清理**（`VehicleAlarmServiceImpl:506` 显式跳过 `alarmType=FMS`），
只能靠「成功锁到 buffer」恢复；空壳车永远走不到 → **告警永久残留，污染共享测试环境**。
本次已误伤 IGV7001/IGV7002 各一条，切 TN/OP、改 override 都无法清除。
代码已在 `pick_vehicle.mjs` 用 `needPosition` 硬过滤掉这类车。

## 验收点语义

- `pass`：断言通过，有截图
- `fail`：断言失败，带错误信息 + 失败截图
- `observed`：**只记录事实、口径待产品拍板**的点（如"TN→ST 后 override 是否复位"）。不算过，避免把"记录到了"误读成"行为正确"。