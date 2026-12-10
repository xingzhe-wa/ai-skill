# company/fabu — 飞步工作站自定义 Skill 权威源备份

本目录备份本机**自建** Skill 的双层权威源与全 Agent 一键同步工具，用于工作站迁移与灾备恢复。

> 第三方 Skill（superpowers / impeccable 等）**不入本仓**，仅登记在 [`EXTERNAL.md`](EXTERNAL.md)，含来源与安装命令。

## 目录结构

```text
company/fabu/
├── README.md           # 本说明（结构、清单、还原与回灌）
├── CHANGELOG.md        # 备份迭代记录
├── EXTERNAL.md         # 第三方 Skill 登记（不入库，含安装方式）
├── MIGRATION.md        # 工作站迁移清单（源：~/.agents/MIGRATION.md）
├── sync-skills.py      # 全 Agent 软链同步与体检脚本（源：~/.agents/sync-skills.py）
├── personal/           # 个人通用权威源（15 个，源：~/.agents/skills/）
└── workspace/          # 公司/PSA 工作区权威源（12 个，源：/Users/wa/fabu/code/.agents/skills/）
```

## 收录清单（共 27 个）

### 1. `personal/`（15 个，原位 `~/.agents/skills/`）

| Skill | 说明 |
|---|---|
| `adapting-vpn-subscription` | 飞步内网 Clash/FlClash 订阅规则自动适配（`fake-ip-filter` / `nameserver-policy` / `fabu.ai DIRECT`） |
| `baoxiao` | 滴滴出行行程报销单 PDF 自动填入「杭州飞步费用报销单」并输出 `.xlsx` |
| `browser-ops` | 浏览器子代理操控提效规则（JumpServer、xterm、canvas、截图+DOM） |
| `cad-stop-census` | TLL / 大士港 CAD 图纸（DWG）地面标识（STOP 等）提取、统计与版本对比 |
| `deploying-locally-with-docker` | 项目构建 Docker 镜像并在本机/自测机（Windows + Docker Desktop + WSL2）跑起来，含排障 |
| `guarding-multi-project-changes` | 跨仓改动守则：proto / REST / WebSocket / Redis key / Solace topic 等契约变更前先查 projects.md |
| `localizing-web-ui-with-browser-extension` | 非侵入式 Web 中文化：用浏览器插件翻译界面，不碰源码/构建/分支 |
| `jumpserver-cli` | 通用 JumpServer 命令行只读接入（KoKo `p` 菜单 / `direct_ssh` / `jump_ssh` 与 PTY 原生回退） |
| `novel-starmap` | 故事/剧本结构可视化交互 HTML 星图生成 |
| `orchestrating-work` | 多步任务编排、子代理派发与阶段自检规则 |
| `pull-all-repos` | 递归批量 `git pull` 指定目录下全部仓库 |
| `reporting-goal-progress` | 长任务/自治目标阶段进度汇报与追踪 |
| `subagent-naming` | 并行子代理命名规范 |
| `sync-all-agent-skills` | **全 Agent Skill 同步与备份 SOP**（权威源 → 软链 → ai-skill 备份三步法） |
| `vibehub` | Vibe Coding 准确术语识别与对照说明 |

### 2. `workspace/`（12 个，原位 `/Users/wa/fabu/code/.agents/skills/`）

| Skill | 说明 |
|---|---|
| `diag-pipeline-handoff` | 诊断平台（`fms-diagnose`）与执行流水线（`psa-pipeline`）跨仓架构边界与交接契约 |
| `e2e-sim-repro` | `fms-e2e-platform` 轻仿真复现与修后验证 SOP |
| `fms-ui-accept` | FMS 测试环境一键 UI 验收（headless 独立 Chrome，不抢焦点；YAML 用例 + 自动选车 + DOM 断言 + 后端取证，7 个验收点约 2 分钟） |
| `monthly-okr` | 月度 OKR 四源采集、复盘统一版式与 ONES Wiki 读写 |
| `psa-env-log-triage` | **日志取证环境闸门**：公司内网 vs 客户现场 SIT 的通路选择、环境地图与证据链倒推约束 |
| `psa-pipeline-context` | PSA 智能诊断平台架构、安全门禁与跨仓运维手册 |
| `fms-docs-sync` | 让 `docs/fms-solace-handlers` 解析系列跟上相关仓主分支，机械部分自动落地、正文逐篇核 |
| `sim-test-triage` | 需求/现场问题到验证阶段时，先判定走轻仿真、E2E YAML、world .scn 还是车端重仿真 |
| `sync-repos` | 同步 workspace：从 hosts.conf 多机取并集、克隆缺失仓、只 fetch 不合并，跑完弹结果框 |
| `sync-sessions` | 三台开发机的 Claude Code session 取并集，让 `claude --resume` 在任一台都能续上 |
| `temp-doc` | 独立解析类产出文档落到 workspace `docs/` 并登记索引 |
| `weekly-report` | 全仓周提交自动采集与 ONES Wiki 原生块周报实时同步 |

