---
name: wuan-auto-dev
description: wuan 个人每日云控端 ONES 工单自动巡航与本地强模型开发交付工作流——全本地零配置：前置内网/VPN 4 项硬检与上游 ones-issue-analysis（ones-learn）定时同步 → 直接拉取「负责人=wuan、状态=待处理」工单并读 ONES 评论区定性（含台账防重）→ 未定性单直接在本机走 issue-workflow 定性 → 确认为云控缺陷则在本地隔离编码/单测/产出沉淀文档/推开发分支前强制 squash 成 1 个合规提交/远程构镜像/E2E 验绿/交付闸门 → 三绿全过自动合入测试分支并直改 ONES「已提测」+ 独立企微机器人私信推送改动服务与模块明细。触发词："跑一遍 wuan-auto-dev"、"巡航待处理工单"、"自动处理我的云控单"、"扫描我名下的待处理单"。
---

# wuan-auto-dev（全本地零配置 · 云控单自动开发交付编排）

> **核心分工**：完全本地驱动，日常扫单/分析/编码/E2E 全流程零配置。本机专属企微智能机器人仅用于提测成功后发私信汇报（单独 Bot ID，绝不与 K8s `psa-pipeline` 冲突）。
> **三绿例外授权边界**：本 Skill 获得用户明确例外授权——**仅当**「单测绿 + 真 E2E 验绿 + `deliver-check` 零红灯」三者全部满足时，允许按仓规范压缩单提交、合入目标测试分支并直接流转 ONES「已提测」且发企微私信；其它任何场景一律停在开发分支并汇报。

---

## 固定作业流（严格按序执行）

### Step 0：内网 4 项硬检与上游 `ones-learn`（`ones-issue-analysis`）定时同步

```bash
AUTO="python3 /Users/wa/fabu/code/.agents/skills/wuan-auto-dev/scripts/auto_dev.py"
$AUTO preflight
$AUTO sync-upstream --min-interval-hours 12
```

- `preflight` 仅探测 4 项内网连通性（`ones` / `ones_token_api` / `gitlab` / `remote_build_ssh`），任一项失败**立刻停止**并提示修复 VPN；
- `sync-upstream` 自动安全拉取 `fms/ones-issue-analysis`（工作区有未提交改动时跳过 pull 不覆盖）并检查与 `fms-server` 的规则/内核漂移（`fms-server` 干净时可加 `--apply-fms` 自动对齐）；
- 若尚未绑定本机专属企微机器人：先 `$AUTO init-config` 生成 `~/.config/wuan-auto-dev/config.json`（`0600`）填入 `wecom_bot_id` / `wecom_bot_secret`，然后手机给该机器人发任意一句私聊并运行 `$AUTO listen-dm` 自动写入 `wecom_dm_userid`。

### Step 1：拉取 `wuan` + `待处理` 云控单并读 ONES 评论区定性（每日限 1–2 单）

```bash
$AUTO scan --assignee wuan --status 待处理 --limit 2
```

- 默认直接解析 ONES 描述与评论区；已处理工单同时同步保存在 Skill 目录可读台账 [PROCESSED_TICKETS.md](PROCESSED_TICKETS.md) 与 `~/.local/state/wuan-auto-dev/ledger.json`（双向同步）：**自动跳过** `DP问题记录`、已关闭（`CLOSED`）、已交付（`DELIVERED`）、人工挂起（`WAIT_HUMAN`）、连续失败 `>=2` 次熔断单（`SKIP_CIRCUIT_OPEN`）、已定性非云控单（`SKIP_NON_CLOUD`），以及评论条数未增长的缺料单（`SKIP_NEEDS_EVIDENCE`，有新回复时自动重开）；
- **单号定向重新验收**：若要对任意已处理过的单号重新检查/重验（例如客户补了材料或你想重新跑一遍）：
  ```bash
  $AUTO recheck CPYF10-278602               # 重置为 RECHECK_PENDING 并保留原结论备注，随后可用 scan 或 pull-logs 重验
  $AUTO recheck CPYF10-278602 --pull-logs   # 重置同时强制重拉最新附件至 /Users/wa/ones-attachments/
  ```
- 只挑清单中标注 `*` 的 Top 1–2 单顺次推进；若无可推进单据，输出汇总简报结束本轮。

### Step 2：未定性单（`NEED_DIAG`）本机直接分析定性（有附件日志必拉硬门禁）

对于 `scan` 判为 `NEED_DIAG` 的单据，直接在本机复用 [issue-workflow](../issue-workflow/SKILL.md) 定性，并严格遵守以下铁律：
1. **有附件日志必拉至 `/Users/wa/ones-attachments/<slug>/`**：
   ```bash
   $AUTO pull-logs <KEY>
   ```
   - `pull-logs` 会自动把 `issues/fms/<slug>/attachments` 软链到 `/Users/wa/ones-attachments/<slug>/`，并全量拉下工单截图、压缩包与日志（默认 `--max-mb 500 --include-unknown-size`），所有实体大文件统一保存在 `/Users/wa/ones-attachments/` 下便于集中清理；
   - 若工单仍需刷新元数据 / 走完分诊预检，再接 `issue_cli.py triage <KEY>` → `precheck <KEY>` 并阅读 `notes/ones-desc.md`；
