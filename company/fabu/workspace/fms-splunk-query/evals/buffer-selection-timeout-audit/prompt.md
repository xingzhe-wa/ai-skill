---
tags: [fms-splunk-query]
max_turns: 15
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Bash]
---

最近测试环境（test-fabu-fms）老有车去 buffer 选位失败或超时，帮我写一套 Splunk 语句：先全量统计哪些车选 buffer 失败次数最多，再给一条单车从 call in 到选 buffer 请求/响应的链路追踪语句。
