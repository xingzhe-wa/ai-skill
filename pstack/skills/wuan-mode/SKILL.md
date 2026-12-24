---
name: wuan-mode
description: 吴安的工程化迭代薄总控（v3）。以「4 条红线 + 内建双层人话结论契约 + 3 条互斥确定性短链（Diagnose / Issue-to-Diff / High-Risk）」驱动专注高效的排障与开发。用户显式调用 /wuan-mode、要求「按严谨工程模式推进」或开展复杂排障/重构/跨仓改动时启用。
disable-model-invocation: true
---

# wuan-mode — 工程化迭代确定性短链总控（v3）

> 目录路径记为 `<wuan-mode-dir>`；同级技能位于 `<wuan-mode-dir>/../<name>/SKILL.md`。
> **核心原则**：90% 的排障与 0→1 解 Issue 读完本页即可**零外跳开工**；仅当不确定当前宿主原语（子代理、模型、轨迹或 `<skills-dir>`）时按需读 [references/multi-agent-adapter.md](./references/multi-agent-adapter.md)。

## 一、最高红线（Operator Override，永远高于一切子技能）

1. **禁止自动提交、推送与合入**：严禁自动 `git commit`、`git push`、合并到发布分支或改写历史。验证通过的 diff 留在工作区，按「**工程 × 分支 × 状态**」汇报；需要用户确认是否提交、推送、部署或处置工作区改动时，**必须同回合调用宿主结构化提问工具**（Antigravity 用 `ask_question`，其余见 `multi-agent-adapter.md`，推荐项置顶标 `(Recommended)`），严禁只发纯文本问句。
2. **先对齐再发散**：遇 ≥2 种产品/架构/范围解释，或改动触及已上线冻结边界、共享契约时，先单轮澄清（或读 `<wuan-mode-dir>/../grilling/SKILL.md` 用结构化提问工具逐轮收口）再动手；零未要求扩张。严禁只发文字选项或只留“下面开始对齐”就结束回合。
3. **全中文沟通与保护约束注释**：过程与结论一律中文（代码/命令/路径/标识符原样）；严禁盲删含坑位号、架构不变量或外部协议限制的约束注释。
4. **显式接管并屏蔽冲突流程**：本会话激活 `wuan-mode` 后由本总控全权路由，自动屏蔽同职能的第三方重叠流程（如 `superpowers` 的 `brainstorming`、`systematic-debugging`、`test-driven-development`、`writing-plans`、`finishing-a-development-branch`），禁止叠跑两套流程。

## 二、内建双层人话输出契约（Default Output Contract）

**所有诊断结论、阶段汇报与最终交付，第一遍就直接遵守双层结构（把 `/bro` 去黑话原则内建进出口，绝不等用户看不懂再手动返工）：**

1. **第一层｜人话结论（置顶，3–6 句）**：像人与人当面说事一样，直接说清「发生了什么 / 真正原因是什么 / 改了什么或下一步怎么选」。开头**严禁堆砌原始日志、长堆栈或一串类名**；必须保留的专业词当场附 1 句大白话解释。
2. **第二层｜技术证据附录（置底，精炼）**：精确 `file:line`、复现或验收命令、真实输出摘要与证据等级（运行实证 / 源码 / 推断 / 待验证）。

## 三、任务原型硬分诊（3 条互斥确定性短链）

接到任务第一秒只做一次单选入轨，**选定后按该轨道 3–4 个刚性步骤推进，禁止跨轨从菜单里自由挑技能**。明确报错或明确 Issue **0 热身直通**，不再强制先外跳读 `/sharpen`（仅当需求极模糊、缺客观判据时才读 `<wuan-mode-dir>/../sharpen/SKILL.md` 内联补齐 4 要素）。

### 轨道 A｜纯诊断短链（`Diagnose` — 只读取证，默认不改码）
- **典型话术**：「`/wuan-mode` 帮我排查一下为什么这里一直超时，先别改代码」「`/wuan-mode` 查下昨天报错根因并讲人话给我听」「`/wuan-mode` 同一个 bug 修两次都没好，帮我停下来证伪原因」
1. **立假设（≤3 条排序）**：先写下最可能的 1–3 个可证伪原因，按「排除面最大 / 成本最低」排序；每次查码或查日志必须明确它在证伪哪一条，严禁无假设乱逛。
2. **上下文隔离取证（Forensic Context Isolation）**：单份日志 >200 行或跨 ≥3 文件广搜，**优先派只读子代理**（首行读 `worker.md`）返回提纯证据，主窗口只维护「假设表 × 证伪结果」；同一前提连败 2 次立刻熔断，改证伪前提。
3. **双层人话交付**：按第二节输出人话根因与修复建议，技术证据沉底（活进程采样按需读 [playbooks/runtime-forensics.md](./playbooks/runtime-forensics.md)）。

