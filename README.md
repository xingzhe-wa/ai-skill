# ai-skill — 单仓 Skill 自举套件 + AI 产出 Demo 归档

本仓是个人工程环境的**唯一维护入口**：换电脑或换公司时，只需拉取本仓并执行 1 条命令，统一引擎会自行拉取所需的外部上游 Skill 仓、完成白名单校验，并把全部 Skill 纯净软链到本机已装的每一个 Agent。

## 一、换电脑 / 换公司一键无缝自举

统一引擎 [`scripts/ai_skill.py`](scripts/ai_skill.py) 依据声明式清单 [`manifest.json`](manifest.json) 自动以 HTTPS 浅克隆外部源（`mattpocock/skills` 白名单 10 项 + `obra/superpowers`）、执行 Fail-Closed 白名单校验，并将仓内跨公司通用套件（`pstack/skills/` 19 项 + `personal/skills/` 7 项）软链到本机全部已装 Agent：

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
> - 回执查找沿 cwd **逐级向上直到文件系统根**，任何祖先层的 `.agents/.ai-skill-install.json` 都会被优先采纳——不要在仓库内或上层目录放该文件；
> - `scripts/tests/test_ai_skill.py` 的子进程环境是白名单（`PATH/HOME/PYTHONIOENCODING` + Windows 系统变量），父进程注入 `GIT_DIR`/`PYTHONPATH` 不会污染测试；Windows 上 Temp 位于 `%USERPROFILE%` 子树时 T9 会自动 skip（前提不成立），由 Mac/Linux 侧覆盖。

## 二、目录结构

```text
ai-skill/
├── README.md                     # 本说明（自举用法 + 结构总览）
├── manifest.json                 # 声明式外部源清单（本地层 + runtime 自动拉取源 + reference 巡检源）
├── scripts/
│   ├── ai_skill.py               # 统一自举/更新/同步/体检引擎（纯 Python 3 标准库）
│   └── tests/test_ai_skill.py    # T1–T9 隔离沙箱端到端回归测试
├── personal/skills/              # 跨公司个人通用自建 Skill（7 个，随单仓默认自举带走）
│   ├── browser-ops/              # 浏览器子代理操控提效规则
│   ├── novel-starmap/            # 故事/剧本结构可视化 HTML 星图
│   ├── orchestrating-work/       # 多步任务编排、子代理派发与阶段自检
│   ├── pull-all-repos/           # 递归批量 git pull 指定目录下全部仓库
│   ├── reporting-goal-progress/  # 长任务/自治目标阶段进度汇报
│   ├── subagent-naming/          # 并行子代理命名规范
│   └── vibehub/                  # Vibe Coding 准确术语识别与对照
├── pstack/                       # 多 Agent 工程化迭代薄总控套件（19 项，全部 disable-model-invocation: true）
│   ├── skills/wuan-mode/         # 薄总控路由器（4 红线 + 3 档分流 + 5 铁律 + 5 阶段路由）
│   ├── skills/ask-wuan/          # 纯只读选技与阶段边界上下文导航（PHASE-BOUNDARIES 5 选 1）
│   ├── skills/update-skills/     # 跨工作机一键自更新入口（零硬编码 + 回执驱动 + 共享账号 Fail-Closed）
│   └── skills/…                  # 其余 16 个高频独立原子技能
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
