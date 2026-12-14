记录一些自己日常开发过程中vibecoding的相关产出和路径依赖。

## 换电脑 / 换公司一键无缝自举（只关注本仓）

无需手动克隆其他上游 Skill 仓库。只需拉取 `ai-skill` 并运行 1 条命令，统一引擎 [scripts/ai_skill.py](scripts/ai_skill.py) 会依据 [manifest.json](manifest.json) 自动以 HTTPS 浅克隆所需外部源（`mattpocock/skills` 白名单 10 项 + `obra/superpowers`）、做 Fail-Closed 白名单校验，并将仓内跨公司通用套件（`pstack/skills/` 18 项 + `personal/skills/` 7 项）纯净软链到本机全部已装 Agent：

```bash
git clone https://github.com/xingzhe-wa/ai-skill.git
cd ai-skill

# 新机器 / 新公司（零旧公司耦合，自动拉取外部源并铺软链）
python3 scripts/ai_skill.py bootstrap
python3 scripts/ai_skill.py audit

# 日常一键自更新（自动识别当前机器回执：拉新 ai-skill 自身 + 自动重入 + 更新外部源 + 刷新软链 + 体检）
python3 scripts/ai_skill.py self-update
# （或在任意 Agent 会话里直接调用 /update-skills）

# 日常仅拉取外部源最新提交（带白名单 Fail-Closed 校验与回滚提示）
python3 scripts/ai_skill.py update

# 叠加指定公司 Profile（如当前飞步工作站）
python3 scripts/ai_skill.py bootstrap --profile company/fabu/profile.json

# 作者定期巡检上游参考仓（如 cursor/plugins 稀疏拉取 pstack/）
python3 scripts/ai_skill.py check-upstream
```

## 目录总览

manifest.json + scripts/ai_skill.py:单仓声明式外部源清单与统一自举/更新/同步/体检引擎（纯 Python 3 标准库，附 5 场景隔离沙箱单测 `scripts/tests/test_ai_skill.py`）

personal/skills:跨公司个人通用自建 Skill 权威源（7 个：`browser-ops`、`novel-starmap`、`orchestrating-work`、`pull-all-repos`、`reporting-goal-progress`、`subagent-naming`、`vibehub`），随单仓默认自举带走

pstack:基于 `cursor/plugins/pstack` 精选改造并融合 `mattpocock/skills` 分阶段纪律的多 Agent 工程化迭代薄总控套件（`wuan-mode v2` 薄总控 + `ask-wuan` 纯只读选技与上下文边界导航助手 + 16 个高频独立 Skill + 按需 6-Agent 适配表，全设 `disable-model-invocation: true`，彻底零公司耦合）

company/fabu:飞步工作站可选 Profile 覆盖层（`profile.json` + 5 个飞步强绑定自建 Skill + 7 个 PSA 工作区 Skill 备份 + 兼容薄壳 `sync-skills.py`）

hermes:安装好hermes后，规范SOUL/USR/MEMORIES这三个灵魂文档，定义好hermes的人格，方便hermes长记忆管理

yunxiao-workflow-router:封装了公司开发模式（需求产出-》分析-》设计-》开发）一整套流程的skill，通过云效编码就可以完成一条龙服务，开发人员关注测试和编译验收就可以

yuque-comment:语雀文档私有评论-谷歌浏览器插件，对于一些他人文档的独到理解，隐私评论私有化到本地

javactl:Java 进程管理脚本（Linux 下查看/kill Java 进程，抓取 PID、启动时间、端口、jar 启动类与 jar 位置）

rule:个人协作与流程规则沉淀（如 discuss-before-diverging，先对齐再发散）

qmjianli:全民简历云简历自动化编辑实测 playbook（Quill 操作/日期选择/拖拽排序/分页区修复循环与踩坑清单）

## 文档规范

- 每个子项目目录提供 `README.md`（简介/结构/用法）与 `CHANGELOG.md`（按日期的迭代记录；人格/配置类目录如 hermes 可省略 CHANGELOG）
- 涉密配置（token 等）一律本地持有并加入 `.gitignore`，仓库只入库 `*example*` 模板
- `rule/` 收录跨项目通用规则，规则文件自带使用说明与放置位置
