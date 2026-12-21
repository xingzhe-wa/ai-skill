# install-mode 安装模式判定

## 子功能范围（Sub-features）
- `global`：target_home 就是本机真实 HOME（独占机）
- `workspace-isolated`：共享账号机的个人工作区（`<home>/users/<name>/workspace` 或显式 `--mode`）
- 判定结果写入回执，self-update 按它决定写到全局 HOME 还是个人工作区

## 用户视角到达路径（How to get to it）
- 入口：bootstrap 输出 `[RECEIPT]` 行；回执 JSON 的 `mode` 字段；audit 的 `mode=` 行
- 前置条件：无（纯函数，可用探针直接调用 `_infer_install_mode`）

## 驱动与实证断言（Driving & Proof）
1. 驱动：T6 —— 同一 HOME 树内分别以 workspace 与共享根为 HOME 各 bootstrap 一次，断言回执 `mode` 分别为 `workspace-isolated` / 隔离不污染共享目录
2. 核心等价断言（R5 红线）：`_infer_install_mode` 对下列输入的期望输出——
   | 输入路径 | 期望 |
   |---|---|
   | `/Users/wa`、`/Users/wa/proj` | global |
   | `/Users/wa/workspace`、`/Users/wa/work/workspace` | workspace-isolated |
   | `/home/wa` | global |
   | 任何含 `users`（小写）组件的路径 | workspace-isolated |
   `Users`（大写，macOS 系统根）与 `users`（小写，共享账号特征）**靠大小写区分**——规则 R5 禁止在判定体内引入 `.lower()`，2026-12-21 曾因 lowercase 改造把 `/Users/wa/proj` 全部误判为隔离模式（对抗审查实证后回退）
3. 证据保存：`<repo>/.verify-evidence/<ts>/unittest.txt`（T6 段）+ doctor R5 行

## 已知前置与踩坑（Gotchas）
- Windows 的 `C:\Users\Mr-Wa` 在**大小写敏感比较下本就正确**（`Users` ≠ `users`），不要以"Windows 路径不区分大小写"为由再尝试 lowercase——那会同时破坏 Mac
- 共享账号特征检测 `AI_SKILL_SHARED_ACCOUNT=1` 环境变量可强制隔离模式，仅测试与特殊环境使用
