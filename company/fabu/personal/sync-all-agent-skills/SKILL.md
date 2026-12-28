---
name: sync-all-agent-skills
description: 本机 Skill 全 Agent 同步与备份的标准操作流程。当用户说「走一遍 sync-skill」「同步所有 agent」「同步 agent」「把所有 skill 铺开」「新建了一个 skill」时启用。核心是三件事必须一起做完：①写进权威源目录（实体只存一份）②跑 sync-skills.py 铺软链让所有 Agent 共用 ③备份进 ai-skill 仓并在 CHANGELOG 记一笔。少做任何一件都算没做完。
---

# 全 Agent Skill 同步与备份 SOP

> 用户说「同步 agent」= 本文档全部步骤，不是只跑一条脚本。

## 一、三处必须一起动

```
① 权威源（实体，唯一一份）
       ↓ sync-skills.py
② 各 Agent 目录（软链，不许有实体副本）
       ↓ cp -R
③ ai-skill 仓（备份，跨机迁移用）
```

### 权威源分层（只认这两个 + 一个汇总）

| 层 | 路径 | 放什么 |
|---|---|---|
| 个人通用 | `~/.agents/skills/` | 跨项目、跨公司都能用的 skill |
| 公司工作区 | `/Users/wa/fabu/code/.agents/skills/` | PSA/FMS 等公司项目专属 |
| 第三方 | 不放入！见 `ai-skill/company/fabu/EXTERNAL.md` | impeccable、mattpocock 等 |

> `~/.agents/skills/` 是**汇总视图**：自建的是实体目录，另有大量软链指向 `pstack`、上游 `mattpocock-skills` 与工作区。判断一个 skill 是不是自建，看它是实体还是软链（`-type d ! -type l`）。

## 二、标准流程

### 新建一个 skill

```bash
# 1. 建在权威源，不要建在 Agent 目录
mkdir -p ~/.agents/skills/<name>          # 个人通用
# 或 /Users/wa/fabu/code/.agents/skills/<name>   # 公司项目

# 2. 写 SKILL.md（必须有 frontmatter: name + description）
#    description 要写清「什么时候触发」，这是 agent 选中它的唯一依据

# 3. 铺软链到全部 Agent
python3 ~/.agents/sync-skills.py --dry-run   # 先看会改什么
python3 ~/.agents/sync-skills.py             # 再执行

# 4. 备份进 ai-skill
cp -R ~/.agents/skills/<name> /Users/wa/workfile/ai/ai-skill/company/fabu/personal/<name>
#   工作区来源的 → company/fabu/workspace/<name>

# 5. 记 CHANGELOG（见下文格式）
```

### 只改了已有 skill 内容

仍要跑一遍 3、4、5——内容变了备份就过期了。

### 体检

```bash
python3 ~/.agents/sync-skills.py --audit   # 只读盘点覆盖率
```

## 三、备份目录约定（ai-skill 仓）

```
/Users/wa/workfile/ai/ai-skill/company/fabu/
├── personal/      ← 源 ~/.agents/skills 的实体目录
├── workspace/     ← 源 /Users/wa/fabu/code/.agents/skills
├── EXTERNAL.md    ← 第三方 skill 登记（不入仓，只记来源与安装命令）
├── sync-skills.py ← 同步脚本本体
├── CHANGELOG.md   ← 每次变更追加一条
├── README.md      ← 收录清单
└── MIGRATION.md   ← 工作站迁移步骤
```

**第三方 skill 绝不放 `personal/` 或 `workspace/`**，只在 `EXTERNAL.md` 记来源 + **可直接复制执行的安装命令**，让新机器上的 agent 读到就照着装，不用人去找来源。

判断自建 vs 第三方：有无 `license:` 字段 / `metadata.version` / 独立上游 remote / README 带官方安装说明。拿不准先问用户。

## 四、CHANGELOG 追加格式

```markdown
## YYYY-MM-DD · <一句话主题>

起因：<为什么做这件事，遇到什么问题>

- <改了什么，带路径>
- <关键决策与理由>
- <未完成项 / 已知问题，明确写出来>
```

日期用当天，追加在文件末尾，**不要改历史条目**。

## 五、硬规则

1. **Agent 目录里不许有实体 skill 副本**。发现就转软链：
   ```bash
   # 先确认内容一致，再删
   diff -rq <agent目录>/<name> ~/.agents/skills/<name> && \
     rm -rf <agent目录>/<name> && ln -s ~/.agents/skills/<name> <agent目录>/<name>
   ```
   内容不一致时**停下来问用户**，不要擅自覆盖。
2. **不改 `sync-skills.py` 的源目录定义**，除非同步调整了实际目录结构。
3. `.codex/skills/.system`（Codex 官方内置）和 `.claude/skills/synced`（工具缓存）**不属于权威源，不要动**。
4. 提交 ai-skill 前先 `git status` 确认范围，遵守全局提交门禁（需用户确认才提交）。
5. **第三方 skill 升级**时只更新 `EXTERNAL.md` 的版本号，不要拷进仓。

## 六、Agent 目标清单

`sync-skills.py` 会把 skill 铺到这些目录（8 个全局 + 2 个专项）：

```
~/.config/magpie/library/skills    ~/.claude/skills
~/.codex/skills                    ~/.cursor/skills
~/.gemini/config/skills            ~/.dsh/skills
~/.zcode/skills                    ~/.cc-switch/skills
```

专项（只接收工作区 skill，避免个人生活 skill 污染项目仓）：
`~/.agents/skills`、`/Users/wa/fabu/code/.claude/skills`

新增 Agent 时改 `sync-skills.py` 的 `GLOBAL_AGENT_TARGETS` 列表。

### ⚠️ 两类 `.claude/skills` 不要混为一谈

| 路径 | 性质 | 处理 |
|---|---|---|
| `~/.claude/skills` | 本机 Claude Code 的 **Agent 目录** | 同步目标，全是软链 |
| `/Users/wa/fabu/code/.claude/skills` | **code 工作区自己的** Claude Code skill 目录 | **不是权威源，不纳入备份** |
| `/Users/wa/fabu/workspace/.claude/skills` | **workspace 工作区自己的** skill 目录 | **不是权威源，不纳入备份** |

后两者是各工作区独立维护的 skill 位置，跟随各自仓库/工作区演进；把它们并入 `personal/`、`workspace/` 会造成重复与漂移。**用户提到「同步 agent」时不包含它们。**

## 七、自检清单

- [ ] skill 实体在权威源，不在 Agent 目录
- [ ] `SKILL.md` 有 name + description，description 写清了触发场景
- [ ] `sync-skills.py` 跑过，`--audit` 覆盖率正常
- [ ] 各 Agent 下是软链不是实体
- [ ] 已备份到 `company/fabu/{personal,workspace}/`
- [ ] 第三方 skill 只在 `EXTERNAL.md` 登记
- [ ] `CHANGELOG.md` 追加了一条带日期与起因的记录