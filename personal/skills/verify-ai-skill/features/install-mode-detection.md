# install-mode 安装模式判定

## 子功能范围（Sub-features）
- `global`：target_home 就是本机真实 HOME（独占机）
- `workspace-isolated`：共享账号机的个人工作区（`<home>/users/<name>/workspace` 或显式 `--mode`）
- 判定结果写入回执，self-update 按它决定写到全局 HOME 还是个人工作区

## 用户视角到达路径（How to get to it）
- 入口：bootstrap 输出 `[RECEIPT]` 行；回执 JSON 的 `mode` 字段；audit 的 `mode=` 行
- 前置条件：无（支持根路径依赖倒置：`system_home=Path(...), shared_account=False` 时为纯函数，不受宿主磁盘 `~/users` 状态污染）

## 驱动与实证断言（Driving & Proof）
1. 驱动：T6（workspace 隔离回执）+ T10（纯函数探针）；Doctor R5 会自动用注入参数复跑下表断言
2. 核心等价断言（R5 红线）：在 `system_home=Path("/Users/<user>")`, `shared_account=False` 注入下，`_infer_install_mode` 对下列逻辑路径的期望输出——
   | 逻辑路径示例 | 期望 |
   |---|---|
   | `/Users/<user>`、`/Users/<user>/proj` | global |
   | `/Users/<user>/workspace`、`/Users/<user>/work/workspace` | workspace-isolated |
   | `/home/<user>` | global |
   | 任何含 `users`（小写）组件的路径 | workspace-isolated |
   `Users`（大写，macOS/Windows 系统用户根）与 `users`（小写，共享账号特征）**靠大小写区分**——规则 R5 禁止在判定体内引入 `.lower()` / `.casefold()`，2026-12-21 曾因 lowercase 改造把 `/Users/<user>/proj` 全部误判为隔离模式（对抗审查实证后回退）
3. 证据保存：`<repo>/.verify-evidence/<ts>/unittest.txt`（T6/T10 段）+ doctor R5 行

## 已知前置与踩坑（Gotchas）
- Windows 的 `<Drive>:\Users\<user>` 在**大小写敏感比较下本就正确**（`Users` ≠ `users`），不要以"Windows 路径不区分大小写"为由再尝试 lowercase——那会同时破坏 Mac
- 共享账号特征检测 `AI_SKILL_SHARED_ACCOUNT=1` 或宿主机实际存在 `$USER_HOME/users` 目录均会触发 `shared_account=True`；未注入参数直接调 `_infer_install_mode` 时会读取宿主环境，探针必须显式传入 `system_home` 与 `shared_account`
