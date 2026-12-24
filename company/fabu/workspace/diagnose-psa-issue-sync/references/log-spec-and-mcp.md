# 双端日志埋点字典与 `dev2` MCP 取证速查

> **工程定位**：本机源码 `/Users/wa/fabu/code/psa-issue-collector` · `dev2` 部署 `/home/wuan/psa-issue-collector` · Web 监控台 `http://192.168.3.52:8799/`  
> **Bridge 红线**：`syncer` 严禁在 `dev2` 本地磁盘或 `/tmp` 缓存 OSS 文件内容（`du -sh ~/.local/share/psa-issue-collector` 常态仅几十 KB 账本与日志）。

## 一、客户端（`client/`）埋点阶段字典

日志文件：`<PSAFieldIssues>/logs/client.log`（`client.log.1`, `client.log.2`，单文件上限 `2MB`）  
格式：每行 JSON（`{"ts":"YYYY-MM-DD HH:MM:SS","level":"INFO|WARN|ERROR","stage":"...","message":"..."}`）

| `stage` | 触发点 | 级别 | 关键字段与排查含义 |
|---|---|---|---|
| `startup` | 应用启动 (`main.rs`) | `INFO` / `ERROR` | 客户端版本、`上传通道就绪` 布尔值、本地记录数 |
| `settings` | 保存默认反馈人 (`commands.rs`) | `INFO` | 反馈人姓名变更（绝不记任何 Key） |
| `conn_test` | 点击「测试上传连接」 | `INFO` / `ERROR` | HEAD 耗时 `ms`、服务端 HTTP 状态或时钟偏差提示 |
| `paste_image` | 富文本粘贴截图 (`save_pasted_image`) | `INFO` / `ERROR` | 截图文件名、字节数或解码/落盘错误 |
| `claim_id` | 抢占远端唯一单号 (`claim_unique_remote_issue_id`) | `INFO` / `WARN` / `ERROR` | `.claim.json` 抢占尝试次数、同秒冲突顺延单号 |
| `upload` | 主上传流水线 (`upload_issue_to_oss`) | `INFO` | `rev`、`force_all`、待传/跳过附件数、总耗时 `total_ms` |
| `oss_multipart` | 8MB 分片并发 workers (`oss.rs`) | `WARN` / `ERROR` | 分片重试次数、`NoSuchUpload` 失效重建、最终失败分片号 |
| `upload_cancel` | 用户取消上传 | `WARN` | 手动中断标记 |
| `issue_submit` / `issue_update` / `draft_upload` | 提交 / 修订 / 重传结果 | `INFO` / `ERROR` | 对应 `issue_id`、版本号及失败原因 |
| `draft_save` | 存草稿 | `INFO` | `issue_id`、场景、环境或修订号 |
| `detach_file` | 详情页附件 `✕` 直删 | `INFO` / `ERROR` | 先更新远程清单、再 `DELETE` OSS 对象结果 |
| `append` | 追加补充记录/补传附件 | `INFO` / `ERROR` | `issue_id`、`seq`、附件数、耗时 `elapsed_ms` |

## 二、公司侧同步器（`syncer/`）埋点与状态文件

- 轮转日志：`~/.local/share/psa-issue-collector/syncer.log`（`5MB × 3`）
- 状态快照：`~/.local/share/psa-issue-collector/status.json`（每轮实跑结束后原子覆盖）
- 状态库：`~/.local/share/psa-issue-collector/state.db`（`synced_issues` / `synced_events` / `synced_attachments`）

| Logger 名称 | 关键事件内容 | 排查用途 |
|---|---|---|
| `psa_syncer.scanner` | `waiting missing file=...` / `waiting incomplete file=... expected= actual=` / `skip unsafe rel_path=...` / `scan_issues ready= skipped= elapsed_ms=` | 判断为何 `/psa/psa-issues` 下某目录未被扫描入单 |
| `psa_syncer.ones` | `ones_api <METHOD> <PATH> status= elapsed_ms=`、`http=... detail=...`、`unreachable err=...`、`find_user matched/miss` | 判断 ONES 连通、鉴权、字段校验与指派人匹配 |
| `psa_syncer` | `created ONES issue ...`、`updated ONES issue ...`、`attachment upload failed ...`、`sync pass: {... elapsed_ms}` | 汇总每轮同步产出的工单、附件重试与总耗时 |

## 三、统一脱敏规则（两端对齐）

所有日志及 `status.json` 错误文本均经过正则/字符扫描脱敏：
- 阿里云 AccessKey：`LTAI[A-Za-z0-9]{8,}` → `LTAI****`
- ONES PAT：`CN-...-pat_...` / `pat_[A-Za-z0-9]{8,}` → `CN-****` / `pat_****`
- 请求头/URL 签名：`Bearer ...`、`Authorization: ...`、`OSSAccessKeyId=`、`Signature=`、`SecurityToken=` → `****`

## 四、JumpServer MCP（`psa-hub-jumpserver-ro`）常用只读调用示例

1. **查看同步快照**：
   `jms_read_file(asset="dev2", path="/home/wuan/.local/share/psa-issue-collector/status.json", start_line=1, max_lines=200)`
2. **检索 `syncer.log` 报错或指定单号**：
   `jms_read_file(asset="dev2", path="/home/wuan/.local/share/psa-issue-collector/syncer.log", pattern="ERROR", max_lines=120)`
   `jms_read_file(asset="dev2", path="/home/wuan/.local/share/psa-issue-collector/syncer.log", pattern="PSA-20261221-", max_lines=120)`
3. **核对定时任务与磁盘挂载目录**：
   `jms_exec(asset="dev2", command="crontab -l")`
   `jms_list_dir(asset="dev2", path="/psa/psa-issues")`
   `jms_exec(asset="dev2", command="ls -la /home/wuan/.local/share/psa-issue-collector")`
