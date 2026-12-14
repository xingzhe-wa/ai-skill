记录一些自己日常开发过程中vibecoding的相关产出和路径依赖

hermes:安装好hermes后，规范SOUL/USR/MEMORIES这三个灵魂文档，定义好hermes的人格，方便hermes长记忆管理

yunxiao-workflow-router:封装了公司开发模式（需求产出-》分析-》设计-》开发）一整套流程的skill，通过云效编码就可以完成一条龙服务，开发人员关注测试和编译验收就可以

yuque-comment:语雀文档私有评论-谷歌浏览器插件，对于一些他人文档的独到理解，隐私评论私有化到本地

javactl:Java 进程管理脚本（Linux 下查看/kill Java 进程，抓取 PID、启动时间、端口、jar 启动类与 jar 位置）

rule:个人协作与流程规则沉淀（如 discuss-before-diverging，先对齐再发散）

qmjianli:全民简历云简历自动化编辑实测 playbook（Quill 操作/日期选择/拖拽排序/分页区修复循环与踩坑清单）

company/fabu:飞步工作站自定义 Skill 双层权威源备份（12 个个人通用 + 5 个 PSA 工作区 Skill、全 Agent 一键同步脚本 `sync-skills.py` 与迁移清单）

pstack:基于 `cursor/plugins/pstack` 精选改造并融合 `mattpocock/skills` 分阶段纪律的多 Agent 工程化迭代薄总控套件（`wuan-mode v2` 薄总控 + 16 个高频独立 Skill + 按需 6-Agent 适配表，全设 `disable-model-invocation: true`，彻底零公司耦合，内置跨机零依赖一键同步脚本 `pstack/scripts/install_pstack.py`）

## 文档规范

- 每个子项目目录提供 `README.md`（简介/结构/用法）与 `CHANGELOG.md`（按日期的迭代记录；人格/配置类目录如 hermes 可省略 CHANGELOG）
- 涉密配置（token 等）一律本地持有并加入 `.gitignore`，仓库只入库 `*example*` 模板
- `rule/` 收录跨项目通用规则，规则文件自带使用说明与放置位置
