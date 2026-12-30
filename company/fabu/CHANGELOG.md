# company/fabu 迭代记录

## 2026-12-07 · 初次全量备份（双层权威源收敛版）

- 按双层权威源收敛方案创建 `company/fabu/` 备份目录，备份全部 17 个自建 Skill 源数据（零缓存、零明文凭据）：
  - `personal/`（12 个，来自 `~/.agents/skills/`）：`adapting-vpn-subscription`、`baoxiao`、`browser-ops`、`cad-stop-census`、`firecrawl`、`grill-me`、`novel-starmap`、`orchestrating-work`、`pull-all-repos`、`reporting-goal-progress`、`subagent-naming`、`vibehub`
  - `workspace/`（5 个，来自 `/Users/wa/fabu/code/.agents/skills/`）：`diag-pipeline-handoff`、`e2e-sim-repro`、`monthly-okr`、`psa-pipeline-context`、`weekly-report`
- 同步备份配套工具 `sync-skills.py` 与工作站迁移清单 `MIGRATION.md`
- 补充 `README.md`（目录说明、新工作站一键还原步骤与增量回灌命令）

## 2026-12-09 · fms-ui-accept 收编进工作区权威源

- `fms-ui-accept`（FMS 测试环境一键 UI 验收）从**项目仓** `fms/ones-issue-analysis/.claude/skills/` 迁入**工作区权威源** `/Users/wa/fabu/code/.agents/skills/`：
  - 原位置是真实目录且未被 git 跟踪（项目仓里的孤立副本，无法跨工作站迁移，也没纳入任何备份）
  - 迁入后由 `sync-skills.py` 统一铺软链到全部 10 个 Agent 目录，实体只存一份
  - 备份入 `workspace/fms-ui-accept`（25 个源文件，排除 `node_modules` 等可重装物）
- 内容要点：headless 执行内核（独立 Chrome，不抢键盘焦点）+ YAML 用例 + 自动选车 + DOM 断言 + 后端取证；实测 7 个验收点约 2 分钟，v1 内置浏览器路径保留为备用。
- 同时把文档里写死的 `~/.dsh/skills/...` 路径改为相对写法，保证迁移到新工作站后仍成立。

## 2026-12-09 · fms-ui-accept 提速改造（开跑后禁问 + 自动换车）

起因：新会话（63f7b48d）用新版 skill 跑验收仍耗 51 分钟。逐条核对 1548 条会话事件后定位：

- **37%（1137 秒）是停下来等用户回答提问**（一次 87s，一次 1050s），headless 内核本身只跑了 0.1 秒（全在 `--dry-run`）。
- 14%（419 秒）是外层 `for + sleep` 循环轮询（内核已内置 `waitFor`，外层重复等待）。

三项改造：
1. **开跑后禁问**：跑到一半遇车被占/卡死/不可用 → **自动换车**继续，不回头问；只有全部合规车都不可用才报错退出。
2. **声明式等待**：新增 `wait` / `waitChargingReady` 动作，把"等状态收敛"收进内核；文档明令禁止外层 shell 轮询。
3. **健康判据修正**：改用**车端指令缓存 `jobInfo`** 而非 DB `fmsJobStatus`（测试环境有大量僵尸 DISPATCH 单，按 DB 判会把所有车误杀）。

验证：指定有告警的 IGV7001 → 2 秒内自动换到 IGV3013 并跑通；全量连跑 2 次均 110–119 秒、结果一致（6 过 / 1 仅记录 / 0 没过）。

## 2026-12-09 · jumpserver-cli 纳入个人通用权威源

- 新增个人通用 Skill `jumpserver-cli`（原位 `~/.agents/skills/jumpserver-cli/`，同步备份至 `company/fabu/personal/jumpserver-cli/`），替代慢速浏览器 Web Terminal 与临时 `jumpserver-koko`。
- 覆盖能力：对接 `psa-mcp-archive` `/mcp/jumpserver-ro`（支持 `koko_menu`、`direct_ssh`、`jump_ssh` 三种网关模式与长连接会话池复用，兼容 `/mcp/koko-ro`）、无 Hub 时 PTY 控制端回退要点与 `dev2:/psa` 现场归档速查，严格零明文凭据。

## 2026-12-10 · psa-env-log-triage 纳入工作区权威源

