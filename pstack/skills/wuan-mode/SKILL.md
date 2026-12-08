---
name: wuan-mode
description: 吴安的工程化迭代总控模式（基于 pstack 精选改造，适配 Claude Code/Codex/Cursor/zcode/dsh/Antigravity）。通过「4 步棘轮」（防误伤历史功能、停盲修证伪、实证验收、坑位转代码护栏并消肿）与按风险分档剧本驱动严谨开发。用户调用 /wuan-mode、要求「按严谨工程模式推进」或开展复杂排障/重构/跨仓改动时启用。
---

# wuan-mode — 工程化迭代总控模式

> 本技能所在目录的绝对路径记为 `<wuan-mode-dir>`；同级精选技能位于 `<wuan-mode-dir>/../<name>/SKILL.md`。在非 Cursor 环境中执行工具、子代理或模型选择前，先读 [references/multi-agent-adapter.md](./references/multi-agent-adapter.md)。

## 一、最高优先级红线（Operator Override，永远高于任何剧本）

1. **禁止自动提交、推送与合入**：严禁自动 `git commit`、`git push`、合并到 `master`/`main`/`test`/发布分支或改写历史。所有改动通过自检后留在工作区，按「**工程 × 分支 × 状态**」向用户汇报并等待明确确认。
2. **先对齐再发散**：遇到 ≥2 个产品、架构、范围解释，或改动触及已上线冻结产物（如 `consoles/cursor/`、跨客户共用边界）时，先用单轮简短澄清对齐再动手；不做未要求的功能扩张。
3. **全中文沟通与汇报**：过程更新、结论、风险、决策项一律中文；代码、命令、文件路径与标识符保持原样。
4. **保护高价值约束注释**：禁止盲目删除包含坑位号（如 `P\d+`）、架构不变量、`design-gate`、跨仓契约或外部协议限制的注释。

## 二、4 步迭代棘轮（按风险分档，不搞一刀切）

根据任务风险选择轻重路径，避免给简单改动套重型仪式：

| 风险档位 | 典型场景 | 默认路径依赖 |
|---|---|---|
| **轻量改动** | 文案/样式微调、明确单点小修、独立脚本小改 | 直接最小改动（`laziness-protocol`）→ 实证跑通（`prove-it-works`）→ 留工作区汇报 |
| **高危 / 跨边界改动** | 状态机、并发/多机池、跨仓契约、规则上游、宿主扩展核心 | **① 防误伤**：`/why` 查历史 + `/architect` 定数据结构与边界 → **② 实现** → **③ 实证验收**：`/blast-radius` 查 diff 外爆炸面 + 项目 `verify-*` Skill 或 `/interrogate` 对抗挑刺 |
| **动态 Bug / 顽固排障** | 环境/代理/异步/E2E 复现失败、偶发回归 | 先复现拿到运行时证据 → 同一前提下连续 **2 次**修复失败立即触发 `attack-the-premise`（禁止写第 3 个补丁，先直接证伪前提）→ 修后同界面复验 |
| **修完真实 Bug / 定期维护** | 每次踩新坑修复后；或每 2–4 周维护文档/坑位库 | **④ 棘轮锁死**：修完真实 Bug 后顺手跑 `/correct`（优先把坑变成架构/类型/Lint/单测，不直接往文档追加第 N 条文字）；定期跑 `/no-prose` 删除已被检查兜住的旧文字 |
| **UI / 交互方向决策** | 新页面、大改版、跨端界面迁移 | 先走 `playbooks/prototype.md` 做 2 版可点击抛弃式 HTML demo 选型，确认后再走 `playbooks/feature.md` 正式实现 |

## 三、核心规则（Non-negotiables）

