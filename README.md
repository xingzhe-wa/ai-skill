# ai-skill — 单仓 Skill 自举套件 + AI 产出 Demo 归档

本仓是个人工程环境的**唯一维护入口**：换电脑或换公司时，只需拉取本仓并执行 1 条命令，统一引擎会自行拉取所需的外部上游 Skill 仓、完成白名单校验，并把全部 Skill 纯净软链到本机已装的每一个 Agent。

## 一、换电脑 / 换公司一键无缝自举

统一引擎 [`scripts/ai_skill.py`](scripts/ai_skill.py) 依据声明式清单 [`manifest.json`](manifest.json) 自动以 HTTPS 浅克隆外部源（`mattpocock/skills` 白名单 10 项）、执行 Fail-Closed 白名单校验，并将仓内跨公司通用套件（`pstack/skills/` 20 项 + `personal/skills/` 8 项）软链到本机全部已装 Agent：

```bash
git clone https://github.com/xingzhe-wa/ai-skill.git
cd ai-skill

# 新机器 / 新公司（零旧公司耦合，自动拉取外部源并铺软链）
python3 scripts/ai_skill.py bootstrap
python3 scripts/ai_skill.py audit

# 日常一键自更新（自动读本机回执：拉新 ai-skill 自身 + 自动重入新版引擎 + 更新外部源 + 刷新软链 + 体检）
python3 scripts/ai_skill.py self-update
# （或在任意 Agent 会话里直接调用 /update-skills）

# 日常仅拉取外部源最新提交（带白名单 Fail-Closed 校验与回滚提示）
python3 scripts/ai_skill.py update

# 叠加指定公司 Profile（如当前飞步工作站）
python3 scripts/ai_skill.py bootstrap --profile company/fabu/profile.json

# 作者定期巡检上游参考仓（如 cursor/plugins 稀疏拉取 pstack/）
python3 scripts/ai_skill.py check-upstream
```

> **本机回执**：首次 `bootstrap` 会在 `<target_home>/.agents/.ai-skill-install.json` 落一份纯本地回执，记录本机的安装模式（`global` / `workspace-isolated`）、仓库路径、目标目录与同步选项；`self-update` 之后一律以回执为准，**零硬编码路径**，在共享账号开发机上也会自动隔离到个人工作区、绝不误写团队共享目录。
>
> **跨平台注意事项**（单套代码，Mac/Windows 通用）：
> - Windows 无管理员权限时自动降级为 **目录 junction**（无需开发者模式）；Mac/Linux 仍为原生 symlink，行为一致；
> - 安装模式判定**大小写敏感**：macOS 系统根 `/Users`（大写）与共享账号特征目录 `<home>/users`（小写）靠大小写区分，勿"统一"大小写；
> - 回执查找沿 cwd 逐级向上直到卷根（`Path.anchor`，如 Mac `/` 或 Windows 盘符根），或遇 `AI_SKILL_CEILING_DIRS`（`os.pathsep` 分隔）即止；跨盘符工作区会自动回落 `$USER_HOME` 回执，不要在仓库内或上层目录放 `.agents/.ai-skill-install.json`；
> - `scripts/tests/test_ai_skill.py` 的引擎子进程与 `_git` 夹具均保持环境变量白名单（`PATH/HOME/PYTHONIOENCODING` + Windows 系统变量）并注入 `AI_SKILL_CEILING_DIRS` 天花板，父进程注入 `GIT_DIR`/`PYTHONPATH` 不会污染测试，T1–T10 在 Mac/Windows 全平台全绿无跳过。

### Windows 新机 3 步上手（无需管理员权限 / 开发者模式 / 编码设置）

本次跨平台改造（v2.4.0）已把 Windows 首启的所有坑修进引擎，新机零环境配置：

```powershell
git clone https://github.com/xingzhe-wa/ai-skill.git
cd ai-skill
python scripts\ai_skill.py bootstrap    # 自动拉外部源 → junction 铺满全部已装 Agent → 写回执
python scripts\ai_skill.py audit        # 体检确认（预期：0 散落实体，各 Agent 完整同步）
```

仅有的 Windows 差异（表面性，无需处理）：

