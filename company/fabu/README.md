# company/fabu — 飞步工作站自定义 Skill 权威源备份

本目录用于备份本机已收敛的双层自定义 Skill 权威源与全 Agent 一键同步工具，便于工作站迁移与灾备恢复。

## 目录结构

```text
company/fabu/
├── README.md           # 本说明（结构、清单、还原与回灌命令）
├── CHANGELOG.md        # 备份迭代记录
├── MIGRATION.md        # 工作站迁移清单（源：~/.agents/MIGRATION.md）
├── sync-skills.py      # 全 Agent 软链同步与体检脚本（源：~/.agents/sync-skills.py）
├── personal/           # 个人通用权威源（13 个，源：~/.agents/skills/）
└── workspace/          # 公司/PSA 工作区权威源（6 个，源：/Users/wa/fabu/code/.agents/skills/）
```

## 收录清单（共 19 个）

### 1. `personal/`（13 个，原位 `~/.agents/skills/`）

| Skill | 说明 |
|---|---|
| `adapting-vpn-subscription` | 飞步内网 Clash/FlClash 订阅规则自动适配（`fake-ip-filter` / `nameserver-policy` / `fabu.ai DIRECT`） |
| `baoxiao` | 滴滴出行行程报销单 PDF 自动填入「杭州飞步费用报销单」并输出 `.xlsx` |
| `browser-ops` | 浏览器子代理操控提效规则（JumpServer、xterm、canvas、截图+DOM） |
| `cad-stop-census` | TLL / 大士港 CAD 图纸（DWG）地面标识（STOP 等）提取、统计与版本对比 |
| `firecrawl` | Firecrawl CLI 网页抓取与检索工作流 |
| `grill-me` | 方案/设计深度追问与决策树对齐 |
| `jumpserver-cli` | 通用 JumpServer 命令行只读接入（KoKo `p` 菜单 / `direct_ssh` / `jump_ssh` 与 PTY 原生回退） |
| `novel-starmap` | 故事/剧本结构可视化交互 HTML 星图生成 |
| `orchestrating-work` | 多步任务编排、子代理派发与阶段自检规则 |
| `pull-all-repos` | 递归批量 `git pull` 指定目录下全部仓库 |
| `reporting-goal-progress` | 长任务/自治目标阶段进度汇报与追踪 |
| `subagent-naming` | 并行子代理命名规范 |
| `vibehub` | Vibe Coding 准确术语识别与对照说明 |

### 2. `workspace/`（6 个，原位 `/Users/wa/fabu/code/.agents/skills/`）

| Skill | 说明 |
|---|---|
| `diag-pipeline-handoff` | 诊断平台（`fms-diagnose`）与执行流水线（`psa-pipeline`）跨仓架构边界与交接契约 |
| `fms-ui-accept` | FMS 测试环境一键 UI 验收（headless 独立 Chrome，不抢焦点；YAML 用例 + 自动选车 + DOM 断言 + 后端取证，7 个验收点约 2 分钟） |
| `e2e-sim-repro` | `fms-e2e-platform` 轻仿真复现与修后验证 SOP |
| `monthly-okr` | 月度 OKR 四源采集、复盘统一版式与 ONES Wiki 读写 |
| `psa-pipeline-context` | PSA 智能诊断平台架构、安全门禁与跨仓运维手册 |
| `weekly-report` | 全仓周提交自动采集与 ONES Wiki 原生块周报实时同步 |

## 新工作站一键还原

```bash
# 1. 还原两层权威源与同步工具
mkdir -p ~/.agents/skills /Users/wa/fabu/code/.agents/skills
rsync -a company/fabu/personal/ ~/.agents/skills/
rsync -a company/fabu/workspace/ /Users/wa/fabu/code/.agents/skills/
cp company/fabu/sync-skills.py ~/.agents/sync-skills.py
cp company/fabu/MIGRATION.md ~/.agents/MIGRATION.md
chmod +x ~/.agents/sync-skills.py

# 2. 一键铺平软链至本机全部 Agent 目录并体检
python3 ~/.agents/sync-skills.py
python3 ~/.agents/sync-skills.py --audit
```

> 若新机需要 `weekly-report` / `monthly-okr` 的 ONES Wiki 写入能力，请在新机执行对应脚本的 `setup-auth` 生成本机 `0600` 凭据 `~/.config/ones-wiki-okr/auth.json`（凭据绝不入库）。

## 后续增量回灌本备份

当本机权威源有新增或修改时，可从权威源单向回灌到本目录（跳过软链、缓存与系统元数据）：

```bash
# 仅同步真实目录（忽略 ~/.agents/skills 中指向 workspace/superpowers 的软链）
python3 - <<'PY'
import shutil
from pathlib import Path

dst = Path("company/fabu")
ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")

for sub, src in [("personal", Path.home() / ".agents/skills"), ("workspace", Path("/Users/wa/fabu/code/.agents/skills"))]:
    target_root = dst / sub
    for p in sorted(src.iterdir()):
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

- **外部托管源**：`~/.agents/superpowers/skills`、`~/.claude/skills/synced/`、`~/.codex/skills/.system/` 在新机重装客户端或重新 `git clone` 即可获得，不入本备份。
- **独立保留目录**：`/Users/wa/fabu/code/.claude/skills`（独立 `.claude` 仓）与 `/Users/wa/fabu/workspace/.claude/skills` 暂未纳入本次收敛与备份。
- **涉密凭据**：`~/.config/ones-wiki-okr/auth.json` 等个人鉴权文件与备份缓存（`__pycache__`、`.pyc`、`.DS_Store`）均已排除。
