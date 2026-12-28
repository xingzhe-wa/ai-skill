---
name: grill-me
description: 围绕方案或设计进行设计树追问直至完全对齐。路由到 pstack 版 grilling（强制使用宿主结构化提问工具如 ask_question / AskUserQuestion，禁止只发纯文本问句）。用户调用 /grill-me 或在消息中提到 grill-me 时启用。
disable-model-invocation: true
---

# grill-me — 设计树结构化追问入口

立即读取并严格执行同级技能 [grilling/SKILL.md](../grilling/SKILL.md)：

- **必须调用当前宿主的结构化提问工具**（Antigravity 用 `ask_question`，其余宿主见 [multi-agent-adapter.md](../ask-wuan/references/multi-agent-adapter.md)），把推荐项放在第一位并标 `(Recommended)`；
- 查清事实后以 **`0` 字正文或 `≤120` 字极简过渡**直接调用结构化提问工具，禁止先写长段调研总结加悬空冒号；
- **严禁**退化为纯文本 `AskUserQuestion` 报错、纯文本 `❓ Q1` 列表，或只写一句「下面开始逐一对齐」就结束回合。
