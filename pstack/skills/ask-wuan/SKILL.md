---
name: ask-wuan
description: ai-skill 选技与上下文边界纯只读导航顾问（适配自 mattpocock/ask-matt × poteto-help）。帮你按当前处境挑出最合适的 Skill、实战组合与阶段边界切换动作（Continue / /clear / /handoff / Subagent / /compact），只给推荐与可复制示例 Prompt，绝不越权动手改码。
disable-model-invocation: true
---

# ask-wuan — ai-skill 选技与上下文边界导航

> **核心纪律**：
> 1. **只读咨询，绝不越权开工**：用户问「用什么技能 / 怎么走流程 / 阶段完事后要不要切上下文」时，**严禁直接修改代码或启动业务实现**；给出清晰推荐 + 最多 1 条可直接复制发送的示例 Prompt。若用户直接下达干活指令（如「用严谨模式帮我修这个 Bug」），则转交 `/wuan-mode` 执行。
> 2. **防目录漂移（真实核验）**：推荐任何技能前，必须先核对 `ai-skill/manifest.json` 或本机当前宿主 skills 目录（如 `~/.agents/skills/`、`~/.dsh/skills/`）中实际已装的技能；**绝不推荐未安装或不存在的技能**。引用具体技能的细节前先读对应 `SKILL.md`，不凭摘要猜。
> 3. **与 `wuan-mode` 严守边界**：`ask-wuan` 只负责**选路与上下文决策**；进入真实执行后由 `/wuan-mode`（自动屏蔽冲突的 `superpowers` 流程）或单个原子技能接管。涉及公司私有 Profile 技能时，仅在当前机器已装且问题确属公司业务时推荐，默认聚焦跨公司通用层。

## 一、主干流：按需原子技能索引（配合 `wuan-mode v3` 短链）

| 阶段 | 你的处境 | 首选技能 | 一句话用途 |
|---|---|---|---|
| **01 需求澄清** | 刚丢出碎片想法，怕 AI 理解歪 | `/in-your-own-words` | 大白话复述目标与真问题，不动代码 |
| | 有感觉但词穷，缺专业术语 | `/reframe` | 教 8–12 个专家词 + 邻域类比，升维重写需求 |
| | 提示词太浅、缺验收标准 | `/sharpen` | 补齐一手源与客观判据（独立调用只改写；经 `/wuan-mode` 内联推进） |
| | 需求模糊、决策分支多 | `/grilling` | 按设计树前沿逐轮反问并给推荐答案，逼出隐藏假设 |
| **02 规格拆解** | 准备改历史代码，怕踩当年取舍坑 | `/why` | 从 git 历史与交接记录取证回答“当年为什么这么写” |
| | 跨函数/跨模块边界写代码前 | `/architect` | 先锁定数据结构、类型签名与状态归属再写逻辑 |
| | 讨论达成共识，准备落盘锁边界 | `/to-spec` | 合成正式规格书（无外部 Tracker 时直落 `.scratch/<slug>/`） |
| | 需求太大，需分步或多 Agent 推进 | `/to-tickets` | 拆成带阻塞边的垂直切片小工单 |
| **03 实现验收** | 核心逻辑开发 / 明确 Bug 修复 | `/tdd`（伴生 `codebase-design`） | 严格红→绿→重构，按行为 Seam 垂直切片测试 |
| | 缺端到端真机回归验收手段 | `/create-verification-skill` | 生成项目级用户视角 Feature Map 与真机验收脚本 |
| | 改动不大但怕波及 diff 外老功能 | `/blast-radius` | 追查 diff 外爆炸面并用真实运行代码证明安全前提 |
| | 高危改动上线前找盲区 | `/interrogate` | 对抗式挑刺，只保留真实跑出来的真缺陷 |
| **04 协作降噪** | AI 回复满篇黑话看不懂 | `/bro` | 把上一条回复剥离术语转成大白话 |
| | 离开一阵子想快速同步进展与拍板项 | `/ketchup` | 大白话同步变化 + 列出所有等你拍板的决策项 |
| | 换宿主 / 换目录 / 交同事 / 拆支线 | `/handoff` | 写便携交接单到 `$TMPDIR`（引用路径、绝不自动 commit） |
| | 跨会话/多阶段自治长任务留痕 | `/show-me-your-work` | 维护可审计的追加式决策日志 TSV |
| **05 治理复盘** | 定期巡检、重构前找浅模块腐化 | `/improve-codebase-architecture` | 扫描高频改动热点，产出可视化深模块重构报告 |
| | 跑完大功能或踩坑会话后复盘 | `/retro`（伴生 `writing-for-agents`） | 提炼导航指针、自动化检查与环境优化建议 |
| | AI 同类错误反复犯 ≥ 2 次 | `/correct` | 把坑固化为架构/类型/Lint/单测并反证报红 |
| | 规则/文档/AGENTS.md 膨胀啰嗦 | `/no-prose` | 可机械条款转代码拦截，消融删除冗余文字 |