起因：诊断 fms 测试环境回放查不到车时，误把 `psa-sit-logs`（psa10 客户现场 Loki）用于公司内网环境；即使调用不报错，跨环境取得的结论也不可信。

- 新增工作区 Skill `psa-env-log-triage`（原位 `~/.agents/skills/psa-env-log-triage/`，备份至 `workspace/psa-env-log-triage/`），定位为**日志取证前的环境与工具选择闸门**：
  - 环境地图：四套公司环境（`fms`/`fms-test`/`fms-test1`/`fms-test2`）的域名 ↔ namespace ↔ ClickHouse 对照，权威源指向 `fabu-deploy/fms-k8s/global-fms*.yaml`
  - 工具选择硬规则：`loki_*` 只用于公司内网（`192.168.3.98:3100`）、`sit_log_*` 只用于 psa10 现场；选错则结论作废，并记录「工具报错里的白名单提示就是边界信号」
  - 证据链倒推：5 条强制动作，明确「重启/回滚只能证伪不能证明」「时间吻合是巧合不是证据」
  - 反向前置：排查顺序从数据源倒推（先看 source 有无数据 → 再查写入侧），并区分「pod Running」与「应用真正启动」
- 同步修正：把 `~/.dsh/skills/{frontend-design,adapting-vpn-subscription}` 两处实体目录转为软链指向权威源，消除「部分软链部分实体」的漂移隐患。
- `impeccable` 暂未转换：权威源副本与 `.claude`/`.cursor` 现有副本内容差异较大（权威源内含嵌套 `agents/`、`impeccable/` 子目录），需人工确认哪份为准后再收口。

## 2026-12-10 · 目录规范化 + 第三方分流 + 全 Agent 同步 SOP

起因：上一轮发现备份存在三处缺口——`personal/` 只备份了 13/16 个实体；第三方 Skill（superpowers 等）混在权威源里无来源记录；「同步 agent」这件事只靠口头约定，没有可执行的 SOP。

三件事：

1. **补全备份**：`personal/` 由 13 个补齐到 16 个（新增 `frontend-design`、`impeccable`、`psa-env-log-triage` 后，`psa-env-log-triage` 因属 PSA 工作区层移入 `workspace/`），最终 `personal/` 16 + `workspace/` 7 = 23 个。
2. **第三方分流**：新增 `EXTERNAL.md`，把 `superpowers`（obra/superpowers v6.3.0，14 个）、`impeccable`（v4.13.2）、`frontend-design`、`grill-me`、`firecrawl` 的来源、版本、安装命令登记在案，**本体不入仓**。判定标准：有 `license:` 字段 / `metadata.version` / 独立上游 remote / README 带官方安装说明。
3. **新增 SOP Skill `sync-all-agent-skills`**：把「写权威源 → 跑 sync-skills.py 铺软链 → 备份 ai-skill 并记 CHANGELOG」三步法固化成 Skill，含 Agent 目标清单、硬规则与自检清单。同步在全局 `~/.claude/CLAUDE.md` 留摘要指针。

同步修正的其他问题：

- **`impeccable` 目录结构错位**：权威源那份多套了一层 `impeccable/impeccable/`（132 个文件），真正的 63 个文件在嵌套层里；与 `.claude`/`.cursor` 的副本内容完全一致。已用顶层结构正确的版本替换权威源，全部 Agent 改为软链。
- **实体副本清零**：`~/.dsh/skills` 的 `frontend-design`、`adapting-vpn-subscription`，`~/.cursor/skills/impeccable` 均转为软链。现 8 个 Agent 目录实体副本数为 0（`.claude/skills/synced`、`.codex/skills/.system` 为工具缓存/官方内置，不属权威源）。
- **README 重写**：收录清单更新为 23 个，新增「同步规则三步法」与「第三方不入仓」说明，还原命令补上 EXTERNAL.md 步骤。

### 补充：第三方 Skill 全部移出备份

上一段写下后复核发现，`impeccable`（2.3MB，含 `live-browser.js`、`font-index.json` 两个 >500KB 文件）、`frontend-design`（`license:` 字段）、`grill-me`（README 带官方安装说明）、`firecrawl`（Firecrawl 官方 CLI 配套）四个虽已登记 EXTERNAL.md，但仍被复制进了 `personal/`。按「第三方不入仓」的规则一并移出，最终 `personal/` 收敛为 12 个纯自建 Skill，`workspace/` 7 个，共 19 个。

