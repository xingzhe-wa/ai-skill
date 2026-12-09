# company/fabu 迭代记录

## 2026-12-07 · 初次全量备份（双层权威源收敛版）

- 按双层权威源收敛方案创建 `company/fabu/` 备份目录，备份全部 17 个自建 Skill 源数据（零缓存、零明文凭据）：
  - `personal/`（12 个，来自 `~/.agents/skills/`）：`adapting-vpn-subscription`、`baoxiao`、`browser-ops`、`cad-stop-census`、`firecrawl`、`grill-me`、`novel-starmap`、`orchestrating-work`、`pull-all-repos`、`reporting-goal-progress`、`subagent-naming`、`vibehub`
  - `workspace/`（5 个，来自 `/Users/wa/fabu/code/.agents/skills/`）：`diag-pipeline-handoff`、`e2e-sim-repro`、`monthly-okr`、`psa-pipeline-context`、`weekly-report`
- 同步备份配套工具 `sync-skills.py` 与工作站迁移清单 `MIGRATION.md`
- 补充 `README.md`（目录说明、新工作站一键还原步骤与增量回灌命令）

## 2026-12-09 · fms-ui-accept 收编进工作区权威源

- `fms-ui-accept`（FMS 测试环境一键 UI 验收）从**项目仓** `fms/ones-issue-analysis/.claude/skills/` 迁入**工作区权威源** `/Users/wa/fabu/code/.agents/skills/`：
  - 原位置是真实目录且未被 git 跟踪（项目仓里的孤立副本，无法跨工作站迁移，也没纳入任何备份）
  - 迁入后由 `sync-skills.py` 统一铺软链到全部 10 个 Agent 目录，实体只存一份
  - 备份入 `workspace/fms-ui-accept`（25 个源文件，排除 `node_modules` 等可重装物）
- 内容要点：headless 执行内核（独立 Chrome，不抢键盘焦点）+ YAML 用例 + 自动选车 + DOM 断言 + 后端取证；实测 7 个验收点约 2 分钟，v1 内置浏览器路径保留为备用。
- 同时把文档里写死的 `~/.dsh/skills/...` 路径改为相对写法，保证迁移到新工作站后仍成立。

## 2026-12-09 · jumpserver-cli 纳入个人通用权威源

- 新增个人通用 Skill `jumpserver-cli`（原位 `~/.agents/skills/jumpserver-cli/`，同步备份至 `company/fabu/personal/jumpserver-cli/`），替代慢速浏览器 Web Terminal 与临时 `jumpserver-koko`。
- 覆盖能力：对接 `psa-mcp-archive` `/mcp/jumpserver-ro`（支持 `koko_menu`、`direct_ssh`、`jump_ssh` 三种网关模式与长连接会话池复用，兼容 `/mcp/koko-ro`）、无 Hub 时 PTY 控制端回退要点与 `dev2:/psa` 现场归档速查，严格零明文凭据。
