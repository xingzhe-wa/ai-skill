# fail-closed 白名单校验

## 子功能范围（Sub-features）
- manifest 声明 allowlist 的上游（mattpocock 10 项）：逐项校验存在且 SKILL.md frontmatter 合法
- 校验失败 → 拒绝向 Agent 铺设任何软链（本次 update 整体失败）并输出回滚命令
- 仅含按 allowlist 收编的外部上游（如 `mattpocock` 10 项）；若后续新增无 allowlist 上游（如单测 mock 的 `superpowers`），则走全量扫描且 0 技能报错
- lockfile 记录 SHA 与更新时间，audit 超 14 天提示拉新

## 用户视角到达路径（How to get to it）
- 入口：`python3 scripts/ai_skill.py update`
- 前置条件：已 bootstrap（有 lockfile 与缓存仓）

## 驱动与实证断言（Driving & Proof）
1. 驱动：T4 —— mock 远端删除白名单项 `productivity/grilling` 并 push，随后 `update`
2. 断言：`update` 退出码非 0；stderr 含 `FAIL-CLOSED` 与 `reset --hard` 回滚提示；**既有其他软链原样完好**（`ask-wuan`/`tdd` 仍可读）
3. 正向断言（T3）：远端推新后 `update` 拉新、lockfile SHA 前进、沙箱内 SKILL.md 内容更新到 v2
4. 证据保存：`<repo>/.verify-evidence/<ts>/unittest.txt`（T3/T4 段）

## 已知前置与踩坑（Gotchas）
- 校验失败时**禁止**手动 `git reset` 缓存仓后直接重跑——先读 stderr 的回滚命令，按提示操作
- 白名单路径是 `skills/<分类>/<名>` 两级结构；上游重组目录（改分类名）会被判缺件，这是设计行为（Fail-Closed），修法是改 manifest 白名单并走一次人工确认，不是放宽校验
