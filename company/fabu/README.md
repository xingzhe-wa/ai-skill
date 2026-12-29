# company/fabu — 飞步工作站可选 Profile 覆盖层

本目录作为 `ai-skill` 仓根统一自举引擎（[scripts/ai_skill.py](../../scripts/ai_skill.py) + [manifest.json](../../manifest.json)）的**飞步（fabu.ai）专属可选 Profile 覆盖层**，只存放与飞步公司强绑定的 Skill 与工作区备份。

> - **跨公司个人通用自建 Skill（7 个）** 已迁至仓根 [`personal/skills/`](../../personal/skills/)，换公司只需 `git clone ai-skill && python3 scripts/ai_skill.py bootstrap` 即可零耦合无缝带走；
> - **外部上游 git 仓（`mattpocock/skills` 精选 7 项）** 已交由 `manifest.json` 自动拉取与更新，不再需要手工 clone；
> - **其余手工安装单文件第三方 Skill（`impeccable` 等）** 仍登记在 [`EXTERNAL.md`](EXTERNAL.md)，不入本仓。

## 目录结构

```text
company/fabu/
├── profile.json        # 飞步可选 Profile（声明公司源、独立 code-.claude 投递边界与只读观测目录）
├── sync-skills.py      # 兼容薄壳（转发至 scripts/ai_skill.py --profile company/fabu/profile.json）
├── README.md           # 本说明
├── CHANGELOG.md        # 迭代记录
├── EXTERNAL.md         # 外部第三方 Skill 登记
├── MIGRATION.md        # 工作站迁移清单
├── personal/           # 飞步强绑定个人自建 Skill（5 个）
└── workspace/          # 公司/PSA 工作区权威源备份（7 个，源：/Users/wa/fabu/code/.agents/skills/）
```

## 收录清单（飞步专属共 12 个）

### 1. `personal/`（5 个飞步强绑定个人自建）

| Skill | 说明 |
|---|---|
| `adapting-vpn-subscription` | 飞步内网 Clash/FlClash 订阅规则自动适配（`fake-ip-filter` / `nameserver-policy` / `fabu.ai DIRECT`） |
| `baoxiao` | 滴滴出行行程报销单 PDF 自动填入「杭州飞步费用报销单」并输出 `.xlsx` |
| `cad-stop-census` | TLL / 大士港 CAD 图纸（DWG）地面标识（STOP 等）提取、统计与版本对比 |
| `jumpserver-cli` | 飞步 JumpServer 命令行只读接入（KoKo `p` 菜单 / `direct_ssh` / `jump_ssh` 与 `dev2:/psa` 归档） |
| `sync-all-agent-skills` | 本机全 Agent Skill 同步与备份 SOP |

> 原先在此目录中的 7 个跨公司个人通用 Skill（`browser-ops`、`novel-starmap`、`orchestrating-work`、`pull-all-repos`、`reporting-goal-progress`、`subagent-naming`、`vibehub`）已迁至根级 `personal/skills/`，由 `manifest.json` 默认跨公司同步。

### 2. `workspace/`（7 个，原位 `/Users/wa/fabu/code/.agents/skills/`）

| Skill | 说明 |
|---|---|
| `diag-pipeline-handoff` | 诊断平台（`fms-diagnose`）与执行流水线（`psa-pipeline`）跨仓架构边界与交接契约 |
| `e2e-sim-repro` | `fms-e2e-platform` 轻仿真复现与修后验证 SOP |
| `fms-splunk-query` | FMS/PSA 代码锚定双层 Splunk 查询驱动（Fact Grain 口径收敛、Macro 全量统计 + Micro 单车全链路、黄金样本校验） |
| `fms-ui-accept` | FMS 测试环境一键 UI 验收（headless 独立 Chrome，不抢焦点；YAML 用例 + 自动选车 + DOM 断言 + 后端取证，7 个验收点约 2 分钟） |
| `monthly-okr` | 月度 OKR 四源采集、复盘统一版式与 ONES Wiki 读写 |
| `psa-env-log-triage` | **日志取证环境闸门**：公司内网 vs 客户现场 SIT 的通路选择、环境地图与证据链倒推约束 |
| `psa-pipeline-context` | PSA 智能诊断平台架构、安全门禁与跨仓运维手册 |
| `psa-sit-deploy` | PSA 现场 SIT 环境（`psa10` / `test-fabu-fms`）标准化发布流程（构包同步 + `oc login` 门禁 + `/mcp/jumpserver-deploy` 改签/发布/轮询） |
| `weekly-report` | 全仓周提交自动采集与 ONES Wiki 原生块周报实时同步 |
| `wuan-auto-dev` | wuan 个人云控 ONES 工单自动巡航、隔离交付与企微私信汇报 |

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