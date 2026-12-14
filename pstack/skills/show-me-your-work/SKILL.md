---
name: show-me-your-work
description: 为长任务、多阶段改造或跨机/跨会话交接维护一份可审计的追加式决策日志 TSV（时间、阶段、决策、原因、实证指针、结果），配套 scripts/log.sh 安全追加脚本。用户调用 /show-me-your-work 或开展跨会话/多阶段自治工作时启用。
disable-model-invocation: true
---

# Show Me Your Work — 可审计的追加式决策日志（TSV）

在长周期或多阶段工作中，维护一份单一权威的 TSV 决策轨迹，让人类或下一任接手 Agent 一眼看懂每一步为什么这么选、凭什么相信它没问题。

## 1. 格式与列定义

复制 [references/decision-log-template.tsv](./references/decision-log-template.tsv) 作为表头，每行一条决策，单元格严格单行，证据只写指针不写长段 prose：
- `ts`：UTC ISO8601 时间戳；
- `phase`：阶段或工作流名（新会话/接手 Agent 首次追加已有日志时，首行用 `start` 标注本轮接手起点与身份）；
- `decision`：一句话说清选了什么或做了什么；
- `why`：大白话原因；
- `evidence`：可查证的指针（commit SHA、`file:line`、产物/截图/脚本路径、命令退出状态）；
- `result`：简洁终态（如 `tests green`、`reverted`、`INCONCLUSIVE`、`open`）。

## 2. 追加记录方法

优先使用配套脚本（自动写表头、去换行/制表符、并防表格公式注入）：

```bash
<show-me-your-work-dir>/scripts/log.sh <logfile> <phase> <decision> <why> <evidence> <result>
```

- **记什么**：只记决策分叉、阶段验收点、推翻/回滚及其诱因、阻塞项、新增护栏；不记琐碎文件读取；
- **默认存放**：工作区内临时产物（如 `decisions.tsv` 或 `.audit/<task-slug>.tsv`，默认不入 git，除非需要随交接包留档）；
- **只追加不篡改**：发现先前判断错误，不回改旧行，而是追加一条新行显式覆盖并说明原因。

## 3. 交回前自检

汇报前对照本轮真实执行情况核对新增行：
- 每一行的 `evidence` 指针都真实存在且能支撑其宣称；
- 重要转向或放弃过的方案没有漏记；
- 在回复末尾附简短「**待关注提醒（Attention）**」，诚实标出证据偏弱、跳过的验证或潜在风险点（无则写「无特别风险」）。
