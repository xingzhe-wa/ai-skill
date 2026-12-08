---
name: subagent-naming
description: Constrain subagent naming when spawning parallel agents — short lowercase hyphenated role-scope names a user can understand at a glance.
metadata:
  short-description: Naming rules for spawned subagents
---

# Subagent Naming

When spawning subagents or parallel agents, choose names that are both concise and self-explanatory. The user should be able to tell what an agent does from its name alone, without opening it.

## Rules

1. **Format**: 2–4 English words, lowercase, hyphen-separated — `role-scope`.
2. **Content**: the name states the role (what it does) and, when useful, the scope (on which part of the task).
3. **Glance test**: a user scanning the list of running agents must be able to tell agents apart and know each one's job instantly.
4. **Parallel distinctness**: when spawning several agents, their names must be mutually distinguishable — differ by role or scope, never by a numeric suffix on a generic word.

## Good

- `api-explorer`
- `test-fixer`
- `perf-profiler`
- `migration-writer`
- `pr-reviewer`

## Bad

- `agent1`, `helper`, `worker`, `task` — carries no information
- `subagent-for-analyzing-the-database-schema-related-code` — a sentence, not a name
- `backend-agent-2`, `another-agent` — generic and indistinguishable

## Tool-specific notes

- If the spawn API exposes an explicit name/title field, apply these rules there.
- If the display name is derived from the first message, start the message with a short title following these rules, then describe the assignment.
- Do not rename agents mid-task unless their role actually changes; keep the name aligned with the real assignment.
