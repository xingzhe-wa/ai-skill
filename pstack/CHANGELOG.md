# Changelog

## 2026-12-28 (v3.1.1)

- **消除长文与 `ask_question` 同回合自相矛盾，并清理不兼容上游与重叠自动触发（基于 `babf571f` 与 7/14 天全栈审计）**：
  - 修改 `grilling`、`grill-me`、`ketchup`、`sharpen`、`in-your-own-words` 5 个交互 Skill，对齐「双模式防吞工具协议」：`grilling`/`grill-me`/`in-your-own-words` 查清事实后统一使用 `0` 字或 `≤120` 字直接调结构化提问工具；`ketchup`/`sharpen` 在存在多方案待拍板时压短正文（`≤250` 字）把选项直接装进卡片，或先写 Artifact 再以 `0` 字正文调工具；
  - `grill-me` 与 `vibehub` 新增 `disable-model-invocation: true` 改为显式斜杠触发，消除重复自动发现与短正文干扰；
  - 从 `manifest.json` 的 `mattpocock-skills` 白名单移除 3 个不兼容项（`to-spec`、`to-tickets`、`improve-codebase-architecture`），保留 7 项干净技能并同步更新 `ask-wuan` 与外部源清单。

## 2026-12-24 (v3.1.0)

- **去总控叠层，回归宿主原生**：
  - 移除 `pstack/skills/wuan-mode/` 总控（将通用的 `multi-agent-adapter.md`、`worker.md` 与特种剧本 `playbooks/` 迁至 `ask-wuan/`，将 `eval.md` 迁至 `no-prose/`），避免与 Antigravity 原生 `Plan/Execution`、`<skills>` 路由及 `ask_question` 叠床架屋；`pstack/skills/` 精简为 20 个零重叠原子/覆写 Skill；
  - 对齐 `ask_question` 门禁口径：多分支/多方案拍板必调结构化提问工具，单一二元确认（如「是否提交推送？」）放行纯文本，不再被硬拦截拖慢。

## 2026-12-24 (v3.0.1)

- 根治多轮对话高频遗漏 `ask_question` 问题（基于 `21e381d3` / `d4fab91f` / `ce75e6fd` 三份真实会话轨迹取证）：
  - **高优先级覆写外部冲突 Skill**：在 `pstack/skills/` 新增 `grilling` 与 `grill-me`（`priority: 30`，自动覆盖上游 `mattpocock/skills` 纯文本 `❓ Q1` 模板与本机旧版写死 `AskUserQuestion` 的残留目录），强制绑定当前宿主结构化提问工具（Antigravity 为 `ask_question`）并一次打包前沿选项；
  - **加固核心交互技能与红线**：补齐 `ketchup`、`in-your-own-words`、`sharpen`、`wuan-mode`（含提交/推送/部署确认）与 `multi-agent-adapter.md` 的强制结构化提问门禁，移除“简单是非题用纯文本”诱导口子，禁止只输出“下面开始对齐/你可以直接回复拍板”就结束回合；
  - `pstack/skills/` 顶层入口由 19 项增至 21 项；同步清理 `company/fabu/EXTERNAL.md` 中旧 `grill-me` 手工条目；
  - **移除 `superpowers` 默认同步**：从 `manifest.json` 移除 `obra/superpowers` 上游项（不再向本机各 Agent 铺出这 14 个重叠 Skill），彻底消除 `using-superpowers` / `brainstorming` 对 `wuan-mode` 与 `ask_question` 全局规则的干扰。

## 2026-12-22 (v3.0.0)

- 重构 `wuan-mode` 为 **v3 确定性短链总控 + 内建双层人话输出契约**，解决诊断场景注意力分散、结论默认不走 `/bro` 看不懂、以及 0→1 解 Issue 编排税过高的问题：
  - **任务原型硬分诊（3 条互斥确定性短链）**：拆分 `轨道 A｜纯诊断（Diagnose）`（≤3 条排序假设 + 上下文隔离取证 + 2 次熔断）、`轨道 B｜0→1 一站式解 Issue（Issue-to-Diff）`（明确问题 0 热身直通 + 首信号定位 + 最小改动与真实运行面自证）、`轨道 C｜高危架构/跨仓（High-Risk）`（`/grilling` → `/architect` + `/blast-radius` → 切片 `/tdd` + `/interrogate`）；定期治理与冷门技能折叠至按需渐进式披露索引，日常 90% 任务零外跳开工；
  - **内建双层人话输出契约**：把 `/bro` 去黑话原则直接内化为默认第一层出口（3–6 句人话结论置顶，专业词当场附白话解释），第二层置底精炼源码行号、命令输出与证据等级，无需事后返工喊 `/bro`；
  - 同步更新 `pstack/skills/wuan-mode/worker.md`（补充诊断子代理上下文隔离汇报契约）、`playbooks/runtime-forensics.md`、`pstack/skills/sharpen/SKILL.md`、`pstack/skills/ask-wuan/SKILL.md`、`pstack/README.md` 与仓根 `README.md`；
  - 盲测对照实证（隔离副本 v2 vs v3）：纯诊断场景 v3 零外跳读 SKILL（2→1）、显式假设证伪表收敛且首遍即人话交付；0→1 解 Issue 场景 v3 规划轮次 13→8（-38%）、工具调用 17→12（-29%）、零外跳读 SKILL（3→1），4/4 红→绿单测质量持平；本仓 Doctor 12/12 PASS、T1–T10 8/8 OK。

