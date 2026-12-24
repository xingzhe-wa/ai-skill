# pstack — 多 Agent 工程化迭代棘轮套件（`wuan-mode` 权威源）

本目录基于上游 [cursor/plugins/pstack](https://github.com/cursor/plugins/tree/main/pstack)（`v0.15.51`，MIT）精选改造而来，面向本机 6 个 Agent（**Claude Code / Codex / Cursor / zcode / dsh / Antigravity**）提供**单一权威源 + 软链接分发**的工程化迭代工作流。

核心目标不是把上游 60 个零散 Skill 整包平铺撑爆上下文，而是收敛为 **1 个确定性短链总控（`wuan-mode v3`）+ 1 个纯只读选技与上下文导航助手（`ask-wuan`）+ 1 个跨工作机一键自更新入口（`update-skills`）+ 18 个高价值独立/覆写 Skill**（共 21 个软链入口；除 `grilling`/`grill-me` 为覆写上游保留自动发现外，其余均配置 `disable-model-invocation: true` 不占日常自动触发目录），以「任务原型硬分诊（`Diagnose` / `Issue-to-Diff` / `High-Risk`）+ 内建双层人话输出契约」实现 90% 高频任务零外跳开工、复杂/治理场景按需渐进式单跳加载。

> **推荐优先使用仓根统一引擎** `python3 scripts/ai_skill.py bootstrap`（首次自动写入本机回执 `.ai-skill-install.json`）与 `python3 scripts/ai_skill.py self-update`（任意工作机零参数自更新）；仅需单独安装 `pstack` 19 项时可继续使用本目录 `pstack/scripts/install_pstack.py`。

## 目录结构

```text
pstack/
├── LICENSE                                  # MIT 许可与上游溯源（v0.15.51 / ecaecf2）
├── README.md                                # 本说明（含换机/新企业一键初始化指南与 Agent 引导词）
├── CHANGELOG.md                             # 迭代记录
├── scripts/
│   └── install_pstack.py                    # 零依赖独立同步脚本（仅同步 pstack 19 项；全量推荐根级 scripts/ai_skill.py）
└── skills/                                  # 19 个顶层 Skill（经脚本软链分发至各 Agent，均设 disable-model-invocation: true）
    ├── wuan-mode/                           # 确定性短链总控（v3：4 条红线 + 内建双层人话契约 + 3 条互斥短链 + 5 铁律）
    │   ├── SKILL.md
    │   ├── worker.md                        # 子代理执行契约（去自动提交/去越权）
    │   ├── references/
    │   │   └── multi-agent-adapter.md       # 6-Agent（含独立 DSH 列）按需工具/子代理/模型/路径适配表
    │   └── playbooks/                       # 仅保留 4 个无原子技能替代的特种剧本（prototype/visual-parity/runtime-forensics/eval）
    ├── ask-wuan/                            # 纯只读选技与阶段边界上下文导航顾问（适配自 mattpocock/ask-matt × poteto-help，含 PHASE-BOUNDARIES.md）
    ├── update-skills/                       # 跨工作机一键自更新入口（零硬编码定位引擎 + 读取本机回执 + 共享账号 Fail-Closed 保护）
    ├── bro/                                 # 沟通降噪：把上一条回复去黑话转大白话
    ├── in-your-own-words/                   # 先对齐目标：大白话复述目标与真问题，模糊即反追问
    ├── reframe/                             # 敢提狠要求：词穷学专业术语 + 邻域类比边界 + 重写高密度需求
    ├── sharpen/                             # 把需求打磨得更深（独立只改写 / wuan-mode 内联补判据）
    ├── figure-it-out/                       # 少给步骤多给目标：自主定判据/立基线/假设循环/留审计轨迹
    ├── grilling/                            # 覆写上游 mattpocock/grilling：强制调用宿主结构化提问工具，禁纯文本提问收尾
    ├── grill-me/                            # /grill-me 统一路由到 pstack 版 grilling（取代旧版 AskUserQuestion 实体）
    ├── why/                                 # 从 git/PR 历史取证回答「为什么这样设计」
    ├── architect/                           # 跨边界写代码前先定数据结构、类型与模块形态
    ├── blast-radius/                        # 查 diff 之外的影响面并用运行代码实证安全前提
    ├── interrogate/                         # 对抗式审查（只保留跑出实证的缺陷）
    ├── correct/                             # 重复踩坑升级为架构/类型/Lint/单测并反证
    ├── no-prose/                            # 治理文档/提示词/坑位库膨胀（代码化替代 + 消融删死文）
    ├── create-verification-skill/           # 为项目生成用户视角 Feature Map + 实证验收 Skill
    ├── maintain-verification-skill/         # 定期审计项目验收 Skill 与代码的漂移
    ├── ketchup/                             # 同步进展与「待你拍板」决策清单
    ├── benchmark-checklist/                 # 性能/质量/成功率指标防坑 7 问核查表
    └── show-me-your-work/                   # 长任务/跨机交接的追加式决策日志 TSV（含 scripts/log.sh）
```

## 与上游 `pstack` 的关键改造（安全覆写）

1. **确定性短链收敛与内建人话出口（v3）**：上游 60 个 Skill 平铺与开放大菜单易导致注意力稀释和编排税；v3 仅暴露 19 个显式命令入口（全设 `disable-model-invocation: true`），主入口收敛为 3 条互斥确定性短链（`Diagnose` / `Issue-to-Diff` / `High-Risk`）并把 `/bro` 去黑话原则内建为默认第一层人话结论契约，治理与特种剧本全部按需渐进式披露。
2. **宿主全局红线最高优先级**：
   - **禁止自动 `git commit` / `git push` / 合并发布分支**：覆盖上游自动提交与合入逻辑，验证通过的 diff 一律留在工作区等人工确认。
   - **显式接管与屏蔽冲突流程**：激活 `/wuan-mode` 时自动屏蔽同职能的 `superpowers` 流程（如 `brainstorming`/`systematic-debugging`/`writing-plans`/`test-driven-development`/`finishing-a-development-branch`），避免双套流程打架。
   - **彻底零公司耦合**：严禁跨已上线冻结边界强行重构，且全套件零私有公司路径/脚本硬编码。
   - **全中文交付 + 保护约束注释**：不盲目删除含坑位号、架构不变量、外部协议限制的约束注释。
3. **跨 6 Agent 精准去耦合**：`multi-agent-adapter.md` 将 `dsh` 独立拆列按真实原生工具（`subagent`/`ask_user_question`/`todo_write`/`skill`/`grep`/`glob`）映射，剔除 Cursor 专属自动化与模型 slug 硬编码，并改为按需读取。

## 三分钟看懂：`wuan-mode v3` 三条轨道是怎么跑的

`skills/wuan-mode/SKILL.md` 是写给 AI 看的紧凑执行指令；对人来说，可以把三条轨道想象成医院的**急诊分诊通道**——你一发话，AI 第一秒先判断你这次属于哪种活，选定一条通道后就**只按固定 3～4 步直着跑完**，不东张西望乱挑工具：

1. **轨道 A｜纯诊断（只查病因，不改代码）**
   - **什么时候进**：只想搞清哪里坏了，或同一个 Bug 连修两次还没好、怕 AI 继续瞎打补丁。
   - **实际动作**：① **先列 1～3 个最像凶手的假设**并排好序，每次查码或查日志只冲着排除其中 1 条去，不乱翻无关文件；② **脏活外包给只读小弟**：超过 200 行的日志或跨多文件检索交给子代理消化，主脑只收提纯结论（连猜两次不对立刻强制换思路）；③ **第一遍就说人话汇报**：置顶 3～6 句讲清「卡在哪 / 真因是什么 / 建议怎么修」，行号与命令放底部的证据附录。
2. **轨道 B｜0→1 解 Issue（日常 80% 的主力快车道）**
   - **什么时候进**：报错或需求明确，想从定位、修复到验证一条龙落地。
   - **实际动作**：① **零热身直奔现场**：1 轮摸清位置与改法（只有发现产品分叉才问你拍板一轮；如果读码发现竟然牵动好几个模块或含历史坑位注释，当场自动升级去走轨道 C）；② **最小改动 + 亲自跑一遍验证**：找源头只改必要几行，核心逻辑优先红→绿测试，其余跑实测复现命令；③ **人话结案 + 改动留工作区**：开头人话交代「改了哪、为什么改、测出啥结果」，diff 留在工作区等你确认，绝不自动 commit。
3. **轨道 C｜高危架构 / 跨仓大改（动大手术前的防翻车流程）**
   - **什么时候进**：要改共享协议或核心数据结构、拆状态机，或一次改动会波及多个下游项目/仓库。
   - **实际动作**：① **先盘问边界 + 查历史账**：先用选择题把隐藏条件逼出来（`/grilling`），改老代码先翻 git 历史看当年为什么这么写（`/why`）；② **画图纸 + 摸清爆炸面**：锁定数据结构与状态归属（`/architect`），再全网搜出所有受影响的调用方（`/blast-radius`）；③ **切小块写完 + 找“挑刺小弟”压测**：按垂直切片小步实现并自测，最后派独立对抗小弟拿真实命令找漏洞（`/interrogate`）；④ **人话交账**：同样先给人话总结，再附证据与跨窗交接单。

## 三种轨道实战话术案例（直接复制使用）

| 轨道 | 适用场景 | 可直接复制的话术示例 |
|---|---|---|
| **轨道 A｜纯诊断（Diagnose）** | 只查根因不改码；日志多怕跑偏；连修 2 次没好要止损 | • 「`/wuan-mode` 帮我排查 `<报错或现象>` 的根因，只读取证先别改代码，按人话告诉我结论。」<br>• 「`/wuan-mode` 我已经改了两版补丁都没修掉 `<问题>`，停下来列出假设逐条证伪。」<br>• 「`/wuan-mode` 这个接口偶发卡死/内存涨，对活进程采样取证并定位到源码行。」 |
| **轨道 B｜0→1 解 Issue（Issue-to-Diff）** | 报错/需求明确，从定位、修改到自测一条龙落地 | • 「`/wuan-mode` 帮我从 0 到 1 解决这个 issue：`<问题描述或单号>`，最小改动并跑通测试后留工作区。」<br>• 「`/wuan-mode` 按 `<报错日志/复现步骤>` 修掉这个问题并补齐防回归单测。」<br>• 「`/wuan-mode` 给 `<某模块/命令>` 加上 `<具体能力>`，如果有产品分叉先跟我确认一轮再改。」 |
| **轨道 C｜高危架构 / 跨仓（High-Risk）** | 改共享契约、重构状态机、跨多个服务或仓库 | • 「`/wuan-mode` 我要改造 `<核心模块>` 并会动到 `<下游共享接口>`，先逐条和我对齐方案、查清影响面后再切片实现。」<br>• 「`/wuan-mode` 这个需求涉及跨仓联动与历史兼容，先查当年为什么这么写并定好数据结构再写代码。」<br>• 「`/wuan-mode` 核心状态机重构前先帮我拆垂直切片并做好对抗挑刺验收，全部通过留工作区等我确认。」 |

> 提示：以上 3 轨都会自动用**第一层人话结论 + 第二层技术证据附录**格式交付；只有极少数「自己都还没想清目标或指标」的模糊想法，才需要额外先喊 `/reframe` 或 `/sharpen`。

## 换电脑 / 入职新企业：一键初始化指南

本套件**零公司耦合、零外部依赖（仅需 Python 3）**，克隆到任意目录即可在 10 秒内把 19 个 Skill 铺平到新机器上全部已安装的 Agent（`Claude Code / Codex / Cursor / Antigravity / zcode / dsh / magpie / cc-switch / ~/.agents/skills`）。

### 方式 A：直接运行一键同步脚本（推荐）

```bash
# 1. 克隆本仓库到任意本地目录
git clone https://github.com/xingzhe-wa/ai-skill.git
cd ai-skill

# 2. 预览将同步的本机 Agent 与软链（零副作用）
python3 pstack/scripts/install_pstack.py --dry-run

# 3. 一键同步并体检（自动建立 ~/.agents/pstack/skills 指针并向已装 Agent 铺软链）
python3 pstack/scripts/install_pstack.py
python3 pstack/scripts/install_pstack.py --audit
```

常用参数：
- **只同步指定 Agent**：`python3 pstack/scripts/install_pstack.py --agents claude,cursor,codex,antigravity`
- **提前预建尚未打开过的 Agent 目录**：`python3 pstack/scripts/install_pstack.py --create-missing`
- **独立拷贝而非软链回本仓**：`python3 pstack/scripts/install_pstack.py --copy`
- **无痕卸载（仅移除指向本源的软链，绝不碰实体目录）**：`python3 pstack/scripts/install_pstack.py --uninstall`
- **后续升级**：在本仓 `git pull` 后，软链模式自动即时生效；如新增了 Skill，重跑一次 `python3 pstack/scripts/install_pstack.py` 即可补齐新软链。

### 方式 B：直接丢给任意新 Agent 一句话自动初始化

换新电脑或进新公司打开任意一个 Coding Agent 后，直接把下面这段话发给它即可：

```text
请读取我本地 ai-skill 仓库里的 pstack/README.md，然后执行：
1. 先跑 python3 pstack/scripts/install_pstack.py --dry-run 预览并确认要同步的本机 Agent；
2. 执行 python3 pstack/scripts/install_pstack.py 与 --audit 完成全本机 Agent 软链同步并汇报覆盖率；
3. 如果当前工作区是一个业务代码仓，帮我按 wuan-mode 4 步棘轮检查是否需要在当前项目接入轻量维护钩子和 /create-verification-skill 验收地图（只给方案，未确认前不改业务代码、不自动 commit）。
```

### 附：与 `company/fabu/sync-skills.py` 协同（原工作站可选）

若在已有双层权威源脚本 `sync-skills.py` 的工作站上，该脚本同样兼容 `PSTACK_ROOT`（默认读取 `~/.agents/pstack/skills`），执行 `python3 ~/.agents/sync-skills.py` 会将 `pstack` 与个人/工作区 Skill 一并同步。