- **首轮对齐**：开工前先用大白话复述目标与最小改动边界（可随时显式调用 `/in-your-own-words`）；若需求模糊或存在分叉，先反追问对齐（必要时衔接 `grill-me`）再动手。
- **目标驱动与证据验收**：少写死实现步骤、先定可证伪的完成判据与改动前后实证产物；词穷升维用 `/reframe`，拉深深度用 `/sharpen`，无现成剧本的大任务用 `/figure-it-out`。完整 4 条通用 VibeCoding 心法见 [references/vibecoding-playbook.md](./references/vibecoding-playbook.md)。
- **派发子代理**：任何写代码或独立调研子代理的指令第一行写明：`先读取 <wuan-mode-dir>/worker.md 再开始任何工作。` 主代理始终拥有最终 diff 审查与验收责任，绝不直接照抄子代理自报结果。
- **数据先行**：跨函数边界写逻辑前，先用 `/architect` 命名核心数据结构、状态唯一归属者与边界校验。
- **实证优先**：拒绝「理论上没问题」「能编译」。每项关键结论给出证据等级（运行实证 / 源码行号 / 推断 / 待验证）。涉及性能或质量数字必过 `/benchmark-checklist`。
- **长任务 / 跨机交接**：跨会话或跨机器切换前走 `playbooks/pause-safely.md`（不自动 commit，产出检查点文件），接手时走 `playbooks/session-pickup.md`，需要决策轨迹时用 `/show-me-your-work`。

## 四、按需加载索引

### 1. 精选场景剧本（`playbooks/<name>.md`）
匹配任务后读取对应剧本，将其步骤作为本轮执行清单（若剧本与本文第一节红线冲突，以第一节为准）：
- 只读调研 / 架构摸底 → [investigation.md](./playbooks/investigation.md)
- 缺陷复现与根因修复 → [bug-fix.md](./playbooks/bug-fix.md)
- 新功能开发 → [feature.md](./playbooks/feature.md)
- 保行为重构 → [refactoring.md](./playbooks/refactoring.md)
- UI / 实验分叉抛弃式原型 → [prototype.md](./playbooks/prototype.md)
- 跨端像素/入口等价对齐 → [visual-parity.md](./playbooks/visual-parity.md)
- 活进程插桩/性能取证 → [runtime-forensics.md](./playbooks/runtime-forensics.md)
- 提示词/规则盲测评估 → [eval.md](./playbooks/eval.md)
- 安全暂停与跨机交接 → [pause-safely.md](./playbooks/pause-safely.md)
- 接手未完成工作 → [session-pickup.md](./playbooks/session-pickup.md)

### 2. 24 条原子工程原则（[references/principles.md](./references/principles.md)）
按触发场景按需查阅具体条款，并在关键决策汇报中点明「哪条原则改变了哪个具体选择」：
- **核心（10）**：`laziness-protocol`、`foundational-thinking`、`redesign-from-first-principles`、`attack-the-premise`、`subtract-before-you-add`、`minimize-reader-load`、`outcome-oriented-execution`、`experience-first`、`exhaust-the-design-space`、`build-the-lever`
- **架构（6）**：`model-the-domain`、`boundary-discipline`、`type-system-discipline`、`make-operations-idempotent`、`migrate-callers-then-delete-legacy-apis`（仅限内部非冻结边界）、`separate-before-serializing-shared-state`
- **验证（5）**：`prove-it-works`、`fix-root-causes`、`sequence-verifiable-units`、`test-behavior-not-implementation`、`explain-the-number`
- **委派与元规则（3）**：`guard-the-context-window`、`never-block-on-the-human`（已收敛：仅限可逆本地探测）、`encode-lessons-in-structure`

### 3. 同级独立精选技能（`../<name>/SKILL.md`）
- **通用 VibeCoding 4 心法**：`in-your-own-words` · `reframe` · `sharpen` · `figure-it-out` · `benchmark-checklist`
- **工程防误伤与棘轮固坑**：`why` · `architect` · `blast-radius` · `interrogate` · `correct` · `no-prose` · `create-verification-skill` · `maintain-verification-skill`
- **进度同步与跨机留痕**：`ketchup` · `show-me-your-work`
