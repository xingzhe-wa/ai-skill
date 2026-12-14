---
name: update-skills
description: 跨所有工作机（独占 Mac / 共享账号开发机 / 新公司新机）一键自更新 ai-skill 与全部外部 Skill 源。自动读取本机安装回执，零硬编码路径、绝不误写共享全局目录。用户调用 /update-skills 或说「更新一下我的 skill 环境 / 同步最新 ai-skill」时启用。
disable-model-invocation: true
---

# update-skills — 跨工作机一键自更新

## 执行规则（3 步确定性闭环）

1. **零硬编码定位统一引擎**：
   - 取**本技能所在目录**（`<skill-dir>`，经 `realpath` 解析软链后位于 `<repo>/pstack/skills/update-skills`）向上 3 级目录（`../../..`，即 `SKILL.md` 文件的 `parents[3]`）得到 `<repo>`，引擎脚本即为 `<repo>/scripts/ai_skill.py`；
   - 若某宿主无法获知技能自身路径，先按第 2 步读取本机回执中的 `repo_path` 字段定位 `<repo>/scripts/ai_skill.py`。
2. **让引擎按本机回执安全自更新（严禁靠猜测手拼参数）**：
   - 引擎自动按确定顺序查找本机回执 `.ai-skill-install.json`：先从当前工作目录 `$PWD` 逐级向上查 `<dir>/.agents/.ai-skill-install.json`，未命中再查 `$HOME/.agents/.ai-skill-install.json`；
   - **共享账号 Fail-Closed 保护**：若两处均无回执且检测到 `<home>/users/` 多用户共享账号特征，引擎会自动停机报错并拒绝写入共享全局 `$HOME`；此时**严禁绕过报错去盲写 `$HOME`**，直接把报错与 `--receipt <个人工作区>/.agents/.ai-skill-install.json` 提示呈现给用户。
   - 默认直接执行（已有脏仓保护 + Fail-Closed 白名单校验 + 实体目录永不覆盖；仅用户要求预览时加 `--dry-run`）：
     ```bash
     python3 <repo>/scripts/ai_skill.py self-update
     ```
   - 若本地 `ai-skill` 存在未提交改动，引擎会自动跳过自身 `git pull` 保留本地改动，继续拉新外部源并刷新软链；若自身 `HEAD` 已更新，引擎会自动重入新版代码一次到位。
3. **汇报口径**：
   - 用中文简明汇报：当前机器模式（`global` / `workspace-isolated`）、命中回执路径、`ai-skill` 更新前后 SHA（或脏仓保留提示）、外部源更新状态与最终 `audit` 体检结果。
