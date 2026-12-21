# 本机 Skill 权威源布局与工作站迁移清单

> **Windows 新机迁移速查**（v2.4.0 起单套代码全平台通用，完整说明见仓根 README「Windows 新机 3 步上手」）：
> 命令把 `python3` 换成 `python`、路径分隔符用 `\`，其余流程与 Mac 完全一致；
> 无管理员权限/开发者模式也能跑（引擎自动降级 junction）；Python 任意 3.10+ 纯标准库即可；
> 遇到 `git push` HTTP2 断连用 `git -c http.version=HTTP/1.1 -c http.postBuffer=524288000 push` 绕过。

## 一、双层权威源（仅需维护与迁移这两处）

1. **个人通用 Skill 权威源**：`~/.agents/skills/`
   - 存放所有个人跨项目通用 Skill（如 `browser-ops`、`firecrawl`、`grill-me`、`pull-all-repos`、`subagent-naming`、`novel-starmap`、`orchestrating-work`、`reporting-goal-progress`、`vibehub`、`adapting-vpn-subscription`、`baoxiao`、`cad-stop-census`）。
   - 建议初始化或备份到个人私有仓库/网盘。
2. **公司/PSA 工作区 Skill 权威源**：`/Users/wa/fabu/code/.agents/skills/`
   - 存放与 PSA/FMS 业务与 ONES 强绑定的工作区 Skill（`weekly-report`、`monthly-okr`、`psa-pipeline-context`、`e2e-sim-repro`、`diag-pipeline-handoff`）。
   - 随公司代码工作区 `/Users/wa/fabu/code` 一起迁移。
3. **外部托管源（新机重装/拉仓自动生成，无需手动拷贝）**：
   - `~/.agents/superpowers/skills`（`git clone` 即可）
   - `~/.claude/skills/synced/`、`~/.codex/skills/.system/`（客户端安装后自动同步）

## 二、日常新增 Skill 规范

1. 个人通用 Skill → 放实体目录到 `~/.agents/skills/<name>/`
2. 公司工作区 Skill → 放实体目录到 `/Users/wa/fabu/code/.agents/skills/<name>/`
3. 运行一键同步脚本，自动铺平至本机所有 Agent（`claude`、`codex`、`cursor`、`gemini`、`dsh`、`zcode`、`cc-switch`、`magpie`、`code/.claude`）：
   ```bash
   python3 ~/.agents/sync-skills.py
   ```
4. 只读体检与覆盖率核查：
   ```bash
   python3 ~/.agents/sync-skills.py --audit
   ```

## 三、换新工作站两步迁移步骤

1. 恢复两处目录与同步脚本：
   - 拷贝 `~/.agents/skills/`、`~/.agents/sync-skills.py`（以及按需克隆 `~/.agents/superpowers`）
   - 恢复工作区 `/Users/wa/fabu/code/.agents/skills/`
   - 如需 ONES Wiki 读写（`weekly-report` / `monthly-okr`），按需在新机重新执行 `setup-auth` 生成 `~/.config/ones-wiki-okr/auth.json`（0600，不建议明文打包）
2. 执行一键同步：
   ```bash
   python3 ~/.agents/sync-skills.py
   python3 ~/.agents/sync-skills.py --audit
   ```