## 2026-12-10 · 撤销「收敛两个独立 .claude 目录」（理解有误）

起因：我把 `code-.claude` 误读为「`code` 目录下的 Claude Code skill 目录，应并入权威源」。实际 `~/.claude` 与 `~/.agents/skills` 是两套不同用途的目录，`code/.claude/skills` 与 `workspace/.claude/skills` 是各工作区自己的 Claude Code skill 位置，**不属于本仓要备份的双层权威源**。用户纠正后回滚。

回滚内容（revert `e8b9ccd`）：

- 从 `personal/` 撤出 `deploying-locally-with-docker`、`guarding-multi-project-changes`、`localizing-web-ui-with-browser-extension`
- 从 `workspace/` 撤出 `fms-docs-sync`、`sim-test-triage`、`sync-repos`、`sync-sessions`、`temp-doc`
- 从两个权威源目录删除上述 8 个实体，`sync-skills.py` 清理各 Agent 的失效软链
- 还原 `code/.claude/skills` 与 `workspace/.claude/skills` 下的 8 个实体目录（从本仓备份 + `code/.claude` git 恢复）

**保留**（本次回滚不涉及）：

- `EXTERNAL.md` 的「安装命令清单」新版——第三方 Skill 只登记 `git clone` / `mkdir` 等可直接执行命令，是新工作站还原的依据
- 误删的 `code/.claude/skills/sync-repos`（只有 `hosts.conf` 无 `SKILL.md` 的空壳）已按原样恢复

最终规模回到 `personal/` 12 个 + `workspace/` 7 个 = **19 个自建 Skill**。

## 2026-12-14 · wuan-mode v2 瘦身重构 + mattpocock/skills 精选 10 项接入

- **接入第三方只读白名单源 `mattpocock/skills`**（`https://github.com/mattpocock/skills.git`，commit `dc4eb4d`）：
  - 本机建立 `~/.agents/mattpocock-skills -> /Users/wa/workfile/ai/skills` 软链指针，严格遵循「第三方不入自建仓」，在 `EXTERNAL.md` 登记来源与可复现安装命令；
  - 更新 `company/fabu/sync-skills.py` 并同步至 `~/.agents/sync-skills.py`（字节一致），升级为五层源（优先级 `workspace > personal > pstack > mattpocock > superpowers`），按白名单精准同步 10 个技能（7 核心：`grilling`/`to-spec`/`to-tickets`/`tdd`/`handoff`/`improve-codebase-architecture`/`retro` + 3 必需支撑：`codebase-design`/`domain-modeling`/`writing-for-agents`），不铺全仓 40 项、不动独立 `.claude` 实体；
- **配套更新 `pstack` v2.0.0**：`wuan-mode` 精简为 7 文件薄总控路由器（新增 `/bro`，全部 17 个 `pstack` 顶层技能启用 `disable-model-invocation: true`，彻底清零私有耦合并独立拆列 DSH 原语映射），全量铺链至本机 8 个全局 Agent 目录与 `~/.agents/skills`，双体检（`sync-skills.py --audit` & `install_pstack.py --audit`）全绿。

## 2026-12-14 · 单仓无缝自举架构升级（manifest + ai_skill.py + ask-wuan + 跨公司分层）

- **仓根统一自举/更新/同步引擎**：新增 `manifest.json` + `scripts/ai_skill.py`（纯 stdlib，附 5 场景隔离沙箱回归单测 `scripts/tests/test_ai_skill.py`），自动以 HTTPS 浅克隆并更新 `mattpocock/skills`（白名单 10 项）与 `obra/superpowers`，内置 Fail-Closed 白名单门禁、回滚提示与断网离线降级；
- **飞步公司层解耦**：新增 `company/fabu/profile.json` 作为可选公司覆盖层；将 7 个跨公司个人通用自建 Skill（`browser-ops`、`novel-starmap`、`orchestrating-work`、`pull-all-repos`[已去公司路径]、`reporting-goal-progress`、`subagent-naming`、`vibehub`）迁出至根级 `personal/skills/` 并在本机 `~/.agents/skills/` 转为软链；`company/fabu/personal/` 收口为 5 个飞步强绑定 Skill；`company/fabu/sync-skills.py`（及 `~/.agents/sync-skills.py`）收口为转发至 `scripts/ai_skill.py --profile company/fabu/profile.json` 的兼容薄壳；
- **新增选技与上下文导航助手 `ask-wuan`**：基于 `mattpocock/ask-matt` + `PHASE-BOUNDARIES.md` × `poteto-help` 适配落盘至 `pstack/skills/ask-wuan/`（`disable-model-invocation: true`，纯只读不越权），`pstack` 套件扩充至 18 项，全本机 8 个 Agent 同步体检全绿。

