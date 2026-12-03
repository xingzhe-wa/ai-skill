# hermes — Hermes Vibe Coding 人格定义

Hermes（Vibe Coding 调度中心）的人格与长记忆三件套：SOUL.md 定义人格与行为边界，memories/USER.md 记录用户偏好，memories/MEMORY.md 维护长期记忆基线。

## 结构

```
hermes/
├── README.md                        # 本说明
├── SOUL.md                          # 人格定义：调度中心定位、职责边界、行为原则
├── memories/
│   ├── USER.md                      # 用户偏好：沟通语言、工程协作边界、高风险操作禁令
│   └── MEMORY.md                    # 长期记忆：角色分工、runtime 边界、工作流文档入口
└── skill/
    └── autonomous-ai-agents/        # 多 agent 编排 skill（DESCRIPTION）
```

## 安装

将文件复制到对应 hermes 目录后重启 hermes：

- `SOUL.md` → `./hermes/SOUL.md`
- `memories/USER.md`、`memories/MEMORY.md` → `./hermes/memories/`

## 备注

- SOUL/USER/MEMORY 是运行时人格数据，改动会直接影响 hermes 行为，升级前先备份。
- MEMORY.md 中引用的工作流文档（hermes-vibecoding-dispatch-center-workflow.md）位于本机 hermes 安装目录的 docs/ 下，路径因环境而异。
