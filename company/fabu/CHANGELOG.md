# company/fabu 迭代记录

## 2026-12-07 · 初次全量备份（双层权威源收敛版）

- 按双层权威源收敛方案创建 `company/fabu/` 备份目录，备份全部 17 个自建 Skill 源数据（零缓存、零明文凭据）：
  - `personal/`（12 个，来自 `~/.agents/skills/`）：`adapting-vpn-subscription`、`baoxiao`、`browser-ops`、`cad-stop-census`、`firecrawl`、`grill-me`、`novel-starmap`、`orchestrating-work`、`pull-all-repos`、`reporting-goal-progress`、`subagent-naming`、`vibehub`
  - `workspace/`（5 个，来自 `/Users/wa/fabu/code/.agents/skills/`）：`diag-pipeline-handoff`、`e2e-sim-repro`、`monthly-okr`、`psa-pipeline-context`、`weekly-report`
- 同步备份配套工具 `sync-skills.py` 与工作站迁移清单 `MIGRATION.md`
- 补充 `README.md`（目录说明、新工作站一键还原步骤与增量回灌命令）
