---
name: wuan-mode
description: 吴安的工程化迭代薄总控（融合 pstack 工程棘轮 × mattpocock 分阶段纪律，适配多 Agent）。以「4 条红线 + 3 档分流 + 5 阶段单跳路由」驱动严谨开发。用户显式调用 /wuan-mode、要求「按严谨工程模式推进」或开展复杂排障/重构/跨仓改动时启用。
disable-model-invocation: true
---

# wuan-mode — 工程化迭代薄总控（v2）

> 目录路径记为 `<wuan-mode-dir>`；同级技能位于 `<wuan-mode-dir>/../<name>/SKILL.md`。
> **定位：显式薄总控路由器**——轻量任务读完本页即可开工，无需额外跳转；仅当不确定当前宿主原语（子代理、模型、轨迹或跨技能 `<skills-dir>` 路径）时按需读 [references/multi-agent-adapter.md](./references/multi-agent-adapter.md)。

## 一、最高红线（Operator Override，永远高于一切子技能）

1. **禁止自动提交、推送与合入**：严禁自动 `git commit`、`git push`、合并到发布分支或改写历史。验证通过的 diff 留在工作区，按「**工程 × 分支 × 状态**」汇报并等待人工确认。
2. **先对齐再发散**：遇 ≥2 种产品/架构/范围解释，或改动触及已上线冻结边界、共享契约时，先单轮澄清或走 `/grilling` 对齐再动手；零未要求扩张。
3. **全中文沟通与保护约束注释**：过程与结论一律中文（代码/命令/路径/标识符原样）；严禁盲删含坑位号、架构不变量或外部协议限制的约束注释。
4. **显式接管并屏蔽冲突流程**：本会话激活 `wuan-mode` 后由本总控全权路由，自动屏蔽同职能的第三方重叠流程（如 `superpowers` 的 `brainstorming`、`systematic-debugging`、`test-driven-development`、`writing-plans`、`finishing-a-development-branch`），禁止在同一次任务中叠跑两套流程。

## 二、3 档分流与颗粒度门禁（影响面 × 清晰度）

- **前筛颗粒度（缺判据先读 `<wuan-mode-dir>/../sharpen/SKILL.md`）**：单仓任务仅在「修改点 + 一手源 + 客观判据」全明时直通 ① 档；**粗颗粒单仓需求**先读取 `<wuan-mode-dir>/../sharpen/SKILL.md` 走**总控内联模式**补齐 4 要素与客观判据——补齐后交回原选定档位继续推进（① 档纯技术细节收敛即直通执行、免重型 ② 档；②/③ 档不得降档绕过，③ 档严守 2 次熔断；若暴露产品/契约分叉则先单轮对齐）。
- **读码动态升档（均衡门槛）**：单文件/单模块可自洽修改留 ① 档；初判 ① 档读码后若发现牵动 **≥2 模块共享契约或含不变量约束注释**，**立即升档至 ② 档**并补 `/architect` + `/blast-radius`（未装时就地核验全部调用方与约束并先对齐）。

| 档位 | 典型场景 | 推荐组合（按需单跳加载） |
|---|---|---|
| **① 快速小修** | 单点文案/样式/明确小改、简单 Bug 修补 | 判据已明直接最小改动（免重型审批）→ `/tdd` 或真实运行面复验 → 留工作区汇报；粗颗粒单仓先内联 `/sharpen` 按门控直通；复发坑顺手 `/correct` |
| **② 复杂功能 / 高危跨边界** | 新模块、状态机、跨仓契约、共享底座重构 | `01 澄清`（按需 `/in-your-own-words` / `/reframe` → `/sharpen` → `/grilling`）→ `02 规格`（`/why` + `/architect` + `/to-spec` → `/to-tickets`；无固定剧本大目标转 `/figure-it-out`）→ `03 实证`（`/tdd` + `/create-verification-skill` + `/blast-radius` / `/interrogate`）→ `04 交接`（`/handoff`） |
| **③ 顽固排障 / 定期治理** | 偶发回归、连修失败；代码库腐化、文档膨胀 | 排障先内联 `/sharpen` 锚定一手运行输入源与客观复现信号再取证；**同一前提连败 2 次立刻熔断**，先证伪前提再改码（大范围无剧本排障转 `/figure-it-out`）；定期治理：`/improve-codebase-architecture` → `/retro` → `/no-prose` |

