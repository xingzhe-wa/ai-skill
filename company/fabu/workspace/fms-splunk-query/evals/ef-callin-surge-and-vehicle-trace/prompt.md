---
tags: [fms-splunk-query]
max_turns: 15
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Bash]
---

PSA LIVE 环境想观察 IGV 在 End Feed 区域的装卸作业是否出现异常激增，按一次 call in 算一次（双箱不能拆两条）。请给我全量统计与明细的 Splunk 语句，外加锁定单个车号查清场和选贝全链路的 Splunk 语句。
