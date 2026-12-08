# pstack — 多 Agent 工程化迭代棘轮套件（`wuan-mode` 权威源）

本目录基于上游 [cursor/plugins/pstack](https://github.com/cursor/plugins/tree/main/pstack)（`v0.15.51`，MIT）精选改造而来，面向本机 6 个 Agent（**Claude Code / Codex / Cursor / zcode / dsh / Antigravity**）提供**单一权威源 + 软链接分发**的工程化迭代工作流。

核心目标不是把上游 60 个零散 Skill 整包平铺撑爆上下文，而是收敛为 **1 个个人总控入口（`wuan-mode`）+ 12 个高价值独立 Skill**（共 13 个软链入口），把高频迭代中的「**防误伤历史功能 → 停盲修证伪 → 实证验收 → 坑位转代码护栏并消肿**」固化成低心智负担的 **4 步棘轮**。

## 目录结构

```text
pstack/
├── LICENSE                                  # MIT 许可与上游溯源（v0.15.51 / ecaecf2）
├── README.md                                # 本说明
├── CHANGELOG.md                             # 迭代记录
└── skills/                                  # 13 个顶层 Skill（经 sync-skills.py 软链分发至 6 个 Agent）
    ├── wuan-mode/                           # 个人总控入口（4 步棘轮 + 按风险分档 + 全局红线覆写）
    │   ├── SKILL.md
    │   ├── worker.md                        # 子代理执行契约（去自动提交/去越权）
    │   ├── references/
    │   │   ├── principles.md                # 24 条原子工程原则中文精编（内置按需读，不占顶层名额）
    │   │   └── multi-agent-adapter.md       # 6 个 Agent 统一工具/子代理/模型/路径适配表
    │   └── playbooks/                       # 10 个精选场景剧本（bug-fix/feature/refactoring/prototype 等）
    ├── sharpen/                             # 把需求打磨得更深（不扩大范围）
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

1. **收敛暴露粒度**：上游 60 个 Skill（含 24 条 `principle-*` 与 498 文件的 `statechart`）直接平铺会撑爆非 Cursor Agent 上下文；本版仅对外暴露 13 个高频入口，24 条原则与 10 个核心剧本内置在 `wuan-mode/` 按需读取。
2. **宿主全局红线最高优先级**：
   - **禁止自动 `git commit` / `git push` / 合并发布分支**：覆盖上游 `opening-a-pr`、`shipping`、`autopilot-full`、`pause-safely` 的自动提交与合入逻辑，一律把验证通过的 diff 留在工作区等人工确认。
   - **收敛 `never-block-on-the-human`**：仅适用于可逆的只读探测与单义实现；遇到 ≥2 个产品/架构分叉或触及已上线冻结边界时，必须遵守「先对齐再发散」。
   - **严禁跨冻结边界强行重构**：`migrate-callers-then-delete-legacy-apis` 仅适用于模块内部私密演进，严禁用于已上线冻结端（如 `consoles/cursor/`）或波及跨客户共用代码。
   - **全中文交付 + 保留高价值约束注释**：不默认删除含 `P\d+` 坑位号、架构不变量、跨仓契约的保命注释。
3. **跨 6 Agent 去耦合**：剔除未安装的 `cursor-team-kit`（`/deslop`/`control-ui`/`control-cli`）、Cursor 专属 `bugbot`/`benny`/`make-bot-ui` 及缺运行时的 `watch-pr`/`statechart`，并把 Cursor 模型 slug 统一降级为「默认继承父会话模型 + 按当前 Agent 映射」。

## 同步到本机全部 Agent

本目录通过 `company/fabu/sync-skills.py`（本机副本 `~/.agents/sync-skills.py`）作为独立源 `PSTACK_ROOT`（默认 `~/.agents/pstack/skills`，软链指向本仓 `pstack/skills`）分发到全部 Agent：

```bash
# 1. 建立权威源指针（首次）
mkdir -p ~/.agents/pstack
ln -sfn /Users/wa/workfile/ai/ai-skill/pstack/skills ~/.agents/pstack/skills

# 2. 预览并同步到 claude / codex / cursor / zcode / dsh / antigravity 等全部 Agent
python3 ~/.agents/sync-skills.py --dry-run
python3 ~/.agents/sync-skills.py
python3 ~/.agents/sync-skills.py --audit
```
