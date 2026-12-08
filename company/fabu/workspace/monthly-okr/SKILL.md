---
name: monthly-okr
description: >-
  End-of-month OKR review, reconciliation, and next-month planning workflow for PSA business
  projects (fms-server, fms-display, esb_bridge, fms-protocol, fms-simulate, fms-e2e-platform)
  and psa-pipeline / diagnosis ecosystem. Automatically collects 4 evidence sources (local git
  commits, ONES FMS work items, ONES Wiki weekly reports & prior OKR, psa-pipeline CURRENT/ITERATIONS),
  rewrites/updates the current month OKR with unified 6-column formatting and status tags, drafts
  next month OKR, backs up existing pages, previews for user confirmation, and creates/updates
  ONES Wiki pages under 系统平台组 > 个人成长 > 吴安 > OKR (Nr7wae6P). Activate at month-end or
  whenever the user asks to review, update, unify, or plan monthly OKR in ONES Wiki.
---

# 月度 OKR 复盘调整与下月规划（`monthly-okr`）

每月末（或用户要求整理/更新月度 OKR 时），按本技能基于**真实四源产出**调整当月 OKR（补齐月内新增交付、标注策略调整项与量化结果），并规划下月 OKR，以统一专业版式经脚本落地至 ONES Wiki `系统平台组 > 个人成长 > 吴安 > OKR`（`team=XFjaUSGp`, `space=3YtWT8bx`, `parent=Nr7wae6P`）。

> 统一 6 列版式规范、状态标签与专业写作标准见 [references/okr-template-and-rules.md](./references/okr-template-and-rules.md)。

---

## 0. 幂等校验（强制前置门禁，先于一切采集/生成/写入）

每次激活本技能，先跑幂等校验脚本：单次 API 调用拉取 OKR 目录树（含各页 `CreatedTime`），将目标月页面**创建日期**与当前日期按年月日比较，偏移量 ≤ 阈值（默认 2 天）即判定「就近已生成」：

```bash
python3 /Users/wa/fabu/code/.agents/skills/monthly-okr/scripts/check_okr_idempotency.py --month YYYY-MM [--threshold 2]
```

- 退出码 `0 = SKIP`：幂等命中，向用户汇报校验结论（页面、创建日、偏移天数）后**直接结束**，不采集、不生成、不写入；
- 退出码 `1 = PROCEED`：页面不存在（需新建）或创建日期偏移超阈值（可复盘调整），进入 Step 1；
- 退出码 `2 = ERROR`：ONES 读取失败，如实告知用户并由其决策。

---

## 1. 五步标准执行流程

### Step 1：四源自动采集（`collect_monthly_work.py`）
运行采集脚本汇总当月（`YYYY-MM`）实绩与下月在办任务：
```bash
python3 /Users/wa/fabu/code/.agents/skills/monthly-okr/scripts/collect_monthly_work.py --month YYYY-MM --out /tmp/work-YYYY-MM.json
```
脚本自动交叉拉取四个数据源：
1. **本地 Git 提交**：`psa-ahtfms/*`、`psa-pipeline`、`fms/{fms-diagnose,fms-e2e-platform,fms-simulate,diag-registry,diag-packs,ones-issue-analysis}` 当月提交（按 `wuan`/`吴安` 归集并去重，同时统计 `psa-pipeline` 版本区间与提交数）。
2. **ONES 国际版 FMS 工单**：按用户 UUID `UhR21gFD` 与当月提交涉及的 `CPYF10-*` 编号拉取需求/缺陷状态、迭代（`sprint`）及下月在办/待办清单。
3. **ONES Wiki 文档**：读取 `吴安 > OKR`（`Nr7wae6P`）下现有当月 OKR 与上月 OKR，以及 `吴安 > 周报`（`G2BQJjwC`）下当月全部周报。
4. **`psa-pipeline` 进展基线**：读取 `psa-pipeline/docs/CURRENT.md` 与 `psa-pipeline/ITERATIONS.md` 当月迭代记录。

