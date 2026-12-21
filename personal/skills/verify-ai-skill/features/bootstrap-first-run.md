# bootstrap 首启自举

## 子功能范围（Sub-features）
- 按声明式清单拉取外部上游（shallow/sparse clone）并做 Fail-Closed 白名单校验
- 扫描本仓本地源（pstack/personal）+ 可选公司 Profile 层
- 把全部有效 Skill 以链接形态铺到本机全部已装 Agent 目录
- 落盘本机安装回执 `.ai-skill-install.json`（供 self-update 复现参数）

## 用户视角到达路径（How to get to it）
- 入口：`python3 scripts/ai_skill.py bootstrap`（Mac）/ `python scripts\ai_skill.py bootstrap`（Windows）
- 前置条件：无（纯标准库；联网拉外部源，离线时优雅降级保留本地层）
- 真实首启参照：2026-12-21 Windows 机从空 `~/.agents` 一键长出 6 Agent × 57 链接

## 驱动与实证断言（Driving & Proof）
1. 驱动：T1 隔离沙箱内 `bootstrap`（unittest 自动执行，禁止对手跑真实 `~`）
2. 断言：退出码 0；沙箱 `.dsh/skills/{wuan-mode,ask-wuan,bro,vibehub,grilling,tdd,brainstorming}/SKILL.md` 全可读；白名单外 `noise-skill` 不存在；回执落盘；audit 退出码 0
3. 链接形态按平台矩阵断言：Mac `is_symlink()` / Windows reparse（R1–R4 防线；R2 保证中文输出不炸 GBK 管道；R3 保证 HOME-only 沙箱可解析）
4. 证据保存：`<repo>/.verify-evidence/<ts>/unittest.txt`（T1 段）

## 已知前置与踩坑（Gotchas）
- 外部源拉取失败不阻断 bootstrap（降级保留本地层），audit 会标 `state=missing`——这不是缺陷，联网重跑即可
- **严禁用真实 `~/.agents` 验收首启**；沙箱回执与真实回执同名，混跑会把测试产物写进真实 Agent 目录