## 2026-12-15 · adapting-vpn-subscription 新增运行时健康探测与故障分流

- **新增小节「运行时健康探测与故障分流（每日自动任务必做）」**：每日自动任务先做内网验证 HTTP 探测（`http://net.fabu.ai:8887/`，HTTP 探测即算验证通过，无需凭据）+ DNS fake-ip 检查 + 路由检查，再结合 `--check` 退出码做三层故障分流（订阅被覆盖 → 注入；运行时未重载 → 只提醒重载不重复注入；认证问题 → 不动配置提示手动登录）；
- **写入因果红线**：探测通过 ≠ 订阅兼容（物理内网假阳性）、探测不通 ≠ 需要注入（认证/节点/VPN 状态均会导致），注入唯一触发条件仍是 `--check=1`；
- 同步更新每日定时任务「每日 VPN 订阅内网兼容检查」的 prompt 为探测 + 分流流程。

## 2026-12-15(下午) · adapting-vpn-subscription 升级为全状态位收敛 + 分层验收

- **背景实锤两条独立破坏线**：① FlClash NCloud 订阅 `auto_update=1`（database.sqlite 实证）每 24h 自动拉取覆盖兼容项，与用户以为的「未开自动更新」不符；② FlClash `autoSetSystemDns=true` 每次启动/开 TUN 把系统 DNS 重写为 223.5.5.5（公网，解析不了内网域名），与订阅更新无关——用户「关 VPN 后打不开内网」的直接原因。
- **SKILL.md 新增/改造「全状态位收敛与分层验收」**：6 个状态位（系统 DNS/代理绕过域名/订阅五件套/TUN 路由排除/内网 DNS 存活/订阅 auto_update 开关）含期望值与写者；系统 DNS 漂移自动修复（setdnsservers empty）；auto_update 只读提醒、禁止写运行中应用的数据库；分层验收表（链路→解析→代理→认证）；人话汇报规范（第一行给结论+一个动作，黑话带括号解释）；命令行通过只算诊断、最终验收以用户浏览器为准。
- **每日定时任务 prompt 同步重写**：状态位盘点→订阅检查→故障分流→分层验收四段式。

## 2026-12-15(傍晚) · adapting-vpn-subscription 确立覆写主防线与第三条破坏线

- **实锤第三条破坏线**：FlClash 每次启动都会自动重新拉取订阅（`auto_update=0` 挡不住；14:25/14:28 两次重写实证），磁盘注入必被冲——`--check=1` 从此属常态，磁盘注入降级为兜底；
- **兼容项主防线迁移至 FlClash 覆写脚本**：SKILL.md 新增状态位 7（覆写脚本生效）与「覆写方案」小节（JS 脚本全文：rules 顶部 DIRECT / fake-ip-filter / nameserver-policy / direct-nameserver-follow-policy / tun.route-exclude-address；GUI 路径「工具 → 覆写」；生效金标准 = 重启 FlClash 后本地 23453 DNS 对 ones.fabu.ai 返回真实内网 IP）；2026-12-15 用户已在 FlClash GUI 配置并验证有效；
- **验收重心转移**：磁盘 `--check` 仅为兜底诊断，运行时兼容性以状态位 7 金标准 + 实际连通判定；
- **金标准通过**：FlClash 重启后系统 DNS 保持 DHCP（「自动设置系统 DNS」开关生效，破坏线②闭环）；
- 每日任务 prompt 同步：状态位盘点增至 7 项（新增 g 覆写生效金标准），`--check=1` 按常态兜底处理。

## 2026-12-15(晚) · adapting-vpn-subscription 通用化重构:方法论层与环境实例层分离