### Step 2：核对差异并调整当月 OKR（复盘与纠偏）
对照「月初原定 OKR」与「Step 1 四源实绩」，逐项核对并生成调整后的当月 OKR JSON 规格：
- **补齐漏项**：确保 **PSA 业务项目交付** 与 **`psa-pipeline`/诊断生态** 两大板块完整入表，不得遗漏重大业务需求或线上关键缺陷治理。
- **如实更新结果与完成度**：以月末实际版本、工单号、测试/验收数据重写「本期结果」和「完成度」。
- **显式标记策略变化**：对月内因决策变化而暂停或改向的 KR（如暂停自动改码修复、转向诊断解耦），使用 `🔄 范围调整` 或 `⏸️ 策略暂停` 并在「关键调整与复盘说明」写清原因与承接去向。
- **修正元数据与口径**：核准 `OKR 时间范围`（如 `2026年11月（Q4）`），行文风格统一对齐周报专业口径（业务价值先行、量化证据、去掉零散口语和过时内部草稿号）。

### Step 3：规划下月 OKR
结合以下输入起草下月 OKR JSON 规格：
- ONES 国际版 FMS 下月在办/待办的需求与缺陷（归类为 `O1 PSA 业务需求与缺陷高质量交付`）；
- 当月复盘延续项与下月技术战略主线（如 `psa-pipeline` 解耦、E2E 仿真复现、灰度收口等，拆分为 `O2`–`O4`）；
- 所有下月 KR 初始完成度标 `0%`，状态标 `📋 计划中`，衡量标准必须可量化验收。

### Step 4：备份旧版 + 预览确认（默认 Dry-Run，强制门禁）
使用 `ones_wiki_okr.py` 对两份 OKR 规格执行干跑预览与旧版备份：
```bash
# 更新当月 OKR（干跑：自动备份旧页 JSON + 打印完整 Markdown 预览，不写入）
python3 /Users/wa/fabu/code/.agents/skills/monthly-okr/scripts/ones_wiki_okr.py publish \
  --spec <cur-month-okr.json> --page <cur_page_uuid>

# 新建下月 OKR（干跑：检查是否已存在同名页 + 打印预览，不写入）
python3 /Users/wa/fabu/code/.agents/skills/monthly-okr/scripts/ones_wiki_okr.py publish \
  --spec <next-month-okr.json> --create --parent Nr7wae6P
```
将两份完整预览发给用户复核，确认 O/KR 文案、完成度、状态与下月排期无误后再进入 Step 5。

### Step 5：带 `--apply` 写入 ONES Wiki 并回读校验
用户明确确认后，加 `--apply` 落地：
- 更新当月页面：`POST /wiki/api/wiki/team/XFjaUSGp/online_page/{uuid}/publish`（如标题变更同步调 `/page/{uuid}/update_title`）；
- 新建下月页面：`POST /wiki/api/wiki/team/XFjaUSGp/online_pages/add`（`space_uuid=3YtWT8bx`, `parent_uuid=Nr7wae6P`）并发布正文；
- 写入完成后脚本自动回读验证页面标题、版本号与块数，返回可点击的 ONES Wiki 页面链接。

---

## 2. 鉴权与安全红线

1. **读写分离**：只读操作（采集、列目录、读旧页、备份）统一走公司 `dataplatform.fabu.ai` 服务令牌；写入/新建必须使用个人 ONES 账号鉴权（因为 `dataplatform` 令牌在个人空间为 `can_edit=false`）。
2. **零密钥泄露**：
   - 个人 ONES 凭据仅存于用户本机私有目录 `~/.config/ones-wiki-okr/auth.json`（权限 `0600`，绝不进入任何代码仓、Skill 文档、命令行参数、日志或回显）；
   - 首次配置运行 `python3 .../ones_wiki_okr.py setup-auth`（经 `getpass` 无回显输入并核验登录）；
   - 严禁读取 `psa-pipeline-config/` 或 `providers.json` 等其它系统配置目录。
3. **写前必备份**：任何 `--apply` 覆盖已有页面前，脚本强制先将原页面完整 JSON 备份到 `~/.config/ones-wiki-okr/backups/<page_uuid>-<ts>.json`。