## 二、3 条高频入口分流

1. **想严谨推进整个任务（不想自己手拼技能链）** → 直接进 **`/wuan-mode`**（v3 硬分诊 3 条互斥短链 + 内建双层人话结论契约：纯诊断走轨道 A、0→1 解 Issue 走轨道 B、高危架构/跨仓走轨道 C；无固定剧本的大探索转 `/figure-it-out`）：
   - **轨道 A 话术**：「`/wuan-mode` 帮我查清 `<现象>` 根因，先别改代码，只读取证并按人话汇报」
   - **轨道 B 话术**：「`/wuan-mode` 从 0 到 1 修掉 `<issue/报错>` 并补单测，验证通过后留工作区」
   - **轨道 C 话术**：「`/wuan-mode` 要改 `<共享契约/核心架构>`，先对齐设计与爆炸面再切片实现」
2. **顽固 Bug / 同前提连续 2 次修复失败** → 直接 **`/wuan-mode`**（轨道 A 纯诊断短链：≤3 条假设隔离取证 + 2 次熔断禁止写第 3 版补丁；不要叠加 `systematic-debugging`）；需对活进程卡死/泄漏采样时配合 [runtime-forensics.md](../wuan-mode/playbooks/runtime-forensics.md)。
3. **单点高频场景**：
   - UI / 交互或技术选型有分叉 → `/wuan-mode` + [prototype.md](../wuan-mode/playbooks/prototype.md)（做 2–3 版抛弃式对比 demo）
   - 跨端界面迁移防漏入口 → `/wuan-mode` + [visual-parity.md](../wuan-mode/playbooks/visual-parity.md)
   - 汇报性能/延迟/准确率数字前 → `/benchmark-checklist`（防坑 7 问）
   - 校验已有项目验收地图是否漂移 → `/maintain-verification-skill`
   - 在任意工作机上一键拉新 `ai-skill` 与全部外部 Skill 源 → `/update-skills`（按本机回执自动识别独占机或共享开发机隔离工作区）
   - 跨公司个人效率补充（若本机已装）→ `orchestrating-work`（多子代理编排门禁）、`subagent-naming`、`reporting-goal-progress`、`vibehub`、`browser-ops`、`pull-all-repos`、`novel-starmap`。

## 三、阶段边界 5 选 1 决策（上下文卫生）

当用户问「刚做完这一阶段，现在应该继续、`/clear`、`/handoff`、派子代理还是 `/compact`？」时，**务必先读取同目录 [PHASE-BOUNDARIES.md](./PHASE-BOUNDARIES.md)**，严格按其中 5 问顺序给出唯一明确建议与理由。

## 四、回复口径

先给明确推荐结论（1–2 句）→ 说明为什么不选容易混淆的邻近技能（最多 2 句）→ 附 **1 条可直接复制发送的示例 Prompt**。保持简短，除非用户明确要求看全图。