- **背景**:原 skill 硬编码本机环境(fabu.ai/内网 DNS/FlClash 路径/端口),无法分享给同事或迁移新机/新公司;
- **重构为两层**:①SKILL.md 只留领域不变量(三条破坏线、五件套、覆写主防线、写者竞争、分层验收、因果红线、人话汇报)全部通用语言;②环境实例层收敛至 `env.local.yaml`(本机实例,不入仓),仓内仅放 `env.example.yaml` 占位模板;
- **适配模式元规则**:陌生环境首次运行禁止直接探测/注入,必须先跑 `scripts/detect_env.py`(自动探测网络服务/DHCP DNS/Clash GUI/订阅目录/内核 DNS 端口/fake-ip 网段)生成草稿,公司标识(主域/认证网关/代表域名与 IP)询问用户后 `--set` 注入,确认落盘后方可执行;非 Clash 系(Surge 等)明确声明不覆盖;
- **patch_vpn_rule.py 参数化**:顶部常量区全部改为 `load_env()` 从 env 文件加载(必填 domain_suffix/intranet_dns/tun_exclude_cidrs),`--env` 可覆盖;消息文案同步变量化;
- **验收四条全过**:①冷启动模拟(独立子代理仅读 SKILL.md,首步即走适配模式,四问全对);②零硬编码扫描(SKILL.md 0 命中,patch 脚本 0,仅剩 RFC1918 通用常量与产品特征清单);③方法论不变量完整;④本机不回归(--check 双 0,本机 env.local.yaml 已迁移)。


## 2026-12-21 · 收录并全局同步 diagnose-psa-issue-sync（明确工程定位与 Bridge 零缓存红线）

起因：`diagnose-psa-issue-sync` 原仅存于 `psa-issue-collector/.agents/skills/` 内，跨仓排查时工作区与其他 Agent 不可见，且需显式固化 `dev2` 只读同步桥接（Bridge）零 OSS 缓存要求。

- 放入工作区权威源 `/Users/wa/fabu/code/.agents/skills/diagnose-psa-issue-sync/`，并保持与 `/Users/wa/fabu/code/psa-issue-collector/.agents/skills/diagnose-psa-issue-sync/` 内容一致；
- 显式登记权威工程位置（本机 `/Users/wa/fabu/code/psa-issue-collector`、`dev2` `/home/wuan/psa-issue-collector`、OSS 只读挂载 `/psa/psa-issues`、Web 监控台 `http://192.168.3.52:8799/`）与 Bridge 零落地缓存铁律及 `du -sh` 巡检口径；
- 已跑 `sync-skills.py` 铺开软链至全部本机 Agent 并备份到 `company/fabu/workspace/diagnose-psa-issue-sync`。

## 2026-12-23 · 新增并全局同步 fms-splunk-query（代码锚定双层 Splunk SPL 生成驱动）

起因：排查 `CPYF10-278550`（EF 区域 IGV 入贝与激增分析）时，先按箱/任务粒度写了 SPL 才对齐到「call in 算一次」，且发现 1.9 旧手册与 1.13 线上日志存在格式漂移；有必要将「语义定界与 Fact Grain 收敛 → Schema-on-Read 源码锚定 → Macro/Micro 双层 SPL 合成 → 黄金样本回归自检」沉淀为工作区专属技能。

- 新建权威源 `/Users/wa/fabu/code/.agents/skills/fms-splunk-query/`（`SKILL.md`、`references/schema-and-pitfalls.md`、`scripts/verify_spl_fixtures.py` 及 3 个规范 `evals/` 黄金用例）；
- 通过 `scripts/verify_spl_fixtures.py` 在内置黄金样本与 `CPYF10-278550` LIVE `3026.json` 导出日志上验证正则与 JSON 提取全绿（`indicator=41, ef_clear=82, failures=0`）；
- 已跑 `sync-skills.py` 铺开软链至全部本机 Agent 并备份至 `company/fabu/workspace/fms-splunk-query`。

## 2026-12-25 · 新增企微智能机器人长连接接入规范 Skill（wecom-aibot-ws）

起因：在 `psa-pipeline` 接入企微项目群通知时曾误配第二套群 Webhook URL；按企业微信官方智能机器人接入文档（`doc_id=21661`），已有 `Bot ID + Bot Secret` WebSocket 长连接原生同时支持私聊（`chat_type: 1`）与群聊 `chatid`（`chat_type: 2`）主动推送，只需在 `aibot_msg_callback` 自动捕获群 `chatid` 即可一通道收敛。