## 2026-12-21 (v2.5.0)

- 新增**本仓跨平台验收 Skill** `personal/skills/verify-ai-skill/`（/create-verification-skill 落地），把 Windows 首启事故与对抗审查发现固化为可重复检查，防 Mac 维护时重蹈覆辙：
  - `scripts/verify/doctor_portability.py`：10 条静态规则（R1 pwd try-import / R2 UTF-8 reconfigure / R3 HOME 兜底 / R4 junction 感知 / R5 安装模式大小写敏感红线 / R6 测试 env 白名单 / R7 沙箱不入仓 / R8 T9 劫持防线 / R9 junction 感知断言 / R10 main 走 _env_home），每条注释标注事故源；`--probe-links` 加做链接形态往返与悬空链探针；自身同样强制 UTF-8 输出；
  - `verify-ai-skill/features/` 活功能地图：索引 + 5 个核心功能卡（bootstrap 首启 / sync 幂等铺链 / fail-closed 白名单 / self-update 回执驱动 / install-mode 判定），SKILL.md 含**平台期望矩阵**（Mac/Windows 各维度期望对照）与验收流程（Doctor → T1–T9 → 证据落盘 → Cleanup）；
  - 验证：Windows 机端到端自证——Doctor 12/12 PASS、T1–T9 6过1跳(T9 预期 skip)、负向对照实证 Doctor 能抓住注入的 R5 违规（注入实验写坏引擎文件的事故与 git restore 处置已记入 Gotchas）；Mac 侧 7/7 待主力机下次维护实跑（已在证据 summary 标注）；
  - `personal/skills/` 顶层 7→8 项，README 同步；`.verify-evidence/` 入 gitignore（验收证据只留本地）。

## 2026-12-21 (v2.4.0)

