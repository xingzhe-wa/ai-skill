# self-update 回执驱动自更新

## 子功能范围（Sub-features）
- 回执发现链：显式 `--receipt` → cwd 逐级向上（遇 `AI_SKILL_CEILING_DIRS` 天花板或 `$VOLUME_ANCHOR` 即止）→ env_home 回落 → 共享账号无回执时 Fail-Closed 熔断
- 自身 git pull（脏仓跳过保护）+ HEAD 变化时 `os.execv` 重入新版引擎
- 按回执锁定的参数（mode/profile/agents/禁用项/prune）完整复现同步 + 收尾 audit

## 用户视角到达路径（How to get to it）
- 入口：`python3 scripts/ai_skill.py self-update`（或 Agent 会话内 `/update-skills`）
- 前置条件：本机存在回执（bootstrap 产物）

## 驱动与实证断言（Driving & Proof）
1. 驱动：T6（共享账号 workspace 隔离双回执）+ T7（远端推新 → 单次 self-update 自动 pull + re-exec 一次铺到位）+ T8（脏仓跳过自身 pull 保改动）+ T9（共享账号无回执熔断零写入）+ T10（天花板防劫持 + 跨卷/独立根拓扑）
2. 断言：T7 输出含 `[RE-EXEC]` 与新版引擎标记、noise-skill 铺到位；T8 本地 WIP 原文保留；T9 stderr 含 `FAIL-CLOSED`/`共享账号` 且共享目录零污染；T10 沙箱外存在真实回执时仍阻断穿透并 `FAIL-CLOSED`
3. 回执劫持防线（R7 R8）：`AI_SKILL_CEILING_DIRS` 必须把沙箱向上遍历封死在临时目录根，即使 Windows `%TEMP%` 位于 `%USERPROFILE%` 子树也能全平台必跑 T9/T10，不依赖 `skipTest`
4. 证据保存：`<repo>/.verify-evidence/<ts>/unittest.txt`（T6–T10 段）

## 已知前置与踩坑（Gotchas）
- 回执查找链默认**直到 `$VOLUME_ANCHOR`（`/` 或盘符根）**：任何祖先层出现 `.agents/.ai-skill-install.json` 都会被优先采纳——仓库内/上层严禁放该文件（R7 的由来），隔离测试/沙箱必须配置 `AI_SKILL_CEILING_DIRS` 天花板（R8 的由来）
- T7 的 re-exec 在 Windows 上同样可用（`sys.executable` 换自身路径，无 fork 依赖），沙箱测试已覆盖
- 脏仓（有未提交改动）时 self-update 只跳过自身 pull，外部源照常更新——这是设计行为，不是缺陷
