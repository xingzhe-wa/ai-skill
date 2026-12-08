# Changelog

## 2026-12-08 (v1.0.0)

- 基于上游 `cursor/plugins/pstack`（`v0.15.51` / `ecaecf2`，MIT）完成多 Agent 精选改造与全中文权威源沉淀：
  - 新增个人总控入口 `wuan-mode`（内含「4 步棘轮」按风险分档触发规则、`worker.md`、`references/principles.md` 24 条原子原则、`references/multi-agent-adapter.md` 6-Agent 适配层及 10 个核心适配剧本）；
  - 新增 12 个精选独立 Skill：`sharpen`、`why`、`architect`、`blast-radius`、`interrogate`、`correct`、`no-prose`、`create-verification-skill`、`maintain-verification-skill`、`ketchup`、`benchmark-checklist`、`show-me-your-work`（含 `scripts/log.sh`）；
  - 叠加全局最高优先级安全覆写（禁止自动 commit/push/merge、保留先对齐再发散、保护冻结边界与坑位注释）；
  - 剔除 Cursor 专属自动化（`benny`、`make-bot-ui`、`bugbot`）、未安装外部插件依赖（`cursor-team-kit`）及缺本机运行时的重脚本（`statechart`、`watch-pr`）。
