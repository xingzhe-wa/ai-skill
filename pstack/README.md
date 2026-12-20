# pstack — 多 Agent 工程化迭代棘轮套件（`wuan-mode` 权威源）

本目录基于上游 [cursor/plugins/pstack](https://github.com/cursor/plugins/tree/main/pstack)（`v0.15.51`，MIT）精选改造而来，面向本机 6 个 Agent（**Claude Code / Codex / Cursor / zcode / dsh / Antigravity**）提供**单一权威源 + 软链接分发**的工程化迭代工作流。

核心目标不是把上游 60 个零散 Skill 整包平铺撑爆上下文，而是收敛为 **1 个极薄个人总控路由器（`wuan-mode v2`）+ 1 个纯只读选技与上下文导航助手（`ask-wuan`）+ 1 个跨工作机一键自更新入口（`update-skills`）+ 16 个高价值独立 Skill**（共 19 个软链入口，全部配置 `disable-model-invocation: true` 不占日常自动触发目录），融合 **pstack 工程棘轮 × mattpocock 分阶段纪律**（`01 需求澄清 → 02 规格拆解 → 03 实现验收 → 04 协作降噪 → 05 治理复盘`），实现轻量 1 跳直达、复杂任务按需单跳加载。

> **推荐优先使用仓根统一引擎** `python3 scripts/ai_skill.py bootstrap`（首次自动写入本机回执 `.ai-skill-install.json`）与 `python3 scripts/ai_skill.py self-update`（任意工作机零参数自更新）；仅需单独安装 `pstack` 19 项时可继续使用本目录 `pstack/scripts/install_pstack.py`。

## 目录结构

```text
pstack/
├── LICENSE                                  # MIT 许可与上游溯源（v0.15.51 / ecaecf2）
├── README.md                                # 本说明（含换机/新企业一键初始化指南与 Agent 引导词）
├── CHANGELOG.md                             # 迭代记录
├── scripts/
│   └── install_pstack.py                    # 零依赖独立同步脚本（仅同步 pstack 19 项；全量推荐根级 scripts/ai_skill.py）
└── skills/                                  # 19 个顶层 Skill（经脚本软链分发至各 Agent，均设 disable-model-invocation: true）
    ├── wuan-mode/                           # 个人薄总控路由器（v2：4 条红线 + 双维门禁 3 档分流 + 5 铁律 + 5 阶段路由）
    │   ├── SKILL.md
    │   ├── worker.md                        # 子代理执行契约（去自动提交/去越权）
    │   ├── references/
    │   │   └── multi-agent-adapter.md       # 6-Agent（含独立 DSH 列）按需工具/子代理/模型/路径适配表
    │   └── playbooks/                       # 仅保留 4 个无原子技能替代的特种剧本（prototype/visual-parity/runtime-forensics/eval）
    ├── ask-wuan/                            # 纯只读选技与阶段边界上下文导航顾问（适配自 mattpocock/ask-matt × poteto-help，含 PHASE-BOUNDARIES.md）
    ├── update-skills/                       # 跨工作机一键自更新入口（零硬编码定位引擎 + 读取本机回执 + 共享账号 Fail-Closed 保护）
    ├── bro/                                 # 沟通降噪：把上一条回复去黑话转大白话
    ├── in-your-own-words/                   # 先对齐目标：大白话复述目标与真问题，模糊即反追问
    ├── reframe/                             # 敢提狠要求：词穷学专业术语 + 邻域类比边界 + 重写高密度需求
    ├── sharpen/                             # 把需求打磨得更深（独立只改写 / wuan-mode 内联补判据）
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

1. **薄总控单跳收敛（v2）**：上游 60 个 Skill 平铺会撑爆上下文；v2 仅暴露 19 个显式命令入口（全设 `disable-model-invocation: true`，平时零自动触发噪音），`wuan-mode` 仅保留 `SKILL.md` + `worker.md` + 按需 `multi-agent-adapter.md` + 4 个无原子替代的特种剧本，通用流程交由 5 阶段单跳路由（兼容按白名单接入的第三方 `mattpocock/skills`，未安装时自带 1 句话本地降级）。
2. **宿主全局红线最高优先级**：
   - **禁止自动 `git commit` / `git push` / 合并发布分支**：覆盖上游自动提交与合入逻辑，验证通过的 diff 一律留在工作区等人工确认。
   - **显式接管与屏蔽冲突流程**：激活 `/wuan-mode` 时自动屏蔽同职能的 `superpowers` 流程（如 `brainstorming`/`systematic-debugging`/`writing-plans`/`test-driven-development`/`finishing-a-development-branch`），避免双套流程打架。
   - **彻底零公司耦合**：严禁跨已上线冻结边界强行重构，且全套件零私有公司路径/脚本硬编码。
   - **全中文交付 + 保护约束注释**：不盲目删除含坑位号、架构不变量、外部协议限制的约束注释。
3. **跨 6 Agent 精准去耦合**：`multi-agent-adapter.md` 将 `dsh` 独立拆列按真实原生工具（`subagent`/`ask_user_question`/`todo_write`/`skill`/`grep`/`glob`）映射，剔除 Cursor 专属自动化与模型 slug 硬编码，并改为按需读取。

## 换电脑 / 入职新企业：一键初始化指南

本套件**零公司耦合、零外部依赖（仅需 Python 3）**，克隆到任意目录即可在 10 秒内把 19 个 Skill 铺平到新机器上全部已安装的 Agent（`Claude Code / Codex / Cursor / Antigravity / zcode / dsh / magpie / cc-switch / ~/.agents/skills`）。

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

