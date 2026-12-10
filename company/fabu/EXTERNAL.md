# EXTERNAL.md — 第三方 Skill 来源登记（不入库，按需安装）

本文件记录**非本机自建**的 Skill 来源与安装方式。这些 Skill **不备份进本仓**：它们是第三方作品，有自己的 license、版本与更新节奏，收编进本仓会带来授权与更新冲突。

新工作站还原时，Agent 读到本文件即可按「安装方式」一栏重建这些 Skill。

## 判定标准

| 类型 | 是否入仓 | 判定依据 |
|---|---|---|
| 自建（个人通用 / 项目独有） | ✅ 入 `personal/`、`workspace/` | 无 license 字段、无 metadata.version、无上游 remote |
| 第三方 | ❌ 仅登记本文件 | 有 `license:` 字段 / `metadata.version` / 独立上游仓库 / README 带官方安装说明 |

---

## 一、已安装（本机在用）

### superpowers（14 个 Skill）

- **来源**：`https://github.com/obra/superpowers.git`
- **当前版本**：v6.3.0（commit `b36e082`）
- **本地位置**：`~/.agents/superpowers/`（独立 git clone）
- **覆盖 Skill**：`brainstorming`、`dispatching-parallel-agents`、`executing-plans`、`finishing-a-development-branch`、`receiving-code-review`、`requesting-code-review`、`subagent-driven-development`、`systematic-debugging`、`test-driven-development`、`using-git-worktrees`、`using-superpowers`、`verification-before-completion`、`writing-plans`、`writing-skills`
- **安装方式**：
  ```bash
  git clone https://github.com/obra/superpowers.git ~/.agents/superpowers
  # 之后由 sync-skills.py 自动软链到各 Agent（脚本会识别 ~/.agents/superpowers/skills）
  python3 ~/.agents/sync-skills.py
  ```

### grill-me

- **来源**：公开的 Claude Code / Cowork 单文件 Skill（README 自带安装说明，未记录具体仓库）
- **本地位置**：`~/.agents/skills/grill-me/`（`SKILL.md` + `README.md`）
- **安装方式**：把 `SKILL.md` 放进任意 skill 目录即可：
  ```bash
  mkdir -p ~/.agents/skills/grill-me
  # 将 SKILL.md 放入该目录，再跑 sync-skills.py
  ```
- **备注**：因只有两个文件且无 license，实际已随 `personal/grill-me/` 备份，但与自建 Skill 区分对待。

### frontend-design

- **来源**：第三方 Skill（`SKILL.md` 内含 `license: Complete terms in LICENSE.txt`，但本地未随附 LICENSE 文件）
- **本地位置**：`~/.agents/skills/frontend-design/`
- **安装方式**：需从原发布渠道获取 `SKILL.md` 与 `LICENSE.txt` 一并放入
- **⚠️ 待补**：`LICENSE.txt` 缺失，建议找回后一并归档，否则授权条款不明

### impeccable

- **来源**：第三方 Skill，`metadata.version: 4.13.2`
- **本地位置**：`~/.agents/skills/impeccable/`
- **结构**：`SKILL.md` + `reference/`（48 个）+ `scripts/`（13 个）+ `agents/` + `impeccable/`
- **⚠️ 待核实**：`~/.claude/skills/impeccable`、`~/.cursor/skills/impeccable` 两份实体副本与权威源内容不同（权威源多 `agents/`、`impeccable/` 子目录，`SKILL.md` 与 `reference/*.md` 普遍存在差异）。**哪份为准尚未确认**，暂未统一为软链。

### firecrawl

- **来源**：Firecrawl 官方 CLI 配套 Skill（`allowed-tools: Bash(firecrawl *)`）
- **本地位置**：`~/.agents/skills/firecrawl/`
- **安装方式**：随 Firecrawl CLI 使用；技能本体为单 `SKILL.md`，可复制到任意 skill 目录
- **备注**：无 license 字段，实际已随 `personal/firecrawl/` 备份

---

## 二、来源未确认（需补登记）

以下 Skill 无 license / version / 上游线索，按“自建”处理并已入仓；若日后确认是第三方，请移到本文件并移除备份：

`adapting-vpn-subscription`、`baoxiao`、`browser-ops`、`cad-stop-census`、`jumpserver-cli`、`novel-starmap`、`orchestrating-work`、`psa-env-log-triage`、`pull-all-repos`、`reporting-goal-progress`、`subagent-naming`、`vibehub`

---

## 三、维护约定

1. 新装第三方 Skill 后，**先登记本文件**，再决定是否入仓。
2. 登记必须含：来源 URL 或发布渠道、版本、本地位置、**可复现的安装命令**。
3. 第三方 Skill 升级时，更新本文件的版本号与日期。
4. `sync-skills.py` 同步时会把 `~/.agents/superpowers/skills` 一并铺软链，无需手工逐个建链。