## 同步规则（三步法，缺一不可）

用户说「走一遍 sync-skill」「同步所有 agent」，指的是把下面三件事全部做完：

```bash
# ① 实体写进权威源（只存一份，Agent 目录不放实体）
#    个人通用 → ~/.agents/skills/<name>
#    公司项目 → /Users/wa/fabu/code/.agents/skills/<name>

# ② 铺软链让所有 Agent 共用
python3 ~/.agents/sync-skills.py --dry-run   # 先看变更
python3 ~/.agents/sync-skills.py             # 再执行
python3 ~/.agents/sync-skills.py --audit     # 体检覆盖率

# ③ 备份进本仓（个人 → personal/，工作区 → workspace/）并记 CHANGELOG
```

完整操作手册见 Skill `sync-all-agent-skills`（`personal/sync-all-agent-skills/`）。

**Agent 目标清单（8 个）**：`~/.config/magpie/library/skills`、`~/.claude/skills`、`~/.codex/skills`、`~/.cursor/skills`、`~/.gemini/config/skills`、`~/.dsh/skills`、`~/.zcode/skills`、`~/.cc-switch/skills`

## 新工作站一键还原

```bash
# 1. 还原两层权威源与同步工具
mkdir -p ~/.agents/skills /Users/wa/fabu/code/.agents/skills
rsync -a company/fabu/personal/ ~/.agents/skills/
rsync -a company/fabu/workspace/ /Users/wa/fabu/code/.agents/skills/
cp company/fabu/sync-skills.py ~/.agents/sync-skills.py
cp company/fabu/MIGRATION.md ~/.agents/MIGRATION.md
chmod +x ~/.agents/sync-skills.py

# 2. 还原第三方 Skill（见 EXTERNAL.md 逐个安装）
git clone https://github.com/obra/superpowers.git ~/.agents/superpowers

# 3. 一键铺平软链至全部 Agent 并体检
python3 ~/.agents/sync-skills.py
python3 ~/.agents/sync-skills.py --audit
```

> 若新机需要 `weekly-report` / `monthly-okr` 的 ONES Wiki 写入能力，请在新机执行对应脚本的 `setup-auth` 生成本机 `0600` 凭据 `~/.config/ones-wiki-okr/auth.json`（凭据绝不入库）。

## 后续增量回灌本备份

当本机权威源有新增或修改时，从权威源单向回灌本目录（跳过软链、缓存与系统元数据）：

```bash
python3 - <<'PY'
import shutil
from pathlib import Path

dst = Path("/Users/wa/workfile/ai/ai-skill/company/fabu")
ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")

for sub, src in [("personal", Path.home() / ".agents/skills"),
                 ("workspace", Path("/Users/wa/fabu/code/.agents/skills"))]:
    target_root = dst / sub
    for p in sorted(src.iterdir()):
        # 只同步实体目录，跳过软链（指向 pstack/superpowers 等他处）
        if p.name.startswith(".") or p.is_symlink() or not p.is_dir() or not (p / "SKILL.md").is_file():
            continue
        t = target_root / p.name
        if t.exists():
            shutil.rmtree(t)
        shutil.copytree(p, t, ignore=ignore)

shutil.copy2(Path.home() / ".agents/sync-skills.py", dst / "sync-skills.py")
shutil.copy2(Path.home() / ".agents/MIGRATION.md", dst / "MIGRATION.md")
PY
```

## 未收录说明

- **第三方 Skill**：`superpowers`（14 个，外部 git 仓）、`impeccable`、`frontend-design`、`grill-me`、`firecrawl` 等有第三方来源的，只在 [`EXTERNAL.md`](EXTERNAL.md) 登记来源与安装命令，**不备份本体**。新机按该文件安装即可。
- **工具缓存与官方内置**：`~/.claude/skills/synced/`（工具缓存）、`~/.codex/skills/.system/`（Codex 官方内置）不属于权威源，不纳入。
- **独立保留目录**：`/Users/wa/fabu/code/.claude/skills`（独立 `.claude` 仓）与 `/Users/wa/fabu/workspace/.claude/skills` 暂未纳入本次收敛。
- **涉密凭据**：`~/.config/ones-wiki-okr/auth.json` 等个人鉴权文件与备份缓存（`__pycache__`、`.pyc`、`.DS_Store`）均已排除。