- 新增跨项目个人权威 Skill `/Users/wa/workfile/ai/ai-skill/personal/skills/wecom-aibot-ws/SKILL.md`（覆盖 `doc_id=21661` 长连接建连认证、JSON `ping` 保活、RFC6455 `FIN` 分片拼装、群 `chatid` 自动捕获与 `chat_type=2` Markdown `<@userid>` 单条折叠预算、`846607` 排障与单实例租约锁）；
- 关键决策：归入跨公司通用的 `personal/skills/` 唯一权威源，不引入冗余 Webhook；
- 已完成 `sync-skills.py --dry-run` / `sync-skills.py` / `--audit` 全量软链校验（9 个 Agent 目录均指向同一权威源，0 散落实体）；未自动 `git commit`，待用户确认后提交。

## 2026-12-28 · 新增 Rancher Kubeconfig 过期自动刷新 Skill（rancher-kubeconfig-refresh）

起因：在部署验证 `psa-pipeline` `v0.7.2` 时，本机与 GitLab CI Runner（`dev13`/`dev15`/`dev16`）的 `~/.kube/k8s-cluster-1.yaml` Token（11-26 签发）同时过期返回 `HTTP 401/403`，导致 K8s 无法自动滚动部署与观测；需将该恢复流程固化为遇到鉴权失效时自动触发的标准工作区 Skill。

- 新增公司工作区权威 Skill `/Users/wa/fabu/code/.agents/skills/rancher-kubeconfig-refresh/SKILL.md`，覆盖 `401/403` 自动识别、内置浏览器引导用户登录 `https://rancher.fabu.ai`、零回显验证双 context `HTTP 200`、全端（本机 + `dev13`/`dev15`/`dev16`）`0600` 原子分发及 `sha256[:8]` 对账、沙盒文件清理与 K8s 终态复验闭环；
- 同步更新 `psa-pipeline-context/SKILL.md` 的发布闭环条款，在遇 `401/403` 时直接联动激活 `rancher-kubeconfig-refresh`；
- 已完成 `sync-skills.py --dry-run` / `sync-skills.py` / `--audit` 全量软链校验（含 `code-.claude`，全部纯净软链，0 散落实体），并已同步备份至 `company/fabu/workspace/`；未自动 `git commit`，待用户确认后提交。

## 2026-12-28 · 新增本地云控单自动开发交付编排 Skill（wuan-auto-dev）

起因：云上 GLM 处理复杂云控代码修复与验证能力不足，需在本机强模型上建一条「每日定时巡航 → 双源定性 → 本地隔离开发与 E2E 验绿 → 三绿严格自动合入测试分支并监听 CI 改 ONES 已提测」的个人自动化流水线。

- 新建公司工作区权威 Skill `/Users/wa/fabu/code/.agents/skills/wuan-auto-dev/`（`SKILL.md`、`scripts/auto_dev.py`、`scripts/test_auto_dev.py`），内置内网/VPN fail-fast 硬检、ONES (`wuan` + `待处理`) 扫描与双源定性（`psa-pipeline` 结构化结论优先 + ONES 评论兜底）、平台诊断触发监听、GitLab CI 轮询、跨日幂等台账与连败 2 次熔断；
- 单据编码、远程镜像构建、E2E 先红后绿与合入交付直接复用 `issue-workflow` CLI 总线；
- 离线单测 5/5 全绿，已跑 `sync-skills.py` 铺开软链并备份至 `company/fabu/workspace/wuan-auto-dev`；未自动 `git commit`。

## 2026-12-28 · 修正 wecom-aibot-ws 规范（双通道真 `@` + 自建应用明文 userid 解析）

起因：现场排查 `PSA问题记录归档ONES BOT` 推送 `@huangzheng` 沦为死文本时实证企微官方 `101463` + `@wecom/aibot-node-sdk@1.0.7` + `91770`：`aibot_send_msg` 的 `markdown` 实为 `markdown_v2` 子集，协议层面**不支持** `@群成员` 与 `text`/`mentioned_list`；且非超管智能机器人回调的 `from.userid` 为密文 `wo...`，不能把 ONES 邮箱前缀或中文群昵称当企微 `userid`。

