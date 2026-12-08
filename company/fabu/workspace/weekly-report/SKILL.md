---
name: weekly-report
description: >-
  Generate and real-time upsert (create or update) weekly work reports for Wu An (wuan) into
  ONES Wiki under 系统平台组 > 个人成长 > 吴安 > 周报 > {YYYY} > {M}月- 第{一二三四五}周.
  Automatically scans all local git repositories under /Users/wa/fabu/code for the target week's
  commits by wuan, synthesizes concise executive-ready Chinese reports (business-value grouped,
  jargon-free, matching the exact native ONES Wiz block style of prior weekly reports), backs up
  any existing page, publishes directly to ONES Wiki, and verifies read-back. Activate whenever the
  user asks to write, generate, update, or sync their weekly report (写周报 / 更新本周周报 /
  总结本周周报 / 同步周报到 ONES).
---

# 周报自动生成与 ONES Wiki 实时同步（`weekly-report`）

运行本技能后，自动采集指定周（默认**本周**）工作区全部仓库的真实提交与项目快照，按既定专业版式与去术语盲点规范生成周报，并**实时写入 ONES Wiki** `系统平台组 > 个人成长 > 吴安 > 周报 > {YYYY} > {M}月- 第{一/二/三/四/五}周`（`team=XFjaUSGp`, `space=3YtWT8bx`, `root=G2BQJjwC`）：**本周文档已存在则自动备份后更新，不存在则自动新增**。

> 版式规范、周次换算规则与去术语盲点对照表见 [references/weekly-template-and-rules.md](./references/weekly-template-and-rules.md)。

---

## 标准三步执行流程

### Step 1：采集本周真实提交与定位目标页面
运行采集脚本（默认采集今天所在周；如需补写/更新历史某周，传 `--date YYYY-MM-DD`）：
```bash
python3 /Users/wa/fabu/code/.agents/skills/weekly-report/scripts/collect_weekly_work.py [--date YYYY-MM-DD] --out /tmp/weekly-work.json
```
脚本自动完成：
1. 计算本周工作周期（`YYYY.MM.DD – YYYY.MM.DD`，周一至周五）、归属年份 `{YYYY}` 与标准标题 `{M}月- 第{一二三四五}周`（跨月周以周五所在月份归属，如 `11.30–12.04` 归为 `12月- 第一周`，`12.07–12.11` 归为 `12月- 第二周`）。
2. 递归扫描 `/Users/wa/fabu/code` 下所有 Git 仓库中作者为 `wuan`（或本机 `git config user.name`）在本周内的全部非合并提交（自动按提交标题去重跨分支 cherry-pick，同时保留分支落点与正文细节）。
3. 读取 `psa-pipeline/docs/CURRENT.md` 快照（版本号、线上运行态）并检测尚无提交的新建/未提交仓库供参考。

如想先查看目标页面是否已存在，可运行：
```bash
python3 /Users/wa/fabu/code/.agents/skills/weekly-report/scripts/ones_wiki_weekly.py resolve [--date YYYY-MM-DD]
```

### Step 2：按规范编排周报 Markdown
读取 `/tmp/weekly-work.json`，严格参照 [references/weekly-template-and-rules.md](./references/weekly-template-and-rules.md) 撰写周报 Markdown 并写入 `/tmp/weekly-report.md`：
- **格式与结构对齐历史两篇定版周报**（`11月- 第四周`、`12月- 第一周`）：
  1. `## 本周核心进展 YYYY.MM.DD – YYYY.MM.DD` + 2~3 条一级无序要点（重点加粗、仓库/版本用行内代码）；
  2. `---` 分隔线；
  3. 正文主线按**业务价值归类**（`## 一、…`、`## 二、…`、`## 三、…`），不用仓库流水账；每大模块下使用**一级有序列表（加粗主题 + 仓库/工单号）+ 二级无序列表（加粗小标题 + 1~2 句结果与价值）**，大模块之间用 `---` 隔开；
  4. `## 三/四、下周重点计划` + 2~3 条一级无序要点；
  5. 正式写入 ONES 的 Markdown **不附带**「整理口径备注（汇报前可删去）」等聊天草稿提示。
- **消除术语盲点**：所有内部缩写与底层黑话必须翻译或随文释义（例如 `Travel Buffer` → `船舶作业缓冲区间（Travel Buffer）`，`QC` → `岸桥（QC）`，`TCCS` → `车控中心（TCCS）`，`SIT` → `测试环境（SIT）`，`K8s` → `容器集群（K8s）`，不出现 `bwrap` / `heredoc` / `shim` / `Bean` / `ot-json1` 等底层实现词）。
- **事实零编造**：所有工单号、版本号、合入分支、上线状态必须来自 Step 1 真实采集结果；若周初（如周一/周二）刚产生少量提交，如实精炼汇总当前已有进展，并把本周后续待完成项写入「后续重点计划」。

### Step 3：实时写入 ONES Wiki（无则新增、有则备份更新）并回读校验
直接运行发布脚本（默认要求实时生效，传入 `--apply`；若用户明确说「先预览不发布」，则去掉 `--apply`）：
```bash
python3 /Users/wa/fabu/code/.agents/skills/weekly-report/scripts/ones_wiki_weekly.py publish \
  --markdown /tmp/weekly-report.md [--date YYYY-MM-DD] --apply
```
脚本自动完成：
1. 解析 `吴安 > 周报 (G2BQJjwC) > {YYYY}` 目录（跨年时自动创建年份目录页）。
2. 检查 `{M}月- 第{一二三四五}周` 是否已存在：
   - **已存在**：自动备份原页面完整 JSON 至 `~/.config/ones-wiki-okr/backups/`，再通过 ShareDB WebSocket 原生块更新并发布；
   - **不存在**：自动新建页面、写入原生 Wiz 块并发布。
3. 自动回读 ONES Wiki 页面校验块数与标题，输出可点击页面链接 `http://ones.fabu.ai/wiki/#/team/XFjaUSGp/space/3YtWT8bx/page/<uuid>`。

完成后向用户汇报：
- 动作结果（**已新建** / **已更新**）、页面路径、版本号与可点击 ONES Wiki 链接；
- 简明展示本次写入的周报正文摘要（方便用户直接确认或复用）。

---

## 鉴权与网络保障

1. **复用个人 ONES 鉴权**：与 `monthly-okr` 共用 `~/.config/ones-wiki-okr/auth.json`（权限 `0600`），无需重复登录；若首次使用或凭据失效，执行 `python3 .../ones_wiki_weekly.py setup-auth` 无回显录入。绝不读取 `psa-pipeline-config/` 或打印任何密钥。
2. **自动穿透本机代理假 IP**：若本机开启 Clash/Surge TUN 导致 `ones.fabu.ai` 被解析为 `198.18.0.0/15` 假 IP，脚本自动直连内网真实地址 `192.168.3.168` 并保留 `Host: ones.fabu.ai`（同时兼容 HTTP API 与 ShareDB WebSocket）。
3. **写前必备份**：任何覆盖更新已有周报前，脚本强制先将旧页完整 JSON 备份至 `~/.config/ones-wiki-okr/backups/<uuid>-<ts>.json`。