- `scripts/ai_skill.py` 完成 **Windows 原生兼容**，首次在 Windows 工作机（无管理员权限、无符号链接特权）跑通全链路同步：
  - `import pwd` 改为 try-import（Windows 回退 `Path.home()`），新增跨平台 `_env_home()`（`HOME` 优先、`USERPROFILE` 兜底），修复测试沙箱只注入 `HOME` 时的启动崩溃；
  - 新增链接三助手 `_is_link` / `_read_link_raw` / `_link_resolved` / `_make_link`：Windows 下统一识别 symlink + junction（reparse 属性），普通用户无 SeCreateSymbolicLinkPrivilege 时自动降级为 junction（`_winapi.CreateJunction`），并剥离 `\\?\` 前缀保证幂等判定；
  - `main()` 入口强制 `stdout/stderr` UTF-8 输出（Windows GBK 管道下 `✓` 触发 `UnicodeEncodeError` 的修复）；
  - `_infer_install_mode` 保持原始大小写敏感判定并补充注释：macOS 系统根 `/Users`（大写）与共享账号特征目录 `<home>/users`（小写）正是靠大小写区分，lowercase 改造会把 `/Users/<user>/proj` 全部误判成 `workspace-isolated`（Windows 的 `C:\Users\<name>` 在敏感比较下同样正确，无需放宽）；
  - `scripts/tests/test_ai_skill.py` 适配：全部子进程保持 `{PATH, HOME, PYTHONIOENCODING}` 白名单隔离（全量继承已实证会被父进程 `GIT_DIR` 改道 git 操作、`PYTHONPATH` 阴影致 import 崩溃，故注入类变量必须剥离）、子进程统一 `encoding="utf-8"` 读取、`is_symlink` 断言改用与引擎一致的 junction 感知助手、沙箱 setUp 增加防劫持保险丝（祖先链出现真实安装回执即 Fail-Closed 拒跑——回执查找会沿 cwd 祖先命中它，Windows Temp 在 %USERPROFILE% 子树 / Mac 开发者把仓放在 `~` 下时都可能踩中）；`.gitignore` 补 `__pycache__/`；
  - 验证：T1–T9 全绿（39s），真实机 `bootstrap --profile company/fabu/profile.json` + `update` + `audit`（含 profile）全部 exit 0——6 个已装 Agent（magpie/claude/codex/gemini/dsh/cc-switch）各铺 57 个纯 junction（pstack 19 + personal 7 + fabu-personal 5 + home 1 + mattpocock 10 + superpowers 15），0 散落实体，`cursor`/`zcode` 未装自动跳过。

## 2026-12-18 (v2.3.0)

- 优化 `wuan-mode` 需求颗粒度评估精度并打通 `sharpen` 总控内联串联链路（经 14 组隔离对照实验验证）：
  - `pstack/skills/wuan-mode/SKILL.md`：新增「前筛颗粒度（缺判据先内联 `/sharpen`）」与「读码后动态升档（牵动 ≥2 模块共享契约或含不变量约束注释即从 ① 升入 ②）」，落实「分歧门控直通」与「均衡门槛」策略，并在 ②/③ 档推荐链补全 `/sharpen` 与 `/figure-it-out`；
  - `pstack/skills/sharpen/SKILL.md`：移除触发排他句，拆分「独立调用 `/sharpen`（只改写不执行）」与「总控内联（经 `/wuan-mode` 补齐 4 要素与客观判据后交回总控推进）」双模式契约，消除路由死锁；
  - 同步校准 `pstack/skills/ask-wuan/SKILL.md` 与 `pstack/README.md` 引用口径，保持 `wuan-mode` 薄总控体积受控。

## 2026-12-14 (v2.2.0)

- 新增跨所有工作机（独占 Mac / 共享账号开发机 / 新公司新机）的**零参数自更新闭环**：
  - `scripts/ai_skill.py` 的 `bootstrap` 自动落盘本机安装回执 `.ai-skill-install.json`（记录 `mode`/`repo_path`/`target_home`/`profile`/`agents`/`no_superpowers`/`no_prune`）；
  - 新增 `self-update` 子命令：按「显式 `--receipt` → `$PWD` 向上查找 → `$HOME` 回落」确定性定位回执，支持脏仓跳过自身 `pull` 保留本地改动、`ai-skill` 自身更新后 `os.execv` 自动重入新版引擎、外部源 Fail-Closed 校验与共享账号无回执 Fail-Closed 熔断；
  - 新增极轻显式技能 `pstack/skills/update-skills/`（`disable-model-invocation: true` + `agents/openai.yaml`，顶层 Skill 扩充至 19 项），并在 `ask-wuan` 路由表补齐入口；
  - `scripts/tests/test_ai_skill.py` 补齐 T6–T9 隔离沙箱端到端测试（双回执隔离、真实 `os.execv` 重入、脏仓跳过、共享账号无回执熔断）。

## 2026-12-14 (v2.1.0)

- 新增纯只读选技与阶段边界导航助手 `pstack/skills/ask-wuan/`（适配自 `mattpocock/skills` 的 `ask-matt` + `PHASE-BOUNDARIES.md` × `poteto-help`），顶层 Skill 由 17 项扩充至 18 项：
  - 与 `wuan-mode`（执行态总控）严格划界：`ask-wuan` 仅负责选技路由与阶段边界 5 选 1 上下文切换决策（`Continue` / `/clear` / `/handoff` / `Subagent` / `/compact`），绝不越权改码；
  - 依托仓根 `manifest.json` + 本机实际已装目录核对防目录漂移，并配置 `disable-model-invocation: true` + `agents/openai.yaml`；
- 仓根新增声明式清单 `manifest.json` 与统一自举/更新/同步/体检引擎 `scripts/ai_skill.py`（含 5 场景隔离沙箱单测 `scripts/tests/test_ai_skill.py`），支持换机/换公司单仓 1 条命令自动以 HTTPS 拉取 `mattpocock/skills`（白名单 10 项）与 `obra/superpowers` 并执行 Fail-Closed 校验。

## 2026-12-14 (v2.0.0)

- 重构 `wuan-mode` 为 **v2 薄总控路由器**（融合 `pstack` 工程棘轮 × `mattpocock/skills` 5 阶段纪律），解决 v1 结构性偏重、DSH 原语映射过时、私有项目耦合与 `superpowers` 冲突问题：
  - **显著瘦身与单跳直达**：删除 6 份与原子技能重叠的通用剧本（`bug-fix`/`feature`/`refactoring`/`investigation`/`pause-safely`/`session-pickup`）以及 `references/principles.md`、`references/vibecoding-playbook.md`（-8 文件），将 5 条核心铁律内联至 `wuan-mode/SKILL.md`，仅保留 4 份无原子替代的特种剧本（`prototype`/`visual-parity`/`runtime-forensics`/`eval`）；轻量任务冷启动由 ~3,176 tok / 2–3 跳压降至 ~1,750 tok / 1 跳直达；
  - **显式接管并屏蔽冲突流程**：激活 `/wuan-mode` 时自动屏蔽同职能的 `superpowers` 流程（`brainstorming`/`systematic-debugging`/`test-driven-development`/`writing-plans`/`finishing-a-development-branch`），并给全部 17 个 `pstack` 顶层技能补齐 `disable-model-invocation: true`（平时零自动触发目录噪音）；
  - **新增 `/bro`**：引入上游 7 行大白话降噪技能至 `pstack/skills/bro/`（顶层 Skill 扩充至 17 个）；
  - **多宿主与去耦合修正**：`references/multi-agent-adapter.md` 将 `dsh` 从 `zcode` 拆出独立成列并按真实原生工具（`subagent`/`ask_user_question`/`todo_write`/`skill`/`grep`/`glob`）修正，移除悬空引用 `/recall` 并改为按需读取；清零 `wuan-mode` 全量文件内的飞步/PSA 私有项目耦合词；
  - **5 阶段融合与降级韧性**：按 `01 需求澄清 → 02 规格拆解 → 03 实现验收 → 04 协作降噪 → 05 治理复盘` 路由 `pstack` 与第三方 `mattpocock/skills`（本地无外部 Tracker 时默认落盘 `.scratch/<slug>/`，未安装外部技能时按 1 句降级策略就地执行）。

## 2026-12-08 (v1.1.0)

- 补齐日常通用 VibeCoding 4 大心法闭环（先对齐目标 → 敢提狠要求 → 少给步骤多给目标 → 拿证据验收），顶层 Skill 由 13 个扩充至 16 个：
  - 新增 `in-your-own-words`（复述目标与真问题，模糊即反追问衔接 `grill-me`）；
  - 新增 `reframe`（词穷升维：问题辨析 → 8–12 个专家术语 + 邻域类比与失效边界 → 重写需求）；
  - 新增 `figure-it-out`（目标驱动自主闭环：可证伪完成判据 → 改前基线 → 假设循环 → TSV 审计留痕，叠加禁止自动提交红线）；
  - 新增 `wuan-mode/references/vibecoding-playbook.md`（浓缩 4 大心法、`Put in / Leave out` 提问法则与「改动类型 ↔ 证据产物」速查表）并更新 `wuan-mode/SKILL.md`、`pstack/README.md` 与根 `README.md`；
  - 新增零公司耦合、零依赖跨机一键同步脚本 `pstack/scripts/install_pstack.py`（支持自动探测本机 Agent、`--dry-run` / `--audit` / `--agents` / `--create-missing` / `--copy` / `--uninstall`），并在 `pstack/README.md` 补充换电脑/新企业初始化命令与给 Agent 的一键引导 Prompt。

## 2026-12-08 (v1.0.0)

- 基于上游 `cursor/plugins/pstack`（`v0.15.51` / `ecaecf2`，MIT）完成多 Agent 精选改造与全中文权威源沉淀：
  - 新增个人总控入口 `wuan-mode`（内含「4 步棘轮」按风险分档触发规则、`worker.md`、`references/principles.md` 24 条原子原则、`references/multi-agent-adapter.md` 6-Agent 适配层及 10 个核心适配剧本）；
  - 新增 12 个精选独立 Skill：`sharpen`、`why`、`architect`、`blast-radius`、`interrogate`、`correct`、`no-prose`、`create-verification-skill`、`maintain-verification-skill`、`ketchup`、`benchmark-checklist`、`show-me-your-work`（含 `scripts/log.sh`）；
  - 叠加全局最高优先级安全覆写（禁止自动 commit/push/merge、保留先对齐再发散、保护冻结边界与坑位注释）；
  - 剔除 Cursor 专属自动化（`benny`、`make-bot-ui`、`bugbot`）、未安装外部插件依赖（`cursor-team-kit`）及缺本机运行时的重脚本（`statechart`、`watch-pr`）。