- 命令用 `python` 而非 `python3`（Windows 的 Python 装完就叫 `python`）；
- 铺出来的是 **目录 junction** 而非 symlink——对 Agent 完全透明，读取行为一致；这是引擎在无 symlink 特权时的自动降级，不要手动改回 symlink；
- 需要公司层时同样是 `python scripts\ai_skill.py bootstrap --profile company/fabu/profile.json`。

备查（遇到才用，日常跳过）：

| 现象 | 处置 |
|---|---|
| `git push` 报 `HTTP2 framing layer` / `Empty reply from server` | 网络代理层问题，一条参数绕过：`git -c http.version=HTTP/1.1 -c http.postBuffer=524288000 push` |
| 终端中文乱码（GBK 控制台） | 仅显示问题：先 `chcp 65001`；引擎自身输出已强制 UTF-8，不影响功能 |
| Python 未装 | `winget install Python.Python.3.12`（引擎纯标准库，任意 Python 3.10+ 即可） |

## 二、目录结构

```text
ai-skill/
├── README.md                     # 本说明（自举用法 + 结构总览）
├── manifest.json                 # 声明式外部源清单（本地层 + runtime 自动拉取源 + reference 巡检源）
├── scripts/
│   ├── ai_skill.py               # 统一自举/更新/同步/体检引擎（纯 Python 3 标准库）
│   ├── verify/doctor_portability.py # 跨平台便携性 Doctor（10 条 AST/行为规则 + 链接探针）
│   └── tests/test_ai_skill.py    # T1–T10 隔离沙箱端到端回归测试
├── personal/
│   ├── hooks/                    # Antigravity ask_question Stop Hook、单测与脱敏 hooks.example.json
│   └── skills/                   # 跨公司个人通用自建 Skill（8 个，随单仓默认自举带走）
│   ├── browser-ops/              # 浏览器子代理操控提效规则
│   ├── novel-starmap/            # 故事/剧本结构可视化 HTML 星图
│   ├── orchestrating-work/       # 多步任务编排、子代理派发与阶段自检
│   ├── pull-all-repos/           # 递归批量 git pull 指定目录下全部仓库
│   ├── reporting-goal-progress/  # 长任务/自治目标阶段进度汇报
│   ├── subagent-naming/          # 并行子代理命名规范
│   ├── verify-ai-skill/          # 本仓跨平台验收（活功能地图 + Doctor + 平台期望矩阵）
│   └── vibehub/                  # Vibe Coding 准确术语识别与对照
├── pstack/                       # 多 Agent 高价值原子技能套件（20 项；除 grilling/grill-me 外均 disable-model-invocation: true）
│   ├── skills/ask-wuan/          # 纯只读选技与阶段边界上下文导航（PHASE-BOUNDARIES 5 选 1 + 多宿主适配参考）
│   ├── skills/grilling/          # 覆写上游 mattpocock/grilling：强制调用宿主结构化提问工具
│   ├── skills/update-skills/     # 跨工作机一键自更新入口（零硬编码 + 回执驱动 + 共享账号 Fail-Closed）
│   └── skills/…                  # 其余 17 个高频独立原子技能
├── company/fabu/                 # 飞步工作站可选 Profile 覆盖层（跨公司使用可整体跳过）
│   ├── profile.json              # 公司源声明与独立 .claude 目录投递边界
│   ├── sync-skills.py            # 兼容薄壳（转发至 scripts/ai_skill.py --profile）
│   ├── personal/                 # 5 个飞步强绑定自建 Skill
│   ├── workspace/                # 7 个 PSA/FMS 工作区 Skill 备份
│   └── EXTERNAL.md / MIGRATION.md / README.md / CHANGELOG.md
└── demos/                        # AI 产出 Demo 归档（非 Skill，独立可运行项目）
    └── yuque-comment/            # 语雀文档私有评论 Chrome MV3 扩展（TS + Vite + Vitest）
```

## 三、文档规范

- 每个子项目目录提供 `README.md`（简介/结构/用法）与 `CHANGELOG.md`（按日期的迭代记录）；
- 涉密配置（token 等）一律本地持有并加入 `.gitignore`，仓库只入库 `*example*` 模板；
- `demos/` 收录与 Skill 无关的 AI 产出 Demo，独立可运行、自带依赖与测试。
