---
name: reporting-goal-progress
description: Use when running or resuming a long autonomous goal, executing a plan with independent tasks, or when the human asks where things stand / 进度到哪了 / what stage a task is in — especially when work continues across rounds without the human watching.
---

# Reporting Goal Progress

## Overview

A goal that runs for many rounds looks identical to a goal that is stuck. The human cannot see the task bus, the current phase, or the pending issues, so they interrupt to ask and then cannot trust the answer.

The board is **derived and verifiable, never narrated**. Every number comes from a state file or a command you actually ran in this round. If a number cannot be produced that way, do not print it.

## When to Use

- A goal-mode objective spanning multiple rounds is running or being resumed.
- You are executing a plan with independent tasks.
- The human asks for progress, the task bus, or the current stage.
- You are about to claim any task is complete.

**Not for:** a single-turn task, or a plan with no task boundaries. A one-paragraph answer is enough there.

## The Board

Keep the state in `.superpowers/progress.json` at the workspace root, one entry per plan. Render it — never hand-write the output:

```bash
python3 ~/.agents/skills/reporting-goal-progress/progress.py            # board
python3 ~/.agents/skills/reporting-goal-progress/progress.py --json     # state + validation
```

```json
{
  "objective": "one line: what the human asked for",
  "plans": [{
    "id": "core-and-cli", "title": "内核与 CLI", "branch": "master",
    "head_expected": "dede0b9", "wave": { "current": 3, "total": 5 },
    "tasks": [
      { "id": "T9", "title": "用量抓取", "status": "done", "commit": "8422671" },
      { "id": "T10", "title": "CLI + AOT", "status": "review", "commit": "dede0b9" }
    ],
    "current": { "task": "T10", "title": "CLI + AOT", "phase": "验证", "detail": "已发布二进制自测" },
    "verification": { "command": "dotnet test --nologo", "passed": 243, "failed": 0, "exit": 0 },
    "issues": [{ "severity": "high", "text": "通知解析器箭头绑定仍会写错 IP" }],
    "next": ["修 HIGH", "复评审", "整分支终审"]
  }]
}
```

`status`: `pending | in_progress | review | fixing | done | blocked`. The script rejects anything else, rejects a `done` task whose `commit` does not exist in the repository, rejects `exit: 0` alongside a non-zero failure count, and warns when several tasks claim to be active at once.

Output contract — always these five lines, in this order, nothing else unless issues are listed:

```
=== ssh-switch-cross / core-and-cli ===
进度   [########..] 8/10 任务 80%  wave 3/5  master @ dede0b9
总线   #######>..  (顺序: T1 T2 T3 T4 T5 T6 T7 T8 T9 T10)
当前   T10 CLI + AOT · 阶段 验证 · 243/243 通过 · verify.sh 退出 0
未决   HIGH 0  MEDIUM 1  LOW 2
下一步 修 HIGH → 复评审 → 整分支终审
```

## Rules

1. **Report at the start and end of every goal round.** Silent autonomous work is the failure this skill exists to prevent.
2. **Update on every status change** — a task entering review or fixing is progress the human cannot otherwise see. Do the edit in the same step as the transition, not later.
3. **Never write a percentage you did not compute.** Re-run the real verification command before filling `verification`; a remembered test count is a guess.
4. **One active task per agent.** Parallel subagents each own their own task; if two are active because you delegated, that is legitimate — say which agent holds which.
5. **`blocked` means a concrete external condition**, not difficulty. Print what would unblock it.
6. **The board replaces a status essay.** Do not follow it with a narrative restating the same numbers.

## Common Mistakes

| Mistake | Fix |
|---|---|
| Hand-writing the board, drifting from the state file | Always render with `progress.py`; edit only the JSON |
| Filling `verification` from the last run you remember | Re-run it, or leave the field out and say it is unverified |
| Marking a task `done` because the commit exists | `done` requires the commit to exist **and** the round's acceptance evidence |
| Reporting 8/10 while two tasks are half-finished | `in_progress`/review/fixing are not done; the count reflects that |
| Long prose recap after the board | The five lines are the report |