2. **禁止跳过附件日志臆测结论**：只要 `pull-logs` 拉出的附件中存在任何日志/压缩包（如 `.json` / `.log` / `.zip` / `.csv`），**必须流式解析对应时间窗口报文并与本地仓源码逐行互证后**，才允许下定界结论或执行 `ledger mark <KEY> SKIP_NON_CLOUD` / `SKIP_NEEDS_EVIDENCE` / 进入 Step 3；
   - **确认为真实未修复云控代码缺陷** → 无缝进入 Step 3；
   - **确认为非云控 / 协议预期 / 客户已回复恢复** → `$AUTO ledger mark <KEY> SKIP_NON_CLOUD --note "<附日志时间戳+源码锚点>"` 收口；
   - **缺关键现场日志（或日志未覆盖触发时间窗）** → `$AUTO ledger mark <KEY> SKIP_NEEDS_EVIDENCE --discussions <当前评论数> --note "<实测时间覆盖与缺口>"` 收口（下次评论增加会自动重开）。

### Step 3：隔离编码、沉淀文档、压缩单提交与 E2E 验绿（复用 `issue-workflow`）

按 [issue-workflow](../issue-workflow/SKILL.md) 对每张 `READY_DEV` 单依次执行：
1. 若 Step 2 尚未拉单，先 `hydrate` → `triage` → `precheck` → `analysis.md` → `check-analysis` → `auto-decide`（**`precheck` 命中 `origin/master` 已有修复，或有真 `❓` 歧义，立刻停人并 `ledger mark <KEY> WAIT_HUMAN`**）。
2. `start-worktree --apply` 在隔离分支开发并跑通单测；按 `onboarding-doc` 产出合规沉淀文档（`docs/specs/<KEY>_<主题>.md` + 时序图 PNG，必须符合现有文档与提交格式）。
3. **推送开发分支前，强制合规压缩成 1 个提交**（对齐 `cursor-console`）：
   ```bash
   $AUTO squash-branch <KEY> --repo <worktree_path> --repo-name <repo_name> --scope <模块> --summary "<中文描述>"
   git -C <worktree_path> push -u origin <dev_branch> --force-with-lease
   $AUTO ledger mark <KEY> CODING_DONE --branch <dev_branch>
   ```
   - `squash-branch` 按各仓 `commit_rules.py` 严格校验标题与正文（`fms-server` 为 `<类型>(<模块>): <单号> <描述>`，`fms-display` 为 conventional commits），自动创建 `refs/wuan-auto-dev-backup/...` 备份并核验文件树完全一致后再推送。
4. **远程开发机构建镜像 & 确定性 E2E 验绿**（统一走 `auto_dev.py` 子命令，禁止现场临时手写驱动脚本）：
   ```bash
   # 4.1 dev13 远程一键构镜像（固化 umask 0022 + JDK17 + Maven3.9 + dist a+rX 校验；命中 Harbor 自动复用；脏工作区硬禁 --push）
   $AUTO remote-build --server-repo <fms_server_wt> --modules fms-jobflow,fms-system [--display-repo <fms_display_wt>] --push

   # 4.2 只读规划环境池（无 ~/.claude.json 时自动兜底 50.13/50.16/50.12，仍硬禁 reserved）+ master 配套镜像 + Fast-Fail 分层顺序
   $AUTO e2e-plan <KEY> --base-branch master

   # 4.3 托管执行 E2E（自动申请租约留底 → 自动补齐 master 兼容 scheduling/routing 镜像 → 前端 HTTP 200 快检 → Tier1→Tier2→Tier3 分层跑测并写规范 passed 台账 → finally 等待收尾 run 后自动 --restore 还原归还）
   $AUTO e2e-run <KEY> --server-repo <fms_server_wt> --image FMS_JOBFLOW_IMAGE=... --image FMS_SYSTEM_IMAGE=... [--image FMS_DISPLAY_IMAGE=...]
   ```
   - 缺陷单仍须实证「旧镜像 `repro-red` → 新镜像 `verified`」，最后过 `deliver-check` 零红灯；
   - 如需关闭自动补齐配套镜像加 `--no-auto-compat`，如需指定环境加 `--env sit4@fms-platform-13`，如需仅预览计划加 `--dry-run`；
   - 若无法跑 E2E（或只能豁免 `e2e`）、命中 2 次失败熔断或 E2E 未转绿：停在开发分支、确认 `pending_restores` 为空、`ledger mark <KEY> WAIT_HUMAN --fail --note "..."`，**绝不进入 Step 4**。

