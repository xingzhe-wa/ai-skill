---
tags: [fms-splunk-query]
max_turns: 15
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Bash]
---

今天线上有批车莫名其妙被切到 TN 模式了，帮我查下 Splunk，统计今天一共切了多少次 TN、分别是什么入口（人工 UI、FMDS 还是自动切回）谁操作的，再给一条查单车遥控指令有没有收到车端回执的 SPL。
