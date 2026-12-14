# EXTERNAL.md — 第三方 Skill 安装清单

本文件登记**非本人沉淀**的第三方 Skill。它们**不备份进本仓**（有自己的 license、版本与更新节奏），只在下面给出**可直接执行的安装命令**。

> 新工作站还原时：Agent 读到本文件，按「安装命令」逐条执行即可，不需要人工找来源。
> 自建 Skill 见 `personal/` 与 `workspace/`。

## 判定标准

| 类型 | 处理 | 判定依据 |
|---|---|---|
| 自建 | 入 `personal/`、`workspace/` | 无 `license:` 字段、无 `metadata.version`、无独立上游 remote |
| 第三方 | 只登记本文件 | 有 `license:` 字段 / `metadata.version` / 独立上游仓库 / README 带官方安装说明 |

---

## 一键安装（第三方全量）

```bash
# ① superpowers（14 个 Skill，最大的一项）
git clone https://github.com/obra/superpowers.git ~/.agents/superpowers

# ② mattpocock/skills（白名单 10 个精选 Skill：7 核心阶段 + 3 底层支撑）
git clone https://github.com/mattpocock/skills.git ~/.agents/mattpocock-skills

# ③ 其余为单文件 Skill，从原发布渠道取 SKILL.md 后放入权威源
#    （见下方逐项说明；若已在本机，重装时可从旧机 rsync）
```

装完后**必须**跑一遍同步，让所有 Agent 拿到软链：

```bash
python3 ~/.agents/sync-skills.py --audit   # 体检
python3 ~/.agents/sync-skills.py           # 铺软链
```

---

## 一、superpowers（14 个 Skill）

- **来源**：`https://github.com/obra/superpowers.git`
- **版本**：v6.3.0（commit `b36e082`）
- **本地位置**：`~/.agents/superpowers/`（独立 git clone，**不要**拷进本仓）
- **包含**：`brainstorming`、`dispatching-parallel-agents`、`executing-plans`、`finishing-a-development-branch`、`receiving-code-review`、`requesting-code-review`、`subagent-driven-development`、`systematic-debugging`、`test-driven-development`、`using-git-worktrees`、`using-superpowers`、`verification-before-completion`、`writing-plans`、`writing-skills`

**安装命令**：
```bash
git clone https://github.com/obra/superpowers.git ~/.agents/superpowers
python3 ~/.agents/sync-skills.py    # 脚本会自动识别 ~/.agents/superpowers/skills
```

---

## 一（续）、mattpocock/skills（精选白名单 10 个 Skill）

- **来源**：`https://github.com/mattpocock/skills.git`
- **版本**：`main`（commit `dc4eb4d`）
- **本地位置**：`~/.agents/mattpocock-skills/`（本机软链指向 `/Users/wa/workfile/ai/skills`，独立 git clone，**不要**拷进自建仓）
- **白名单（10 个，由 `sync-skills.py` 按精确路径软链，不铺全仓 40 项）**：
  - 阶段核心（7 个）：`productivity/grilling`、`engineering/to-spec`、`engineering/to-tickets`、`engineering/tdd`、`productivity/handoff`、`engineering/improve-codebase-architecture`、`engineering/retro`
  - 必需支撑（3 个）：`engineering/codebase-design`、`engineering/domain-modeling`、`productivity/writing-for-agents`

**安装命令**：
```bash
git clone https://github.com/mattpocock/skills.git ~/.agents/mattpocock-skills
python3 ~/.agents/sync-skills.py    # 脚本按白名单自动同步这 10 个 Skill
```

---

## 二、单文件第三方 Skill

以下均需从**原发布渠道**获取 `SKILL.md`，放入 `~/.agents/skills/<name>/` 后再跑 `sync-skills.py`。

### impeccable（v4.13.2）

- **来源**：第三方设计类 Skill，`metadata.version: 4.13.2`
- **结构**：`SKILL.md` + `reference/`（48 个）+ `scripts/`（13 个），约 2.3MB
- **本地位置**：`~/.agents/skills/impeccable/`
- **⚠️ 注意**：解压时**不要多套一层目录**（曾出现 `impeccable/impeccable/` 嵌套导致 132 个文件的错位）；正确结构是 `SKILL.md` 直接在 `impeccable/` 下。

**安装命令**：
```bash
mkdir -p ~/.agents/skills/impeccable
# 将解压后的 SKILL.md / reference/ / scripts/ 直接放入该目录
python3 ~/.agents/sync-skills.py
```

### frontend-design

- **来源**：第三方 Skill，`license: Complete terms in LICENSE.txt`
- **本地位置**：`~/.agents/skills/frontend-design/`
- **⚠️ 缺件**：本机只有 `SKILL.md`，**`LICENSE.txt` 缺失**，授权条款不明。迁移时需从原渠道补齐。

**安装命令**：
```bash
mkdir -p ~/.agents/skills/frontend-design
# 放入 SKILL.md 与 LICENSE.txt
python3 ~/.agents/sync-skills.py
```

### grill-me

- **来源**：公开的 Claude Code / Cowork 单文件 Skill（README 含官方安装说明，未记录仓库地址）
- **本地位置**：`~/.agents/skills/grill-me/`（`SKILL.md` + `README.md`）

**安装命令**：
```bash
mkdir -p ~/.agents/skills/grill-me
# 放入 SKILL.md 与 README.md
python3 ~/.agents/sync-skills.py
```

### firecrawl

- **来源**：Firecrawl 官方 CLI 配套 Skill（`allowed-tools: Bash(firecrawl *)`）
- **结构**：`SKILL.md` + `rules/install.md` + `rules/security.md`
- **本地位置**：`~/.agents/skills/firecrawl/`

**安装命令**：
```bash
mkdir -p ~/.agents/skills/firecrawl/rules
# 放入 SKILL.md 与 rules/{install,security}.md
python3 ~/.agents/sync-skills.py
```

---

## 三、迁移到新机器的完整顺序

```bash
# 1. 自建 Skill（从本仓还原）
rsync -a company/fabu/personal/ ~/.agents/skills/
rsync -a company/fabu/workspace/ /Users/wa/fabu/code/.agents/skills/

# 2. 第三方 Skill（本文件第 1、2 节）
git clone https://github.com/obra/superpowers.git ~/.agents/superpowers
git clone https://github.com/mattpocock/skills.git ~/.agents/mattpocock-skills
#   其余四个手工放入 ~/.agents/skills/<name>/

# 3. 同步脚本与清单
cp company/fabu/sync-skills.py ~/.agents/sync-skills.py
cp company/fabu/MIGRATION.md ~/.agents/MIGRATION.md
chmod +x ~/.agents/sync-skills.py

# 4. 铺软链 + 体检
python3 ~/.agents/sync-skills.py
python3 ~/.agents/sync-skills.py --audit
```

## 四、维护约定

1. **新装第三方 Skill 后先登记本文件**，再决定是否入仓（默认不入）。
2. 每条记录必须含：来源、版本、本地位置、**可直接复制的安装命令**。
3. 第三方升级时只更新本文件的版本号与日期，**不要**把本体拷进 `personal/`。
4. 若某「第三方」后来确认是本人沉淀，从本文件移除并移入 `personal/`/`workspace/` 备份。
5. 若某「自建」后来发现是第三方，反向操作。