# psa-pipeline 内部架构、工作流与运维参考（Deep Memory）

> 基线：`psa-pipeline` `master` @ `7bb58b5`（版本 `0.6.23`，2026-11-30）。本文档只写事实与架构骨架，实时版本/runtime/活跃计划以 [docs/CURRENT.md](file:///Users/wa/fabu/code/psa-pipeline/docs/CURRENT.md) 与 [ITERATIONS.md](file:///Users/wa/fabu/code/psa-pipeline/ITERATIONS.md) 为准；2026 年 12 月解耦与 E2E 仿真复现规划见 [okr-202612-roadmap.md](./okr-202612-roadmap.md)。

> **0.6.8–0.6.23 关键演进摘要**：全平台暂以 `repair.enabled=false` 停在诊断完成（72 号稿，`0.6.10`）；新增进程内 Anthropic↔OpenAI 桥接 `pipeline/openai_bridge.py` 接 CRS 网关 + 个人供应商严格白名单 `visible_to`（`0.6.12`）与 Claude 多机按余量选机/全满回退 `public_default`（`0.6.14`，不变量 8 的唯一例外）；新增「需求确认」分歧类型（`0.6.9`）、取消模型内容字数上限（`0.6.11`）、ONES 单号直达 URL 与左侧边栏升级（`0.6.16–0.6.18`）、自动诊断结论自动回写 ONES 与个人账号直连发评（`0.6.20–0.6.23`，76 号稿）。12 月起按解耦路线推进：**诊断平台承接统一数据层/采集器/基础诊断与问题记录，流水线聚焦深度根因分析（接入 E2E 仿真车复现）与修复验证**。

---

## 1. 系统定位与三层编排模型

`psa-pipeline` 是 **PSA（新加坡 Tuas）港口专用诊断与修复流程引擎**（Python 3.12 标准库 + PyYAML + SQLite + React/Vite/Tailwind SPA），运行在 `dev13:8791`（数据目录 `~/users/wuan/psa-pipeline-data/`）。

### 1.1 三层分工（源自 `dsh-superagent-prototype`，见设计稿 16 §0）

| 层 | 默认/定位 | 允许做的事 | 禁止做的事（代码硬守） |
|---|---|---|---|
| **服务层（Service）** | 确定性 Python HTTP 服务 | 建单、拉单、备料/预切片、状态机、门禁与 28 项义务核对、验证托管、MR/合入观察、ONES 发件箱、审计与抹值 | —（规则全部在代码里，不放进提示词） |
| **调度层（Router）** | 轻模型（默认 GLM haiku） | 读 `case_card`、派诊断 `dispatch_diagnosis`、短回复 `reply`（≤300 字，只进对话流）、原文转问研发 `ask_human`、提开工建议 `propose_repair` | `--tools ""` 无终端无文件读；**不能查日志/改代码**；被 Worker 汇报叫醒时禁止派活（不变量 3） |
| **诊断 Worker** | 默认 GLM / Claude（同单同家） | 只读查代码、读备料切片与知识、查 SIT 日志（`psa-sit-logs`）、派 `psa-hop` 子代理（`run_in_background=false`）、交 `progress` 与 `psa-diagnosis/1` 结构化结论 | 只读守卫（`readonly_guard.py`）拦写操作与自动记忆写 `MEMORY.md`；不直接找人；不与修复 Worker 通信 |
| **修复 Worker** | Claude（默认） | 在 `bwrap --unshare-pid` 沙箱的工作副本里写 `analysis.md`、改代码、写测试计划 `notes/testplan.json` 与用例 `cases/*.yaml`、本地提交、`ask` 问研发 | 禁止推送（A6 由服务推）、禁改 `.pipeline/` 与 `issue.md`、禁越界读写、禁调平台 MCP、不与诊断 Worker 通信 |

### 1.2 九条架构不变量（`docs/design-gate.md`，全量测试守护）

1. **Router 无终端**：`--tools ""`，MCP 仅挂 `psa-orch`。
2. **Worker 之间不通信**：`ask` 问的是人，Router 原文转给研发。
3. **派活只在人叫醒的那一轮**：汇报叫醒派诊断直接被拒（另留连续 2 次 / 每小时 20 轮兜底）。
4. **只有研发能推动修复与改模型设置**：名单在 `config/roles.toml`（热加载），名单外/文件坏一律按产品（fail-closed）。
5. **密钥不进命令行、不进日志**：只放环境变量或 0600 临时 `--token-file`；落盘/接口响应前全走 `events.redact_obj`（研发查可编辑供应商原文走 P83/P116 白名单例外）。
6. **修复在 `bwrap --unshare-pid` 沙箱内运行**（遮住配置目录/数据目录/`~/.ssh`/凭据，再 `--ro-bind` 挂回 `engine/`）。
7. **门禁 fail-closed**：核对义务、读 git、读配置任何一步出错一律拒绝。
8. **一张单只用一家供应商**：各阶段只认 `settings/models.json` 里 `provider` 那一家，不跨家降级，不通则排队提示。
9. **ONES 评论回写（A9）是可选节点**：不挂 `green` 义务，不发/失败均不阻塞验证、MR 或修复流程。

---

## 2. 显式工作流模型（`pipeline/workflow.py`，WF-2a/2b）

`pipeline/workflow.py` 是流程事实的声明式单一权威表（仅 `LIMITS` 被业务代码导入；其余由 `pipeline/tests/test_workflow.py` 做 AST/运行时对账——新增状态、待办、产物、审计动作、事件种类不先登记测试必红）。

### 2.1 状态机（13 状态 / S1–S18 转移）

- **非终态（7）**：`new` → `processing` → `needs_evidence` / `answered` / `awaiting_start` → `repairing` ↔ `awaiting_approval`
- **终态（6）**：`verified` → `delivered` → `merged`（仅 auto 模式） → `released`（仅 auto 模式）；预留未排期 `closed`、`duplicate`。
- **视图层分组（非状态机）**：`pipeline/groups.py` 按「等 AI / 等我 / 刚有结果 / 已结束」+ 8 阶段点动态计算。
- **关键恢复与重来**：
  - `S12` 重启恢复：释放残留 `evaluating=1` 锁、孤儿轮补 `aborted`/`task_end` 并重排（resume 续上下文）。
  - `S14` 整单重来（`POST /cases/<id>/reset`）：停会话、清待办、派生目录（`extracted/split/slices/frames`）直接删、产物移入 `.reset/<ts>/`、事件日志记 `reset` 行（`EventLog.read` 默认从最后一条 `reset` 起算，审计传 `all=True`）。

### 2.2 六层 39 个节点与 13 种持久化待办（`effects`）

| 层 | 节点与核心动作 | 涉及关键模块 |
|---|---|---|
| **intake** | 建单（工单/对话/自动诊断 `auto_diagnose`）、拉单（`intake_ticket`）、控制台在办核对（`console_owner`）、重来 | `cases.py`, `intake_ticket.py`, `intake_chat.py`, `tickets.py`, `autodiag.py`, `console_owner.py` |
| **prepare** | 首轮备料（解压/魔数识别/时间窗对齐）、预切片（Splunk 拆分/±10m 切片/ffmpeg 抽帧）、确定性诊断核心（`diag/packs/route.py`）、只读知识层匹配、后台补附件（`supplement`） | `prepare.py`, `materials.py`, `prework.py`, `knowledge.py`, `diag/packs/route.py` |
| **diagnose** | 调度轮（`router_turn`）、整单 token 预算闸、诊断轮（`diagnose_turn`）、结论门与 4h 窗外证据核对（退回最多 2 次，第 3 次封顶收下）、结论落定（`conclusion.json/.md`）、补证据单（`fill_rules.json` + 已定事项去重）、知识沉淀稿（`sediment.json`） | `router.py`, `process.py`, `orch.py`, `conclusion.py`, `fill.py`, `context.py`, `sediment.py` |
| **repair** | A1 开工（`git clone --shared` + 控制台分支规范）、修复轮（`repair_turn`：analyze/code/fixpush/fixverify/resume）、方案核对、A2 指纹认可、A6 系统自动推送（`push_branch`，禁 force + 密钥 diff 比对） | `repair.py`, `gate.py`, `obligations.py`, `sandbox.py`, `gitsafe.py` |
| **verify** | 推后沙箱单测（`unit_run`，模块口径读 `ci/build-image.sh`）、修复镜像构建（`image_build`，A4 沙箱内打包 + 沙箱外 docker）、环境预览、A3 验证托管（`verify_tick` 每 30s 对账，复现前红后绿 + 对照回归后绿，每次 A3 带 1 次自动 `fixverify`） | `unitrun.py`, `imaging.py`, `verify/{plan,ledger,plat,envs,loop}.py` |
| **delivery** | 对话流回复、A9 可选 ONES 评论（`reply` 发件箱，发前重拼核指纹，可撤回）、A7 建 MR（`mr.py`，5 段正文，不压缩）、A8 合入观察/自动合入（`merge_check` 核 `target-fresh` 与 CI job 预测 + 研发标一致/不一致；auto 模式 `merge_poll` 轮询发布） | `channels.py`, `outbox.py`, `comment.py`, `ones_sender.py`, `gitlab_api.py`, `mr.py`, `mergeobs.py` |

### 2.3 人工门（A1–A9）与 28 项事实义务

| 动作 | 角色 | 状态 | 指纹/范围 | 关键硬义务 |
|---|---|---|---|---|
| **A1 开工修复** | 研发 | 可用 | 问题号 | `intake`, `owner-free`, `needs-code`, `side-fixable` |
| **A2 认可方案** | 研发 | 可用 | `analysis.md` sha256[:16] | `intake`, `analysis`, `analysis-evidence` |
| **A3 开始验证** | 研发 | 可用 | `plan_fp`（`uses=2`：开始+1 次 fixverify） | `intake`, `approved`, `testplan`, `env-free` |
| **A4 推修复镜像** | 研发 | 可用（A3 驱动） | 模块 tag/sha | `intake`, `unit`, `image-from-head`, `red-before` |
| **A5 改环境版本** | 研发 | 不可用 | — | 归入 A3 验证托管 |
| **A6 推开发分支** | 系统主体 | 可用 | 先取 HEAD 再核 | `intake`, `approved`, `own-branch`, `branch-name`, `branch-base`, `precommit`, `commit-msg` + 禁止分支 |
| **A7 建 MR** | 研发 | 可用 | 各仓 HEAD | `analysis`, `analyzed`, `approved`, `own-commits`, `unit`, `green`, `pushed`, `spec`, `log-points` |
| **A8 合入** | 研发 | 可用（默认 observe） | 各仓 HEAD | `own-commits`, `regression`, `pushed`, `report-html`, `target-fresh`, `mode-auto`（observe 只出观察记录） |
| **A9 写 ONES 评论** | 研发 | 可用（可选节点） | 终稿 sha256[:16] | `intake`, `comment-template`（不挂 `green`） |

### 2.4 关键运行上限（`workflow.LIMITS` 单一来源）

- **诊断无进展看门狗（0.5.4，替代旧 22m 墙钟）**：无事件 `360s`（6m）插收尾话、`600s`（10m）停、等子代理 `1500s`（25m）、绝对兜底 `5400s`（90m）。
- **Token 预算与守卫熔断**：单轮软预算 `12M` token 插话催收、整单硬预算 `60M` token 转人（人开口续授一轮，底账 `.pipeline/budget.json`）；单轮只读守卫拒绝达 `6` 次（`DENIED_STORM`）服务插话制止一次（防自动记忆对抗死循环，P115）。
- **并发与自动诊断**：会话槽位普通 2 + 研发保留 1；自动诊断（`autodiag.py`）默认 `assignees=["wuan"]`、同时最多 `1` 条、空位 ≥ `2` 才起、每日上限 `10` 条（超出/非名单进 `observed` 台账）。
- **验证与交付**：全局最多 `2` 个验证托管、单单最多借 `2` 个环境、执行失败换环境重试 `2` 次、GitLab/平台瞬时失败重试 `3` 次、合并后 CI 轮询最多 `180` 次（3 小时）。

---

## 3. 代码结构、MCP 与运行环境

### 3.1 核心目录速查

- `pipeline/`：66 个核心源码模块 + `pipeline/verify/`（5 文件）+ `pipeline/hooks/`（`readonly_guard.py`, `repair_guard.py`）+ `pipeline/bin/exec.py` + `pipeline/prompts/`（10 提示词）+ `pipeline/fill_rules.json`（前后端共用规则矩阵）。
- `mcp/`：
  - `mcp/orch/server.py`（`psa-orch`，stdlib JSON-RPC stdio，连回 `POST /internal/orch`）。
  - `mcp/sit_logs/`（`psa-sit-logs` + `bin/sit-logs`，JumpServer AccessKey → koko SSH exec + gzip → `psa10` Loki `127.0.0.1:3100`，单页 3000 行防 4MB gRPC 卡死）。
  - `mcp/psa_diagnose/`（离线纯规则诊断 MCP，封装 `diag/packs/route.py`）。
- `diag/`：
  - `diag/registry/psa.yaml`：PSA 运行时事实副本（含本地扩展 `x_mutable`/`x_ones_port_rules`/`x_vehicle_kind_registry`），权威在 `fms/diag-registry/ports/psa.yaml`。
  - `diag/packs/`：确定性 3 步 `route.py`（锚定 → 判类 → 按跳计划）+ 2 个流程级场景（`buffer_route_decision` 优先级 10 仅标题、`task_not_progressing` 优先级 50）+ `topics.snapshot.yaml`（9 主题快照）+ 8 张金样本 `golden.py`。
- `web/`：Vite 5 + React 18 + TS + Tailwind + Vitest；构建产物提交到 `pipeline/web/dist/`（含 `.source-hash`），启动时 pin 到 `<data_dir>/webdist`。
- `config/`（入库非密钥规则）：`config.example.json`、`gates.yaml`、`provider_presets.json`、`roles.toml`。
- `vendor/console/` + `vendor/MANIFEST.json`：从 `fms/ones-issue-analysis` 复制并登记指纹的 10 个稳定规则文件（`triage`, `event_time`, `commit_rules`, `branch_rule`, `ones_fast`, `verifyrec`, `env-rules`）。

### 3.2 多机运行拓扑与单一配置

- **主服务**：`dev13`（`192.168.50.13:8791`）；**执行机池**：`dev13/14/15/16`（共用账号 `portman`）。
- **引擎目录 `<data_dir>/engine/`**：服务自托管 6 个只读 git 仓（`fms-server@master`, `fms-protocol@master`, `fms-display@test`, `esb_bridge@test` 每 180s fetch；`ones-issue-analysis@cursor-console`, `ones-knowledge@master` 每 1800s fetch）+ `engine/app/<ver>-<hash>/` 启动锁定运行文件。**绝不手改引擎目录**。
- **跨机路由（`pool.py` / `remote.py` / `exec.py`）**：
  - 一张单锁一台 Claude 机器（`case_hosts.json`），占槽位前 `rsync` 引擎与问题目录到执行机同绝对路径，经 SSH stdin 首行 JSON 命令帧启动 `exec.py`（补该机 `~/.claude/settings.json` 代理），`psa-orch` 与 `psa-sit-logs` 经 SSH 隧道回 `dev13` 执行（0600 令牌文件用完删）。
  - 换机时按 `cc-relay` 方式迁移 `~/.claude/projects/<cwd>/<sid>.jsonl` 并 `--resume`。
  - OAuth 过期（`authentication_failed`）记坏 `6 小时`（`pool.AUTH_BAD_S`），网络 403 记坏 `10 分钟`。**改路由/会话前必须对照 `fms/fms-diagnose/backend/app/{remote_claude,claude_pool}.py`（P106）**。
  - 修复与第三方 API 供应商只在 `dev13` 本地运行。
- **用户配置**：唯一文件 `/home/portman/users/<name>/.config/psa-pipeline-config/config.json`（0600，不进 git，用 `scripts/config-sync.sh` 同步四台）。**严禁读取、cat、grep 任何真配置文件与 `providers.json`！**

---

## 4. 开发、验证与发布标准作业（Runbook）

### 4.1 开工前必检顺序（`CLAUDE.md` 硬规矩）
1. 读 `psa-pipeline/CLAUDE.md` 与 `docs/CURRENT.md`（核对 HEAD、version、runtime、活跃 plan）。
2. 按涉及文件检索 `docs/pitfalls.md`（已有 P1–P118）。
3. 涉及新会话/工具/消息/自动触发/状态/授权/渠道/配置项 → 先填 `docs/design-gate.md` 门禁表（G1–G10）与落地前 review（L1–L5）。
4. 改 `workflow.py` 覆盖范围内的任何枚举/待办/产物/事件/上限 → 先在 `pipeline/workflow.py` 登记。
5. 改 `pipeline/fill_rules.json` 或 `web/src/` → 必须重新 `npm run build` 且把 `pipeline/web/dist/` 同提交入库。

### 4.2 常用验证与发布命令

```bash
# Python 全量测试（权威在 dev13/14 Linux；Mac 可能有 2 条平台基线差异）
timeout 600 ~/.local/bin/python3.12 -m unittest discover -s pipeline/tests -t .

# 诊断核心 & 漂移守卫（保持 Python 3.6 兼容语法）
python3 diag/registry/test_registry.py
python3 diag/packs/test_route.py
python3 diag/packs/golden.py
python3 tools/vendor.py check
/usr/bin/python3 tools/check_registry_drift.py
/usr/bin/python3 tools/check_packs_drift.py

# 前端三件套
(cd web && npm run typecheck && npm test && npm run build)

# 每一轮收尾兜底自检
timeout 900 ~/.local/bin/python3.12 tools/round_check.py --base <起点commit> --tests [--web]

# 提交推送后默认发布到 dev13:8791（硬门禁：dev13 全量+前端全绿 & 无在跑会话）
scripts/deploy_dev13.sh
# dev13 上每 10 分钟 cron 跑 tools/autodeploy.py（PSA_DEPLOY_LOCAL=1 本机免 SSH，连续 3 次失败 halted 等人）
```

### 4.3 高频踩坑速查（Top Pitfalls）

- **P1/P2/P31/P115（编排防环与防风暴）**：严禁 Worker↔Worker 通信；仅人叫醒可派活；Router 产生副作用立即 `mark_acted` 消耗叫醒；只读守卫拒写需点名 `MEMORY.md` 出口 + 6 次拒写熔断插话。
- **P113/P114/P69（看门狗与续传）**：以事件活性替代墙钟；会话 ID 起跑即落库（坏/空会话回滚，超时保留以 `--resume`）；未就绪中断直接杀进程且不记空会话。
- **P6/P7/P8/P40/P67/P71（安全与沙箱）**：令牌/长参数走 env 或 stdin 命令帧 + `--token-file`；`bwrap --unshare-pid` 遮数据目录后必须 `--ro-bind engine/`；附件读取查目录软链 + `O_NOFOLLOW`。
- **P47/P66/P117/P119（生产隔离、部署与自动发布）**：运行时只读 pin 后的 `webdist` / `engine/app/`；`Engine` 永不碰软链或无 `.git` 目录；`dev13` pull 前丢弃本地 `dist` 覆盖并核对 `/health` version；`autodeploy.py` 在 dev13 本地跑必须带 `PSA_DEPLOY_LOCAL=1`（免自连 SSH）、从 `origin/master:pipeline/__init__.py` 取期望版本、脚本内补全 cron 缺失的 `PATH`。
- **P83/P116/P118（供应商与测试隔离）**：`config.table` 页面层优先覆盖配置文件；响应先全域 `redact_obj` 再向研发恢复可编辑家；测供应商表必须在 config 里指定临时 `service.data_dir`。
- **P91/P17/P93/P107（测试与变异）**：`Effects.handle` 注册即校验 `(payload, key)` 签名；关键路径在 scratchpad 整仓副本（`PYTHONDONTWRITEBYTECODE=1`，软链 `psa-ahtfms`）做变异测试，确认出现 `FAIL/AssertionError` 而非 `ImportError/skipped`。
