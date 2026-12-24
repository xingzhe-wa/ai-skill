---
name: diagnose-psa-issue-sync
description: psa-issue-collector 双端（客户桌面客户端 + dev2 syncer -> ONES）日志埋点规范与 MCP 只读故障诊断指南。当用户反馈问题未同步到 ONES、附件缺失、cron 未跑、上传报错，或需要用 JumpServer MCP（psa-hub-jumpserver-ro）捞取 dev2 日志/status.json/目录状态排查异常时激活。
---

# Diagnose `psa-issue-collector` — 双端埋点规范与 `dev2` MCP 只读诊断 Runbook

> **权威工程位置（勿忘）**：
> - **本机源码仓**：`/Users/wa/fabu/code/psa-issue-collector`（含 `client/` 桌面端、`syncer/` 同步服务、`scripts/deploy_dev2.sh`）
> - **`dev2` 部署位置**（`192.168.3.52`，用户 `wuan`）：`/home/wuan/psa-issue-collector`
> - **OSS 只读挂载点**：`/psa/psa-issues`（`mount.ossfs2 fabu-psa /psa -o ro,...`）
> - **只读 Web 监控台**：`http://192.168.3.52:8799/`（若仅绑定 `127.0.0.1` 则走 `ssh -L 8799:127.0.0.1:8799 dev2`）
> - **只读诊断通道**：`psa-hub-jumpserver-ro` MCP（`jms_read_file` / `jms_list_dir` / `jms_exec`）

---

## 零、架构铁律：`dev2` Syncer 只是无状态 Bridge（严禁缓存 OSS 数据）

1. **禁止落地缓存 OSS 内容**：`dev2` 上的 `psa_syncer` 只是 `/psa/psa-issues`（OSS 只读 FUSE 挂载）到 ONES 的**只读桥接服务（Bridge）**，绝对不允许把 OSS 原始附件、截图、`issue.json` 或工单正文复制/下载/缓存到 `dev2` 本地磁盘或 `/tmp`。
   - `≤20MB` 小附件：从 `/psa/psa-issues/...` 按需读入内存，直接 multipart POST 到 ONES 后立即释放；
   - `>20MB` 大附件：不读取文件内容，仅通过 `stat` 校验大小完整后将 `/psa/psa-issues/...` 只读路径写入 ONES 工单描述；
   - `state.db` / `status.json`：仅保存单号映射、幂等元数据与统计计数（KB 级），不存正文与附件二进制。
2. **排查时顺手核查零缓存空间水位**：
   `jms_exec(asset="dev2", command="du -sh /home/wuan/psa-issue-collector /home/wuan/.local/share/psa-issue-collector /home/wuan/.config/psa-issue-collector")`
   - 正常值：代码目录 `~350KB`、数据目录 `<1MB`（日志轮转上限 `5MB×3`）、配置目录 `~12KB`；若数据目录异常涨到数 MB/GB，须立刻排查是否误增了本地缓存或临时拷贝。

---

## 一、异常诊断标准流程（先查 `dev2` 心跳与状态，再查日志与目录屏障）

接到任意「现场提单没进 ONES / 附件没传上去 / 报错 / 修订没更新」反馈后，按以下 **6 步证据链** 自顶向下定位，禁止靠猜：

### 第 1 步：捞取 `dev2` 最近同步状态快照（`status.json`）
优先用 `jms_read_file` 直接读取 `syncer` 每轮自动更新的原子状态文件（无须跑复杂 SQLite 命令）：
- `asset`: `"dev2"`
- `path`: `"/home/wuan/.local/share/psa-issue-collector/status.json"`
- `start_line`: `1`, `max_lines`: `200`

核对关键字段：
- `updated_at`：是否在最近 1–2 分钟内刷新（判断 cron 是否活着）；
- `last_pass`：`issues_scanned` / `issues_created` / `issues_updated` / `events_synced` / `errors` / `elapsed_ms`；
- `recent_errors`：直接暴露最近失败的 `issue_id`、`stage`（`create_issue` / `update_issue` / `add_comment`）与脱敏错误信息；
- `counts` & `issues[]`：核对对应 `PSA-...` 单号是否已建入 ONES（`ones_display_id` / `ones_url` / `synced_revision` / `failed_attachments`）。

### 第 2 步：核对 `crontab` 与进程执行日志（`syncer.log` / `cron.stdout.log`）
若 `status.json` 不存在或 `updated_at` 停滞：
1. 调用 `jms_exec(asset="dev2", command="crontab -l")` 确认 `* * * * * ... run_dev2.sh cron-once ... # psa-issue-collector-syncer` 是否存在；
2. 调用 `jms_read_file(asset="dev2", path="/home/wuan/.local/share/psa-issue-collector/syncer.log", start_line=1, max_lines=200)` 查看完整运行日志（可加 `pattern="ERROR"` 或 `pattern="<issue_id>"` 精确过滤）；
3. 若 `syncer.log` 无更新，查看 cron 标准输出：
   `jms_read_file(asset="dev2", path="/home/wuan/.local/share/psa-issue-collector/cron.stdout.log", start_line=1, max_lines=120)`。