- 修正 `/Users/wa/workfile/ai/ai-skill/personal/skills/wecom-aibot-ws/SKILL.md`：明确「智能机器人长连接负责私聊卡片/群内互动/`chatid` 捕获 + 群内真 `@` 强提醒改走传统群 Webhook（`text` `mentioned_list`/`mentioned_mobile_list` 或旧版 `markdown` `<@明文userid>`）+ 自建应用（`get_userid_by_email` 带命中与 24h 负缓存、`batch/openuserid_to_userid`）获取企微明文 `userid`」双通道规范，移除原「长连接 `markdown` `<@userid>` 可群强提醒」的错误前提；
- 补充群聊 `绑定 <别名>` 与 `reverse_actor` 兼容中文别名反查、群 Webhook `key=` 脱敏与零瞎猜红线；待后续同步软链与提交确认。

## 2026-12-29 · 固化 wuan-auto-dev 附件日志必拉取与 /Users/wa/ones-attachments 统一落盘

起因：排查 `CPYF10-278602` 发现若存在附件日志（如 117.9 MB Splunk JSONL）必须实际拉取并结合源码逐行实证后再下结论，且大量现场附件散落在各仓 `issues/fms/<slug>/attachments` 中极占空间、清理不便。

- 增强 `/Users/wa/fabu/code/.agents/skills/wuan-auto-dev/scripts/auto_dev.py` 与 `SKILL.md`：新增 `pull-logs`（先建软链再全量拉附件，遇到悬空软链自动自愈）与 `clean-attachments`（盘点/批量迁移/按单号或天数清理），默认将全部实体附件落盘在 `/Users/wa/ones-attachments/<slug>/`（工作区 `issues/fms/<slug>/attachments` 为符号链接）；
- 更新 `/Users/wa/fabu/code/GEMINI.md`：写入工作区最高约束——有附件日志必拉下配合源码实证再定界、物理附件统一落盘 `/Users/wa/ones-attachments/`；
- 离线单测扩至 18/18 全绿，完成全 Agent 软链同步并备份至 `company/fabu/workspace/wuan-auto-dev/`；未自动 `git commit`。

## 2026-12-29 · wuan-auto-dev 新增 PROCESSED_TICKETS.md 双向台账、单号 recheck 与半自动 close

起因：避免重复扫描需要可读且受 skill 目录管理的已处理台账，并支持对任意已处理单号重新验收，以及对已定界的非云控/完结单半自动评论并流转 ONES「关闭」。

- 在 `/Users/wa/fabu/code/.agents/skills/wuan-auto-dev/` 维护 `PROCESSED_TICKETS.md` 与 `~/.local/state/wuan-auto-dev/ledger.json` 双向同步（含 `CLOSED` 跳过与防失真转义，个人运行时台账不备份进共用 `ai-skill` 仓）；
- 在 `scripts/auto_dev.py` 新增 `recheck <KEY>`（重置为 `RECHECK_PENDING`、清零熔断计数、保留历史记录、可选 `--pull-logs`）与 `close <KEY>`（默认 dry-run 预览，确认后 `--send` 经环境变量透传 `ONES_OPENAPI_KEY` 调 `ones_writeback.py` 先评后关并记为 `CLOSED`）；
- 更新 `SKILL.md`，离线单测扩至 20/20 全绿并同步全 Agent 软链；未自动 `git commit`。

## 2026-12-29 · wuan-auto-dev 企微提测私信重构为交付清单 + E2E 链接 + SQL 变更

起因：原企微提测私信的「改动概要」为整段纯文本，且「改动服务与模块」在多仓/文档场景下内容重复、缺少直接可点击的 E2E 报告链接与 SQL 变更摘要。

- 调整 `/Users/wa/fabu/code/.agents/skills/wuan-auto-dev/scripts/wecom_dm.py`、`scripts/auto_dev.py` 与 `SKILL.md`：提测通知支持多仓 `--repo` / `--issue-dir` / `--item` 列表展示交付物，自动提取 `.pipeline/repro_evidence.json` / `verify-ledger.jsonl` 中的 E2E 测试报告链接，并将底层明细替换为 SQL 变更摘要（剔除重复模块汇总）；
- 更新 `scripts/test_auto_dev.py`（离线单测 `20 OK`），同步全 Agent 软链并备份至 `company/fabu/workspace/wuan-auto-dev/`（仍排除个人台账 `PROCESSED_TICKETS.md`）。

