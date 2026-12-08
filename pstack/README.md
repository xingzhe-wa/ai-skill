# pstack — 多 Agent 工程化迭代棘轮套件（`wuan-mode` 权威源）

本目录基于上游 [cursor/plugins/pstack](https://github.com/cursor/plugins/tree/main/pstack)（`v0.15.51`，MIT）精选改造而来，面向本机 6 个 Agent（**Claude Code / Codex / Cursor / zcode / dsh / Antigravity**）提供**单一权威源 + 软链接分发**的工程化迭代工作流。

核心目标不是把上游 60 个零散 Skill 整包平铺撑爆上下文，而是收敛为 **1 个个人总控入口（`wuan-mode`）+ 15 个高价值独立 Skill**（共 16 个软链入口），一边覆盖日常通用的 **VibeCoding 4 大心法（先对齐目标 → 敢提狠要求 → 少给步骤多给目标 → 拿证据验收）**，一边把高频迭代中的「**防误伤历史功能 → 停盲修证伪 → 实证验收 → 坑位转代码护栏并消肿**」固化成低心智负担的 **4 步棘轮**。

## 目录结构

```text
pstack/
├── LICENSE                                  # MIT 许可与上游溯源（v0.15.51 / ecaecf2）
├── README.md                                # 本说明（含换机/新企业一键初始化指南与 Agent 引导词）
├── CHANGELOG.md                             # 迭代记录
├── scripts/
│   └── install_pstack.py                    # 零依赖跨机/跨企业一键同步脚本（自动探测全本机 Agent）
└── skills/                                  # 16 个顶层 Skill（经脚本软链分发至各 Agent）
    ├── wuan-mode/                           # 个人总控入口（4 步棘轮 + VibeCoding 4 心法 + 全局红线覆写）
    │   ├── SKILL.md
    │   ├── worker.md                        # 子代理执行契约（去自动提交/去越权）
    │   ├── references/
    │   │   ├── vibecoding-playbook.md       # 通用 VibeCoding 4 心法速查卡（Put in/Leave out + 证据对照表）
    │   │   ├── principles.md                # 24 条原子工程原则中文精编（内置按需读，不占顶层名额）
    │   │   └── multi-agent-adapter.md       # 6 个 Agent 统一工具/子代理/模型/路径适配表
    │   └── playbooks/                       # 10 个精选场景剧本（bug-fix/feature/refactoring/prototype 等）
    ├── in-your-own-words/                   # 先对齐目标：大白话复述目标与真问题，模糊即反追问
    ├── reframe/                             # 敢提狠要求：词穷学专业术语 + 邻域类比边界 + 重写高密度需求
    ├── sharpen/                             # 把需求打磨得更深（不扩大范围）
    ├── figure-it-out/                       # 少给步骤多给目标：自主定判据/立基线/假设循环/留审计轨迹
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

## 与上游 `pstack` 的关键改造（安全覆写）

1. **收敛暴露粒度**：上游 60 个 Skill（含 24 条 `principle-*` 与 498 文件的 `statechart`）直接平铺会撑爆非 Cursor Agent 上下文；本版仅对外暴露 16 个高频入口，24 条原则、VibeCoding 速查卡与 10 个核心剧本内置在 `wuan-mode/` 按需读取。
2. **宿主全局红线最高优先级**：
   - **禁止自动 `git commit` / `git push` / 合并发布分支**：覆盖上游 `opening-a-pr`、`shipping`、`autopilot-full`、`pause-safely` 的自动提交与合入逻辑，一律把验证通过的 diff 留在工作区等人工确认。
   - **收敛 `never-block-on-the-human`**：仅适用于可逆的只读探测与单义实现；遇到 ≥2 个产品/架构分叉或触及已上线冻结边界时，必须遵守「先对齐再发散」。
   - **严禁跨冻结边界强行重构**：`migrate-callers-then-delete-legacy-apis` 仅适用于模块内部私密演进，严禁用于已上线冻结端（如 `consoles/cursor/`）或波及跨客户共用代码。
   - **全中文交付 + 保留高价值约束注释**：不默认删除含 `P\d+` 坑位号、架构不变量、跨仓契约的保命注释。
3. **跨 6 Agent 去耦合**：剔除未安装的 `cursor-team-kit`（`/deslop`/`control-ui`/`control-cli`）、Cursor 专属 `bugbot`/`benny`/`make-bot-ui` 及缺运行时的 `watch-pr`/`statechart`，并把 Cursor 模型 slug 统一降级为「默认继承父会话模型 + 按当前 Agent 映射」。

## 换电脑 / 入职新企业：一键初始化指南

本套件**零公司耦合、零外部依赖（仅需 Python 3）**，克隆到任意目录即可在 10 秒内把 16 个 Skill 铺平到新机器上全部已安装的 Agent（`Claude Code / Codex / Cursor / Antigravity / zcode / dsh / magpie / cc-switch / ~/.agents/skills`）。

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
3. 如果当前工作区是一个业务代码仓，帮我按 wuan-mode 4 步棘轮检查是否需要在当前项目接入轻量维护钩子和 /create-verification-skill 验收地图（只给方案，未确认前不改业务代码、不自动 commit）。
```

### 附：与 `company/fabu/sync-skills.py` 协同（原工作站可选）

若在已有双层权威源脚本 `sync-skills.py` 的工作站上，该脚本同样兼容 `PSTACK_ROOT`（默认读取 `~/.agents/pstack/skills`），执行 `python3 ~/.agents/sync-skills.py` 会将 `pstack` 与个人/工作区 Skill 一并同步。