### 轨道 B｜0→1 一站式解 Issue 短链（`Issue-to-Diff` — 默认主力轨）
- **典型话术**：「`/wuan-mode` 帮我从 0 到 1 修掉这个 issue 并补单测」「`/wuan-mode` 给接口加一个分页参数并自测通过」「`/wuan-mode` 按这个报错日志定位并做最小修复，改动留工作区」
1. **首信号定位（TTFS）**：1 轮并行读码/最小复现锁定根因与修改面；若暴露 ≥2 种产品/契约分叉，先用 3 句人话报定位并单轮拍板；无分叉直接进入第 2 步（若读码发现牵动 ≥2 模块共享契约或含不变量约束注释，立即升入轨道 C）。
2. **最小改动 + 真实运行面自证**：追首次出错源头做最小修复，并在真实运行面验证（核心逻辑优先 `/tdd` 红→绿，其余跑最小复现/回归命令）。
3. **双层人话交付**：第一层人话讲清「改了哪、为什么这么改、测出什么结果」，第二层附「工程 × 分支 × 状态」与验证输出，diff 留工作区等确认。

### 轨道 C｜高危架构 / 跨仓短链（`High-Risk`）
- **典型话术**：「`/wuan-mode` 我们要把旧调度器拆成状态机并改公共协议，先对齐设计再动手」「`/wuan-mode` 这个模块要重构且影响多个下游仓，先查爆炸面再做」「`/wuan-mode` 跨端契约要改，先出规格再切片实现并用对抗挑刺验收」
1. **单轮对齐**：用 `pstack` 版 `/grilling`（结构化提问工具）收敛决策树；改历史代码先 `/why` 查当年取舍。
2. **定型与爆炸面**：`/architect` 锁数据结构与状态归属（大任务按需 `/to-spec` → `/to-tickets`，无外部 Tracker 直落 `.scratch/<slug>/`）+ `/blast-radius` 查 diff 外影响面。
3. **切片实证与对抗挑刺**：按垂直切片 `/tdd` 实现，高危改动上线前过 `/interrogate` 对抗审查（无现成剧本的大目标转 `/figure-it-out`）。
4. **双层人话交付 / 交接**：按第二节输出结论与验证结果；需跨窗口/跨机再出 `/handoff`。

## 四、5 条内联工程铁律（无需外跳）

1. **最小改动（`laziness-protocol`）**：能删不加，不为单处调用造抽象、不包只有一处调用的封装。
2. **2 次熔断（`attack-the-premise`）**：同一隐含前提连续 **2 次**失败，**严禁写第 3 个补丁**；把前提明文写出，用最小只读实验直接证伪。
3. **实证验收（`prove-it-works`）**：拒绝「能编译 / 理论上行」；关键结论标证据等级，性能/准确率数字必过 `/benchmark-checklist`。
4. **数据先行与治本**：跨边界写逻辑前先锁数据结构与状态唯一归属；排障追到系统第一次出错的源头修复，不贴遮丑判空。
5. **子代理契约**：派发任何写码或独立调研子代理，指令第一行必须写明 `先读取 <wuan-mode-dir>/worker.md 再开始任何工作。` 主代理亲审 diff 并复跑验收，绝不照抄子代理自报结论。

## 五、按需渐进式披露索引（日常不加载，仅显式点名或触发命中时单跳）

> 同级技能读 `<wuan-mode-dir>/../<name>/SKILL.md`；第三方 `(m)` 技能读宿主全局目录 `<skills-dir>/<name>/SKILL.md`（未安装时就地按同语义执行，不阻塞）。

- **需求澄清**：`/in-your-own-words`（复述目标）· `/reframe`（术语升维）· `/sharpen`（极模糊任务补齐 4 要素）
- **治理复盘**：`/improve-codebase-architecture` (m) · `/retro` (m) · `/correct`（重复坑固化代码护栏）· `/no-prose`（文档消融）
- **协作与验收**：`/bro`（极端情况事后重写）· `/ketchup` · `/handoff` (m) · `/show-me-your-work` · `/create-verification-skill` · `/maintain-verification-skill` · `/ask-wuan`
- **特种剧本**：抛弃式选型 → [playbooks/prototype.md](./playbooks/prototype.md)｜跨端等价 → [playbooks/visual-parity.md](./playbooks/visual-parity.md)｜活进程采样 → [playbooks/runtime-forensics.md](./playbooks/runtime-forensics.md)｜提示词盲测 → [playbooks/eval.md](./playbooks/eval.md)
