# Changelog

## 2026-12-08 (v1.1.0)

- 补齐日常通用 VibeCoding 4 大心法闭环（先对齐目标 → 敢提狠要求 → 少给步骤多给目标 → 拿证据验收），顶层 Skill 由 13 个扩充至 16 个：
  - 新增 `in-your-own-words`（复述目标与真问题，模糊即反追问衔接 `grill-me`）；
  - 新增 `reframe`（词穷升维：问题辨析 → 8–12 个专家术语 + 邻域类比与失效边界 → 重写需求）；
  - 新增 `figure-it-out`（目标驱动自主闭环：可证伪完成判据 → 改前基线 → 假设循环 → TSV 审计留痕，叠加禁止自动提交红线）；
  - 新增 `wuan-mode/references/vibecoding-playbook.md`（浓缩 4 大心法、`Put in / Leave out` 提问法则与「改动类型 ↔ 证据产物」速查表）并更新 `wuan-mode/SKILL.md`、`pstack/README.md` 与根 `README.md`；
  - 新增零公司耦合、零依赖跨机一键同步脚本 `pstack/scripts/install_pstack.py`（支持自动探测本机 Agent、`--dry-run` / `--audit` / `--agents` / `--create-missing` / `--copy` / `--uninstall`），并在 `pstack/README.md` 补充换电脑/新企业初始化命令与给 Agent 的一键引导 Prompt。

## 2026-12-08 (v1.0.0)

- 基于上游 `cursor/plugins/pstack`（`v0.15.51` / `ecaecf2`，MIT）完成多 Agent 精选改造与全中文权威源沉淀：
  - 新增个人总控入口 `wuan-mode`（内含「4 步棘轮」按风险分档触发规则、`worker.md`、`references/principles.md` 24 条原子原则、`references/multi-agent-adapter.md` 6-Agent 适配层及 10 个核心适配剧本）；
  - 新增 12 个精选独立 Skill：`sharpen`、`why`、`architect`、`blast-radius`、`interrogate`、`correct`、`no-prose`、`create-verification-skill`、`maintain-verification-skill`、`ketchup`、`benchmark-checklist`、`show-me-your-work`（含 `scripts/log.sh`）；
  - 叠加全局最高优先级安全覆写（禁止自动 commit/push/merge、保留先对齐再发散、保护冻结边界与坑位注释）；
  - 剔除 Cursor 专属自动化（`benny`、`make-bot-ui`、`bugbot`）、未安装外部插件依赖（`cursor-team-kit`）及缺本机运行时的重脚本（`statechart`、`watch-pr`）。
