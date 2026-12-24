# pstack — 多 Agent 高价值原子技能套件

本目录基于上游 [cursor/plugins/pstack](https://github.com/cursor/plugins/tree/main/pstack)（`v0.15.51`，MIT）精选改造而来，面向本机多 Agent（**Claude Code / Codex / Cursor / zcode / dsh / Antigravity**）提供**单一权威源 + 软链接分发**的高价值原子工作流。

核心目标不是另造一层会与宿主原生能力（如 `Plan/Execution`、`<skills>` 路由、`ask_question`）叠床架屋的总控，而是收敛为 **1 个纯只读选技与上下文导航助手（`ask-wuan`）+ 1 个跨工作机一键自更新入口（`update-skills`）+ 18 个高价值独立/覆写原子 Skill**（共 20 个软链入口；除 `grilling`/`grill-me` 为覆写上游保留自动发现外，其余均配置 `disable-model-invocation: true` 不占日常自动触发目录）。

> **推荐优先使用仓根统一引擎** `python3 scripts/ai_skill.py bootstrap`（首次自动写入本机回执 `.ai-skill-install.json`）与 `python3 scripts/ai_skill.py self-update`（任意工作机零参数自更新）；仅需单独安装 `pstack` 20 项时可继续使用本目录 `pstack/scripts/install_pstack.py`。

## 目录结构

```text
pstack/
├── LICENSE                                  # MIT 许可与上游溯源（v0.15.51 / ecaecf2）
├── README.md                                # 本说明（含换机/新企业一键初始化指南）
├── CHANGELOG.md                             # 迭代记录
├── scripts/
│   └── install_pstack.py                    # 零依赖独立同步脚本（仅同步 pstack 20 项；全量推荐根级 scripts/ai_skill.py）
└── skills/                                  # 20 个顶层 Skill（经脚本软链分发至各 Agent）
    ├── ask-wuan/                            # 纯只读选技与阶段边界上下文导航顾问（含 PHASE-BOUNDARIES.md、references/、playbooks/）
    ├── update-skills/                       # 跨工作机一键自更新入口（零硬编码定位引擎 + 读取本机回执 + 共享账号 Fail-Closed 保护）
    ├── bro/                                 # 沟通降噪：把上一条回复去黑话转大白话
    ├── in-your-own-words/                   # 先对齐目标：大白话复述目标与真问题，模糊即反追问
    ├── reframe/                             # 敢提狠要求：词穷学专业术语 + 邻域类比边界 + 重写高密度需求
    ├── sharpen/                             # 把需求打磨得更深（补齐专家视角/一手源/可复验手段/判据）
    ├── figure-it-out/                       # 少给步骤多给目标：自主定判据/立基线/假设循环/留审计轨迹
    ├── grilling/                            # 覆写上游 mattpocock/grilling：强制调用宿主结构化提问工具，禁纯文本提问收尾
    ├── grill-me/                            # /grill-me 统一路由到 pstack 版 grilling（取代旧版 AskUserQuestion 实体）
    ├── why/                                 # 从 git/PR 历史取证回答「为什么这样设计」
    ├── architect/                           # 跨边界写代码前先定数据结构、类型与模块形态
    ├── blast-radius/                        # 查 diff 之外的影响面并用运行代码实证安全前提
    ├── interrogate/                         # 对抗式审查（只保留跑出实证的缺陷）
    ├── correct/                             # 重复踩坑升级为架构/类型/Lint/单测并反证
    ├── no-prose/                            # 治理文档/提示词/坑位库膨胀（代码化替代 + 消融删死文）
    ├── create-verification-skill/           # 为项目生成用户视角 Feature Map + 实证验收 Skill
    ├── maintain-verification-skill/         # 定期审计项目验收 Skill 与代码的漂移
    ├── ketchup/                             # 同步进展与「待你拍板」决策清单
    ├── benchmark-checklist/                 # 性能/质量/成功率指标防坑 7 问核查表
    └── show-me-your-work/                   # 长任务/跨机交接的追加式决策日志 TSV（含 scripts/log.sh）
```

## 与上游 `pstack` 的关键改造

1. **回归原生、去总控叠层**：移除与宿主原生 `Plan/Execution`、`<skills>` 路由及 `ask_question` 冲突的总控薄壳（`wuan-mode`），仅保留 20 个零重叠、高价值独立/覆写原子 Skill（含 `ask-wuan` 与 `update-skills`）。
2. **宿主全局红线最高优先级**：
   - **禁止自动 `git commit` / `git push` / 合并发布分支**：验证通过的 diff 一律留在工作区等人工确认；
   - **彻底零公司耦合**：全套件零私有公司路径/脚本硬编码。
3. **跨 6 Agent 精准去耦合**：`ask-wuan/references/multi-agent-adapter.md` 按真实原生工具映射各宿主能力；`grilling` / `grill-me` 覆写上游纯文本模版，强制使用结构化提问工具。

## 换电脑 / 入职新企业：一键初始化指南

本套件**零公司耦合、零外部依赖（仅需 Python 3）**，克隆到任意目录即可在 10 秒内把 20 个 Skill 铺平到新机器上全部已安装的 Agent（`Claude Code / Codex / Cursor / Antigravity / zcode / dsh / magpie / cc-switch / ~/.agents/skills`）。

### 方式 A：直接运行一键同步脚本（推荐）

```bash
# 1. 克隆本仓库到任意本地目录
git clone https://github.com/xingzhe-wa/ai-skill.git
cd ai-skill

# 2. 预览将同步的本机 Agent 与软链（零副作用）
python3 pstack/scripts/install_pstack.py --dry-run

# 3. 一键同步并体检（自动建立 ~/.agents/pstack/skills 指针并向已装 Agent 铺软链）
python3 pstack/scripts/install_pstack.py
python3 pstack/scripts/install_pstack.py --audit
```

常用参数：
- **只同步指定 Agent**：`python3 pstack/scripts/install_pstack.py --agents claude,cursor,codex,antigravity`
- **提前预建尚未打开过的 Agent 目录**：`python3 pstack/scripts/install_pstack.py --create-missing`
- **独立拷贝而非软链回本仓**：`python3 pstack/scripts/install_pstack.py --copy`
- **无痕卸载（仅移除指向本源的软链，绝不碰实体目录）**：`python3 pstack/scripts/install_pstack.py --uninstall`
- **后续升级**：在本仓 `git pull` 后，软链模式自动即时生效；如新增了 Skill，重跑一次 `python3 pstack/scripts/install_pstack.py` 即可补齐新软链。

### 方式 B：直接丢给任意新 Agent 一句话自动初始化

换新电脑或进新公司打开任意一个 Coding Agent 后，直接把下面这段话发给它即可：

```text
请读取我本地 ai-skill 仓库里的 pstack/README.md，然后执行：
1. 先跑 python3 pstack/scripts/install_pstack.py --dry-run 预览并确认要同步的本机 Agent；
2. 执行 python3 pstack/scripts/install_pstack.py 与 --audit 完成全本机 Agent 软链同步并汇报覆盖率；
3. 如果当前工作区是一个业务代码仓，帮我检查是否需要在当前项目用 /create-verification-skill 建立用户视角验收地图（只给方案，未确认前不改业务代码、不自动 commit）。
```

### 附：与 `company/fabu/sync-skills.py` 协同（原工作站可选）

若在已有双层权威源脚本 `sync-skills.py` 的工作站上，该脚本同样兼容 `PSTACK_ROOT`（默认读取 `~/.agents/pstack/skills`），执行 `python3 ~/.agents/sync-skills.py` 会将 `pstack` 与个人/工作区 Skill 一并同步。