### 第 3 步：核对 `/psa/psa-issues` OSS 挂载目录与提交屏障
若 `status.json` 显示 `issues_scanned` 未包含目标单号，常见原因是**未通过 `scanner.py` 完整性屏障**或**客户端未提交最终 `issue.json`**：
1. 列出对应日期目录：
   `jms_list_dir(asset="dev2", path="/psa/psa-issues/<YYYY-MM-DD>")`
2. 列出目标问题目录：
   `jms_list_dir(asset="dev2", path="/psa/psa-issues/<YYYY-MM-DD>/<issue_id>")`
   - 若只有 `.claim.json` 而无 `issue.json`：说明客户端抢号后中途断开/取消，尚未完成提交；
   - 若有 `issue.json`，读取内容：
     `jms_read_file(asset="dev2", path="/psa/psa-issues/<YYYY-MM-DD>/<issue_id>/issue.json", start_line=1, max_lines=200)`
   - 再列出 `files/` 核对实际文件大小与 `issue.json` 中每个 `size_bytes` 是否严格一致（`ls -la` 可通过 `jms_exec(asset="dev2", command="ls -la /psa/psa-issues/<YYYY-MM-DD>/<issue_id>/files")` 查看）。
3. 检查 `syncer.log` 中 `psa_syncer.scanner` 的 `waiting missing file=...` / `waiting incomplete file=... expected=... actual=...` / `skip unsafe rel_path=...` 日志定位具体缺漏或未落盘文件。

### 第 4 步：核对 ONES API 调用与账号匹配日志
若 `scanner` 已扫描就绪但 `create_issue` / `update_issue` / `attachment` 报错，在 `syncer.log` 搜索 `psa_syncer.ones` 与目标 `issue_id`：
- `ones_api POST /project/issues http=400/401/403`：
  - `401`：`ones.token`（PAT）失效或未生效；
  - `400`：目标项目（默认 `国际版FMS` `U2Cb4ypoTJan39yz` / `问题记录` `7gUs1Poc`）存在未满足的必填自定义字段；
- `find_user miss reporter=... fallback_default=False`：现场反馈人姓名未匹配到 ONES 账号且未设置 `ONES_DEFAULT_USER_ID`；
- `attachment upload failed ...`：确认是否仅小附件（`≤20MB`）失败并写入 `failed_attachments`（下轮自动重试），`>20MB` 附件仅附 `/psa/psa-issues/...` 路径。

### 第 5 步：对照客户桌面端只读日志
若 `/psa/psa-issues` 下根本没有对应目录或 `.claim.json`：
- 请现场人员点击桌面客户端顶栏红色/绿色「日志」胶囊按钮 → 「复制全部异常」（或鼠标划选异常行发回）；
- 对照下表 `client/` 阶段埋点（`conn_test` / `claim_id` / `oss_multipart` / `upload` / `issue_submit` / `detach_file` / `append`）定位现场网络、系统时钟偏差（`>720s`）、RAM Key 权限（HTTP 403）或磁盘文件变更异常。

### 第 6 步：严禁违禁动作
- `psa-hub-jumpserver-ro` 严禁读取或打印 `~/.config/psa-issue-collector/syncer.env`、任何 `pat_` / `LTAI` 密钥；
- 严禁写入或修改 `/psa/` 下任意文件，严禁在 `dev2` 上对 OSS 数据做本地复制、下载或缓存；
- 需要修改代码或配置时，只在本机权威仓库 `/Users/wa/fabu/code/psa-issue-collector` 改动、跑完 `bash .agents/skills/verify-psa-issue-collector/scripts/drive_e2e.sh` 并经用户确认后再提交和发布到 `dev2:/home/wuan/psa-issue-collector`。

---

## 二、双端日志埋点与脱敏规范（详细字段见 [references/log-spec-and-mcp.md](./references/log-spec-and-mcp.md)）

- **客户端（`client/src-tauri/src/logger.rs`）**：`<data_root>/logs/client.log`，`2MB × 3` 滚动 JSONL，统一经 `redact_secrets()` 掩码后落盘与展示；前端顶栏「日志」胶囊根据 `error_count > 0` 自动切换绿色/红色。
- **同步器（`syncer/psa_syncer/`）**：`~/.local/share/psa-issue-collector/syncer.log`，`5MB × 3` 滚动日志 + `SecretRedactFilter` 全局脱敏，每轮同步原子刷新 `~/.local/share/psa-issue-collector/status.json`。
- **新增代码铁律**：任何新增网络请求、文件屏障判断或后台任务阶段，必须补充带耗时（`elapsed_ms`）、阶段名（`stage`）、业务单号（`issue_id`）及脱敏错误摘要的结构化日志，严禁直接拼接明文 Token / AccessKey / Signature。
