# Antigravity `ask_question` Stop Hook

用于在 `NO_TOOL_CALL` 结束前拦截「引导用户多分支拍板或以悬空交互冒号结尾，却漏调 `ask_question` 工具」的回复，同时放行简单二元 `？` 确认、代码块、Markdown `>` 引用块与被动标签，并在跨 `ask_question` 子回合后恢复防漏检保护。

## 文件说明

- `check_ask_question_stop.py`：Stop Hook 主脚本（纯 Python 3 标准库）。
- `test_check_ask_question_stop.py`：回归单测（`12` 项测试覆盖悬空冒号、`continuationActive` 跨子回合重武装、防死循环、行号补全与引用块防误报）。
- `hooks.example.json`：脱敏版 `~/.gemini/config/hooks.json` 配置示例（使用时将 `<HOME>` 替换为本机用户目录）。

## 本机软链安装（单一权威源）

```bash
mkdir -p ~/.gemini/config/hooks
ln -sfn "$(pwd)/personal/hooks/check_ask_question_stop.py" ~/.gemini/config/hooks/check_ask_question_stop.py
ln -sfn "$(pwd)/personal/hooks/test_check_ask_question_stop.py" ~/.gemini/config/hooks/test_check_ask_question_stop.py
```

## 运行单测

```bash
PYTHONPATH=personal/hooks python3 -m unittest test_check_ask_question_stop -v
```

> 说明：个人全局规则文件 `~/.gemini/config/GEMINI.md` 可能包含本机账号备忘，**严禁纳入 git 仓库**；仅将脱敏后的规则约束同步至本机各 Agent 全局规则文件。
