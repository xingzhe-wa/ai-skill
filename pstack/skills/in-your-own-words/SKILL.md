---
name: in-your-own-words
description: 开工前让 AI 用大白话复述它理解的用户目标与要解决的真问题，不动代码；若需求仍模糊则引导反追问挖出隐性经验。用户调用 /in-your-own-words 或要求「先用你自己的话复述一遍」时启用。
disable-model-invocation: true
---

# In Your Own Words — 先对齐目标，再动手

本轮保持**严格只读**，不写代码、不改文件：

1. **用大白话复述**：清晰说明你理解的「用户真正想要的结果（Goal）」和「背后要解决的核心问题（Problem）」，以及这次明确**不做**的范围边界（若需转入反追问，复述与假设总计压在 `≤120` 字内，用 1–2 句短句呈现）。
2. **暴露隐含假设**：把用户没明说、但你默认假定的前提条件与验收标准摆到台面上，方便用户立刻纠偏。
3. **模糊即当轮反追问**：如果用户的描述存在 ≥2 种不同理解、隐含前提待确认，或用户显式要求继续 `grill-me` / `grilling` 对齐，**绝不空手收尾，也绝不硬猜**——**在当前回合内**直接读取并执行 [grilling/SKILL.md](../grilling/SKILL.md)，紧接极简复述（`≤120` 字，不写长篇大论也不写悬空过渡冒号）直接通过当前宿主的结构化提问工具（Antigravity 用 `ask_question`，其余见 [multi-agent-adapter.md](../ask-wuan/references/multi-agent-adapter.md)）当场发出首批 1–4 个前沿决策问题（推荐项放第一并标 `(Recommended)`），等目标完全对齐后再进入实现。严禁只写一句「下面开始逐一对齐」就结束回合。
