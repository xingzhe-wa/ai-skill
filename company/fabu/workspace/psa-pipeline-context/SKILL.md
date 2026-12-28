---
name: psa-pipeline-context
description: >-
  Comprehensive architecture, workflow, security gates, ecosystem boundaries, and maintenance
  runbook for the PSA port diagnosis platform (psa-pipeline) and its reference/integration repos
  (fms/ones-issue-analysis, fms/fms-diagnose, fms/diag-registry, fms/diag-packs, fms/diagnose-all,
  fms/ai-pipeline, fms/fms-e2e-platform, dsh-superagent-prototype, LoopForge).
  Activate this skill whenever designing, debugging, modifying, testing, or deploying psa-pipeline
  or any cross-repo PSA diagnosis platform integration.
---

# PSA 诊断平台（`psa-pipeline`）开发维护上下文

在 `/Users/wa/fabu/code/psa-pipeline` 或其关联集成仓开展工作时，按本技能快速对齐全局框架与硬约束。

## 1. 开工前必检清单

1. **实时快照**：先读 `psa-pipeline/CLAUDE.md`、`psa-pipeline/docs/CURRENT.md` 与 `psa-pipeline/ITERATIONS.md` 末尾，确认当前 `HEAD`、版本号（2026-12-01 基线 `0.6.24`）、`dev13:8791` runtime 与 `active_plan`。
2. **深度项目记忆**：
   - 内部架构、13 状态机、39 节点、A1–A9 门禁、28 义务、多机运行、看门狗/预算、运维命令与 Top 踩坑 → 读 [architecture-and-workflow.md](./references/architecture-and-workflow.md)。
   - 与 `fms/ones-issue-analysis`、`fms/fms-diagnose`、`fms/*` 生态、`dsh-superagent-prototype`、`LoopForge` 的职责边界、解耦方向与协议契约 → 读 [ecosystem-and-integrations.md](./references/ecosystem-and-integrations.md)。
   - **2026 年 12 月 OKR 与四周执行路线**（O1 诊断与流水线解耦 + O2 E2E 仿真车复现为主线，O3 修复验证 1–2 单灰度收口）→ 读 [okr-202612-roadmap.md](./references/okr-202612-roadmap.md)。
3. **配套执行 Skill（按任务激活）**：
   - 涉及**诊断平台 ↔ 流水线解耦、采集器归位、对话/巡检产出标准问题记录（`IssueRecord`）交接、双头代理鉴权与防重回写** → 激活同级技能 `diag-pipeline-handoff`（`../diag-pipeline-handoff/SKILL.md`）。
   - 涉及**诊断阶段调用 `fms-e2e-platform` 起仿真车复现车辆任务行为、`adhoc-cases` + `retarget` + `expectLogs`、以及复现用例转修复回归验证** → 激活同级技能 `e2e-sim-repro`（`../e2e-sim-repro/SKILL.md`）。
   - 涉及**月末复盘调整当月 OKR、规划下月 OKR 及读写 ONES Wiki `吴安 > OKR`（`Nr7wae6P`）文档** → 激活同级技能 `monthly-okr`（`../monthly-okr/SKILL.md`）。
4. **定向防踩坑**：在 `psa-pipeline/docs/pitfalls.md`（P1–P139）中按要修改的文件检索对应条目。
5. **门禁前置**：凡涉及新会话、新工具、会话间消息、自动触发、新状态/转移、新授权路径、新渠道、新配置项，必须先填 `psa-pipeline/docs/design-gate.md`（G1–G10 + 落地前 review L1–L5）。
6. **显式模型登记**：凡加/改状态、待办（`effects`）、`.pipeline/` 产物、审计动作、事件种类、运行上限，先在 `psa-pipeline/pipeline/workflow.py` 登记（`test_workflow.py` 强对账）。
7. **跨仓变更与解耦纪律**：
   - 遵循「**诊断平台（`fms-diagnose` + `diag-registry` + `diag-packs`）负责统一数据层、采集器集成、三类基础诊断（对话实时诊断 / ONES 历史诊断 / 定时巡检）并输出问题记录；流水线（`psa-pipeline`）聚焦深度根因分析（含 E2E 仿真复现）与修复验证**」——禁止继续向 `psa-pipeline` 塞通用采集器、巡检或独立问题登记系统。
   - 改动 `diag-registry` / `diag-packs` / `fms-diagnose` / `ones-issue-analysis` / `fms-e2e-platform` 前，核对权威边界与 [ecosystem-and-integrations.md](./references/ecosystem-and-integrations.md)，外仓只推开发分支，严禁直接推 `main`/`test`（推即自动部署）。

## 2. 不可违背的红线

- **密钥零接触**：禁止读取、cat、grep `/home/portman/users/*/.config/psa-pipeline-config/`、`psa-pipeline-config/`、`<data_dir>/settings/providers.json`。
- **九条架构不变量**：Router `--tools ""` 无终端；Worker 间不通信；派活只在人叫醒的轮次；修复/配置只认研发（`config/roles.toml` fail-closed）；密钥不进 argv/日志；修复在 `bwrap --unshare-pid` 中运行；门禁 fail-closed；一单只用一家供应商；ONES 回写（A9）为可选节点。
- **中文口径**：结论、评论、报告、页面及对话回复一律中文；给 Agent 的提示词只写具体文件、命令和停止点。
- **验证与发布门禁**：
  - 高频迭代棘轮路径依赖（见 `psa-pipeline/CLAUDE.md` 与项目验收地图 `.claude/skills/verify-psa-pipeline/SKILL.md`）：动高危底座前跑 `/why` + `/architect`，同前提连败 2 次停手证伪（`attack-the-premise`），高危改动交付前跑 `/blast-radius` + `/interrogate`，每次踩新坑优先跑 `/correct` 升级进 `test_workflow.py`/`round_check.py`/行为单测而非直接堆文字，定期 `/no-prose` 消肿。
  - 关键路径改动须在 scratchpad 整仓副本（`PYTHONDONTWRITEBYTECODE=1`）做变异测试（P17/P93/P107）。
  - 改 `web/src/` 或 `pipeline/fill_rules.json` 必须 `npm run build` 且 `pipeline/web/dist/` 同提交入库。
  - 收尾跑 `tools/round_check.py --base <起点> --tests [--web]`；涉及 `diag/` 或 `vendor/` 加跑漂移/金样本检查。
  - **遵循全局最高优先级提交门禁**：禁止自动 `git commit` / `git push` / 合并发布分支；所有自检通过后把 diff 留在工作区向用户汇报并获得明确确认后再提交与推送（不绕过测试门禁）。
  - **版本号递增与 K8s 部署监听终态约束**：获准提交推送前必须递增 `pipeline/__init__.py` 的 `VERSION`（同步 `docs/CURRENT.md`）并在 commit message 中显式带版本号（如 `v0.7.2`）；向 K8s 发布分支（`test` `:30841` / 预留 `release` `:30840`）推送后不得以 `git push` 成功作为结束，必须部署并持续监听 CI 与 K8s 滚动更新，直到 Deployment 镜像切至 `:<sha8>`、Pod 达到 `1/1 Ready` 且 NodePort `/health` 返回 `ok: true`、`version == 新版本号` 及匹配的新 `web` 入口哈希才算完成（若 CI 或 kubeconfig 遇 `401/403` Token 过期，立即激活同级技能 `rancher-kubeconfig-refresh` 完成刷新与多机同步）。
- **同步文档**：`CLAUDE.md`、`docs/pitfalls.md`、`docs/design-gate.md`、`docs/CURRENT.md` 随引起变更的提交同步更新。
