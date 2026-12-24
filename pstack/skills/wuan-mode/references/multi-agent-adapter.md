# 6-Agent 统一适配表（Multi-Agent Harness Adapter）

> **按需读取**：仅当不确定当前宿主的原生工具原语（派发子代理、切换模型、查会话轨迹）时才查阅本表。轻量任务读完 `SKILL.md` 即可开工，无需读本表。

本套技能以同一份权威源通过软链接分发到各本机 Agent。各 Agent 的工具名、子代理原语与路径不同，执行技能时按本表自动映射——**绝不向当前 Agent 传入其工具 Schema 不支持的字段或模型名**。

## 1. 核心工具与原语映射

| 语义动作 | Cursor | Claude Code | Antigravity | Codex | zcode | dsh |
|---|------|---|---|---|---|
| 派发子代理 | `Task` | `Agent` | `invoke_subagent`（探索用 `research`，通用用 `self`） | 原生 subagent / 独立线程 | 按当前 Schema，无独立 subagent 则在当前会话按切片串行执行并声明 | `subagent`（独立上下文）/ `subagent_fork`（继承本会话）/ `workflow`（批量编排脚本） |
| 多代理并行扇出 | `Task` 并发 / `swarm` | `Agent` 并发 | `invoke_subagent` 并发 | 并发子任务 | 串行分片并汇总 | 同一条消息内并发多个 `subagent`；大量同构任务用 `workflow` |
| 向用户结构化提问 | `AskQuestion` | `AskUserQuestion`（`-p` 模式下改纯文本） | `ask_question`（凡涉及待拍板分支或提交/推送/部署确认一律必调，推荐项放第一并标 `(Recommended)`） | 纯文本提问 | 纯文本提问 | `ask_user_question`（有限选项时首选，推荐项放第一并标 `(Recommended)`） |
| 进度清单 | Todolist 工具 | `TodoWrite` | `update_steps` + `update_focus` | 计划/清单工具或回复内维护 | 回复内维护阶段清单 | `todo_write` |
| 调用同级/外部 Skill | `/name` 或读取 `../<name>/SKILL.md` | 目录内调 `Skill` 工具；显式命令型直接 `Read` `SKILL.md` | `read_file` 读取 `SKILL.md` 并遵循 | 读取对应 `SKILL.md` 并遵循 | 读取对应 `SKILL.md` 并遵循 | 目录内调 `skill` 工具；显式命令型（`disable-model-invocation: true`）直接 `read` `../<name>/SKILL.md` 或 `~/.dsh/skills/<name>/SKILL.md` |
| 代码搜索 | `Grep` / `Glob` | `Grep` / `Glob` 或 `rg` | `mcp_agy-fast_fast_batch_search` 或 `read_file` | 内置搜索或 `rg` | 内置搜索或 `rg` | `grep` / `glob` 工具（优先） |

## 2. 子代理与模型降级规则

1. **禁止硬编码 Cursor 专属模型 slug**：绝不向非 Cursor Agent 传入 `claude-opus-5-5-xhigh-fast`、`claude-fable-5-2-high`、`gemini-4-neon-xhigh` 等字符串。
2. **统一默认策略**：
    - **默认继承父会话模型**（Claude Code 省略 `model`；Antigravity 用 `Model: "inherit"`；Codex/zcode/dsh 使用当前会话默认模型）。
    - 仅当当前 Agent 明确支持轻量档（如 Antigravity 的 `flash` / Claude Code 的 `haiku`/`sonnet`）且任务为纯机械/只读批处理时，才显式下调子代理档位。
    - **对抗审查（`/interrogate`）跨模型降级**：若当前 Agent 无法在单次调用里切换第三方厂商模型，改用「**独立干净上下文子代理 + 强制实证运行**」替代跨厂商面板，并在输出中明确标注评审模型。
3. **自定义子代理缺失兜底**：
    - 本机仅 Cursor（`~/.cursor/agents`）与 Claude Code（`~/.claude/agents`）支持独立子代理目录；
    - 在其余 Agent 中，遇到需要 `worker` 或角色子代理时，直接让通用子代理先读取 `<wuan-mode-dir>/worker.md`（或目标角色说明）再执行。

## 3. 路径与历史轨迹映射

| 概念 | Cursor | Claude Code | Antigravity | Codex | zcode | dsh |
|---|---|---|---|---|---|---|
| 全局 Skill 目录 | `~/.cursor/skills/` | `~/.claude/skills/` | `~/.gemini/config/skills/` | `~/.codex/skills/` | `~/.zcode/skills/` | `~/.dsh/skills/` |
| 全局规则文件 | `~/.cursor/rules/*.mdc` | `~/.claude/CLAUDE.md` | `~/.gemini/config/GEMINI.md` | `~/.codex/AGENTS.md` | `~/.zcode/AGENTS.md` | `~/.dsh/AGENTS.md` |
| 会话轨迹（仅限当前工作区） | `~/.cursor/projects/<slug>/agent-transcripts/` | `~/.claude/projects/<slug>/<session>.jsonl` | `<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl` | `~/.codex/archived_sessions/` 或当前上下文 | 当前上下文 | `~/.dsh/sessions/` 或当前上下文 |

> **隐私边界**：`/show-me-your-work`、`session-pickup` 类操作只允许读取**当前工作区/当前会话**相关的轨迹，严禁跨项目全局扫描其他无关聊天记录。

## 4. 不可用上游特性的静默跳过口径

若上游参考文档中提及以下 Cursor 专属特性，直接用一行说明跳过，不报错、不阻塞：
- Cursor Automations（`api2.cursor.sh`、`benny`、`make-bot-ui`）→ 跳过；
- `cursor-team-kit`（`/deslop`、`control-ui`、`control-cli`）→ 改用本机已装浏览器子代理/Playwright/项目自建 `verify-*` Skill；
- Cursor Bugbot / 云端 agent → 改为本地 worktree 与普通 Git/MR 评审线程。