## 2026-12-29 · 新增 psa-sit-deploy Skill 并收敛 /mcp/jumpserver-deploy 鉴权提示与孤儿 Pod 处理

起因：首次通过新建的 `/mcp/jumpserver-deploy` 完成 PSA SIT `release-fms-1.14` 8 镜像发布后，将可复用流程沉淀为工作区标准 Skill，并补齐 OpenShift 未登录直报 `oc login` 提示、83 天历史 `ContainerStatusUnknown` 孤儿 Pod 隔离与 KoKo 瞬态握手 EOF 自动重连。

- 新建 `/Users/wa/fabu/code/.agents/skills/psa-sit-deploy/SKILL.md`（Harbor 构包/`sa.fabu.ai` 同步 → `jms_deploy_status` 检查 `auth_ok`/提示同事 `oc login` → `set_images` + `apply` → `watch_s` 轮询与 Pod 镜像实证），同步全 Agent 软链并备份至 `company/fabu/workspace/psa-sit-deploy/`；
- 更新 `company/fabu/README.md` 补全 `psa-sit-deploy` 与 `wuan-auto-dev` 清单；未自动 `git commit`。

## 2026-12-29 · 升级 psa-sit-deploy 至一站式 MCP 发布流（Harbor + sa.fabu.ai Task 19 + OpenShift 友好断链）

起因：在 `/mcp/jumpserver-deploy` 中封入 `sa_registry` 模块，新增 `jms_deploy_find_images`、`jms_deploy_sync_images` 与一站式 `jms_deploy_release`（按推荐方案先完成 Harbor 核验与 `sa.fabu.ai` 串行同步，遇 OpenShift 鉴权失效不改脏 `global.yaml` 并返回 `oc login` 与 `resume_params` 续跑）。

- 更新 `/Users/wa/fabu/code/.agents/skills/psa-sit-deploy/SKILL.md`：将 SOP 收敛为首选 `jms_deploy_release`（含 `dry_run`、`paused_for_auth` 续跑与 `context_mismatch` 处理），保留分步调用方式并补充 `~/.config/psa-mcp-archive/config.json` 中 `sa_registry` 配置检查；
- 同步全 Agent 软链并更新备份至 `company/fabu/workspace/psa-sit-deploy/SKILL.md`；未自动 `git commit`。


## 2026-12-30 · 优化 wuan-auto-dev 远程构镜像与 E2E 仿真验收编排

起因：`CPYF10-278631` 实测 E2E 验收总耗时约 106 分钟（其中约 80 分钟消耗在 `dev13` Maven 3.6 / `umask 0077` 导致前端 `403`、无 `~/.claude.json` 时 `env-plan` 空池误报、`v1.14` 与 `master` 的 `scheduling`/`routing` gRPC 错配、长短用例未分层陪跑、现场脚本 `ledger`/`release` 竞态等摩擦）。

- 新增 `/Users/wa/fabu/code/.agents/skills/wuan-auto-dev/scripts/e2e_pipeline.py` 与 `scripts/test_e2e_pipeline.py`：提供 `remote-build`（固化 `umask 0022`、JDK 17 + Maven 3.9、`dist/index.html` 权限硬断言与 Harbor tag 复用，保留脏工作区硬禁 `--push`）、`e2e-plan`（`~/.claude.json` 缺失时回退 `config.json`/内置平台表，保持 `env-rules.json` 硬禁 `reserved`，自动从 `fabu-deploy/fms-k8s/global-fms.yaml` 解析并缓存 `master` 兼容 `scheduling`/`routing` 镜像，按 Tier 1→2→3 自动分层用例）及 `e2e-run`（前端 `HTTP 200` 快检、Tier 1/2 失败 Fast-Fail、规范 `"passed"` 台账记录、`try/finally` 等在途 run 终结后自动 `--restore` 归还）；
- 更新 `/Users/wa/fabu/code/.agents/skills/wuan-auto-dev/scripts/auto_dev.py` 与 `SKILL.md`（Step 3.4 收敛为确定性 CLI 子命令）；全量单测 `30/30 PASS` 且完成 `dev13`/`50.13`/`50.16`/`50.12` 只读干跑实证；
- 完成全 Agent 软链同步（`sync-skills.py` / `--audit` 全一致）并备份至 `company/fabu/workspace/wuan-auto-dev/`（排除 `PROCESSED_TICKETS.md`）；未自动 `git commit`。