### Step 4：三绿严格合入测试分支 → 直改 ONES「已提测」→ 企微私信推送

当且仅当 **① 单测全绿 + ② E2E 实证通过（`skips` 不得豁免 `e2e`） + ③ `deliver-check` 零红灯**：
1. 按 `deliver-plan` 拓扑序合入目标测试分支并推送：
   - `fms-server` / `fms-simulate` / `esb_bridge` 等支持 pick 仓：`issue_cli.py deliver-pick issues/fms/<slug> --repo <路径> --repo-name <仓名> --push`；
   - `fms-display`：临时干净 worktree 上基于 `origin/test` 执行 `git merge --no-ff <dev_branch>` 并推送；
   - 若合入冲突或远端拒推 → 立即中止并记 `ledger mark <KEY> MERGE_FAILED --fail`。
2. **直接流转 ONES 为「已提测」**（不等 `wait-ci`）：
   ```bash
   python3 /Users/wa/fabu/code/psa-ahtfms/fms-server/.claude/skills/issue-deliver/scripts/ones_writeback.py transit issues/fms/<slug>/issue.md --name 已提测 --send
   ```
3. **通过本机专属企微机器人给 `wuan` 发私信汇报**（交付清单列表 + E2E 链接 + SQL 变更）：
   ```bash
   $AUTO notify-dm <KEY> \
     --repo <repo1_path> --repo <repo2_path> \
     --issue-dir <fms_server>/issues/fms/<slug> \
     --item "<仓1> -> <分支>（<sha>）：<要点>" \
     --item "<仓2> -> <分支>（<sha>）：<要点>" \
     --ones-status 已提测
   $AUTO ledger mark <KEY> DELIVERED --branch <target_branch> --note "ONES 已提测 & 已发企微私信"
   ```

### Step 5：半自动评论关单、当日简报与附件统一清理

- **非云控 / 缺料单半自动评论并关单（需本人确认后再加 `--send`）**：
  ```bash
  # 1) 先生成草稿预览（绝不写 ONES）：
  $AUTO close CPYF10-278602 --comment "经 09-jobflow 实证 15:43:36 恢复首帧由 NS 主动上报新坐标，非云控缺陷，关闭。"
  # 2) 用户明确确认后执行实发（先发评论，再流转「关闭」，并同步写入 PROCESSED_TICKETS.md）：
  $AUTO close CPYF10-278602 --comment "..." --send
  ```
  - 说明：`--send` 以 `wuan` 个人身份回写 ONES，需在 `~/.config/wuan-auto-dev/config.json`（`0600`）填一次 `ones_openapi_key`（ONES「个人设置 → 个人 API keys」勾选 `write:project:issue` 与 `write:project:issue-comment`）；缺 Key 时仅允许预览，`--send` 自动 fail-closed 拦截并提示配置。

```bash
$AUTO report
$AUTO clean-attachments                # 仅盘点 /Users/wa/ones-attachments 磁盘占用，不删除
```

- 全部工单物理附件统一落盘在 `/Users/wa/ones-attachments/<slug>/`（可通过 `~/.config/wuan-auto-dev/config.json` 的 `attachments_dir` 覆盖），工作区 `issues/fms/<slug>/attachments` 为符号链接，随时可直接 `rm -rf /Users/wa/ones-attachments/<slug>` 或运行命令集中清理（不会报错，下次 `pull-logs` 自动自愈重建）：
  ```bash
  $AUTO clean-attachments --migrate-existing           # 将历史留在工作区的实体附件一次性迁入 /Users/wa/ones-attachments/
  $AUTO clean-attachments --key CPYF10-278602          # 按单号清理
  $AUTO clean-attachments --older-than-days 14         # 清理 14 天前的旧附件
  ```

---

## 阶段 2：挂接 `/automation` 工作日定时提示词模板（待试跑稳定后启用）

> 使用 `/automation` 创建工作日 08:30 定时任务时直接填入以下提示词：
> 「按 `wuan-auto-dev` 技能执行每日云控待处理工单巡航：先运行 `auto_dev.py preflight` 与 `sync-upstream --min-interval-hours 12`，任一内网断连立即停下提示我修 VPN；连通后运行 `scan --assignee wuan --status 待处理 --limit 2`，顺次推进 Top 1–2 单（未定性单必须先跑 `auto_dev.py pull-logs <KEY>` 把全部附件日志拉至 `/Users/wa/ones-attachments/<slug>/` 并配合源码实证后走 `issue-workflow` 定性；确认为云控可修缺陷则走隔离编码、合规单测与 `onboarding-doc` 文档、推开发分支前执行 `squash-branch` 压成 1 个合规提交、远程构镜像、E2E 验绿；满足三绿门槛直接合入测试分支、改 ONES「已提测」并调用 `notify-dm` 发企微私信汇报交付列表/E2E链接/SQL变更；非云控或缺材料按规定记台账防重），最后输出日报与附件占用盘点。」