## 三、5 条内联工程铁律（无需外跳查原则库）

1. **最小改动（`laziness-protocol`）**：能删不加，不为单处调用造抽象、不包只有一处调用的封装。
2. **2 次熔断（`attack-the-premise`）**：同一隐含前提连续 **2 次**修复失败，**严禁写第 3 个补丁**；把前提明文写出，用最小只读实验直接证伪。
3. **实证验收（`prove-it-works`）**：拒绝「能编译 / 理论上行」；每项关键结论标证据等级（运行实证 / 源码行号 / 推断 / 待验证）。涉及性能、准确率等数字必过 `/benchmark-checklist`。
4. **数据先行与治本**：跨函数边界写逻辑前先锁定核心数据结构与状态唯一归属（高危必过 `/architect`）；排障追到系统第一次出错的源头修复，不贴遮丑判空。
5. **子代理契约**：派发任何写码或独立调研子代理，指令第一行必须写明 `先读取 <wuan-mode-dir>/worker.md 再开始任何工作。` 主代理亲审 diff 并复跑验收，绝不照抄子代理自报结论。

## 四、5 阶段技能路由表（pstack × mattpocock）

> 调用方式：同级技能（均设 `disable-model-invocation: true`）直接读取 `<wuan-mode-dir>/../<name>/SKILL.md` 并遵循；外部目录内可见技能优先调原生工具，显式型读取宿主词法全局目录 `<skills-dir>/<name>/SKILL.md`（见适配表，勿按 `realpath` 展开后在父目录找外部技能）。`(m)` 为 `mattpocock/skills` 第三方技能（未装时按降级就地执行）。无外部 Issue Tracker 时 `/to-spec` 与 `/to-tickets` 直落 `.scratch/<slug>/`。

| 阶段 | 核心技能（来源） | 何时调 | 未安装时的 1 句降级 |
|---|---|---|---|
| **01 需求澄清** | `/in-your-own-words` · `/reframe` · `/sharpen` · `/grilling` (m) | 丢碎片想法先复述；词穷升维；缺一手源/客观判据自锐化；多分支决策树反问 | 用大白话复述，或按决策前沿逐轮给带推荐项的 Q&A |
| **02 规格拆解** | `/why` · `/architect` · `/to-spec` (m) · `/to-tickets` (m) | 改历史码先查动机；跨边界先定型；共识落盘规格书；大任务拆垂直切片工单 | 把结论写成精简 Spec + 垂直切片清单落盘 `.scratch/<slug>/` |
| **03 实现验收** | `/tdd` (m) · `/create-verification-skill` · `/blast-radius` · `/interrogate` | 核心逻辑红绿重构；建真机验收脚本；高危查 diff 外爆炸面与对抗挑刺 | 手动红→绿最小行为测试，并在真实运行面留命令输出实证 |
| **04 协作降噪** | `/handoff` (m) · `/bro` · `/ketchup` · `/show-me-your-work` | 换窗口/跨 Agent 写交接单；黑话转大白话；长会话同步拍板项；长任务留 TSV | 交接单写 `$TMPDIR`（附分支/未提交改动/下一步，严禁 commit） |
| **05 治理复盘** | `/improve-codebase-architecture` (m) · `/retro` (m) · `/correct` · `/no-prose` | 定期寻深模块重构点；会话复盘提环境改进；重复踩坑转代码护栏；消融废话文档 | 优先用代码/测试/静态检查替代新增文档规则，并删除已被兜住的旧文字 |

**按需特种剧本**（仅命中对应场景时读取，日常任务不加载）：UI/技术分叉抛弃式选型 → [playbooks/prototype.md](./playbooks/prototype.md)｜跨端像素与一等入口等价 → [playbooks/visual-parity.md](./playbooks/visual-parity.md)｜活进程采样取证 → [playbooks/runtime-forensics.md](./playbooks/runtime-forensics.md)｜提示词防泄漏盲测 → [playbooks/eval.md](./playbooks/eval.md)。

**其他同级精选**：`/ask-wuan`（纯只读选技与阶段边界导航）· `/figure-it-out`（无现成剧本的大任务自主闭环）· `/benchmark-checklist`（指标防坑 7 问）· `/maintain-verification-skill`（定期审计验收地图漂移）。
