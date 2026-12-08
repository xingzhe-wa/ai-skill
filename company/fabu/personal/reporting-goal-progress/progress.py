#!/usr/bin/env python3
"""Render and validate a quantified goal-progress board.

Reads .superpowers/progress.json (schema documented in SKILL.md), validates it
against the real git state, and prints a short board. Exit codes:
  0  state is valid (warnings may still be printed)
  2  state file is missing, unparseable, or structurally invalid
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

STATUS_ORDER = ["pending", "in_progress", "review", "fixing", "done", "blocked"]
DONE_STATUSES = {"done"}
ACTIVE_STATUSES = {"in_progress", "review", "fixing"}
GLYPH_OK, GLYPH_ACTIVE, GLYPH_PENDING, GLYPH_BLOCKED = "#", ">", ".", "!"
BAR_WIDTH = 10
SEVERITY_ORDER = ["high", "medium", "low"]


class StateError(Exception):
    pass


def find_state_file(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_file():
            raise StateError(f"state file not found: {p}")
        return p
    cwd = Path.cwd()
    for root in [cwd, *cwd.parents]:
        candidate = root / ".superpowers" / "progress.json"
        if candidate.is_file():
            return candidate
    raise StateError("no .superpowers/progress.json found in this directory or any parent")


def git(*args: str, repo: Path) -> tuple[int, str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )
    return proc.returncode, (proc.stdout or proc.stderr).strip()


def validate(top: dict, state_path: Path, repo: Path | None) -> list[str]:
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(top.get("objective"), str) or not top["objective"].strip():
        errors.append("missing non-empty string: objective")
    plans = top.get("plans")
    if not isinstance(plans, list) or not plans:
        errors.append("missing non-empty array: plans")
        return errors

    for plan_index, plan in enumerate(plans):
        where = f"plans[{plan_index}]"
        if not isinstance(plan, dict):
            errors.append(f"{where}: must be an object")
            continue
        plan_id = plan.get("id")
        if not isinstance(plan_id, str) or not plan_id.strip():
            errors.append(f"{where}: missing non-empty string: id")
            plan_id = where
        tasks = plan.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            errors.append(f"{plan_id}: missing non-empty array: tasks")
            tasks = []
        seen_ids: set[str] = set()
        for task_index, task in enumerate(tasks):
            task_where = f"{plan_id}.tasks[{task_index}]"
            if not isinstance(task, dict):
                errors.append(f"{task_where}: must be an object")
                continue
            task_id = task.get("id")
            if not isinstance(task_id, str) or not task_id.strip():
                errors.append(f"{task_where}: missing non-empty string: id")
                task_id = task_where
            if task_id in seen_ids:
                errors.append(f"{plan_id}: duplicate task id: {task_id}")
            seen_ids.add(task_id)
            title = task.get("title")
            if not isinstance(title, str) or not title.strip():
                errors.append(f"{task_where}: missing non-empty string: title")
            status = task.get("status")
            if status not in STATUS_ORDER:
                errors.append(
                    f"{task_where}: status must be one of {STATUS_ORDER}, got {status!r}"
                )
            commit = task.get("commit")
            if commit is not None:
                if not isinstance(commit, str) or not commit.strip():
                    errors.append(f"{task_where}: commit must be a non-empty string when present")
                elif status in DONE_STATUSES:
                    if repo is None:
                        warnings.append(
                            f"{task_where}: cannot verify commit {commit!r} — "
                            f"{state_path} is not inside a git repository"
                        )
                    else:
                        code, _ = git("cat-file", "-e", f"{commit}^{{commit}}", repo=repo)
                        if code != 0:
                            errors.append(
                                f"{task_where}: commit {commit!r} is not a commit in this repository"
                            )

        active = [t for t in tasks if isinstance(t, dict) and t.get("status") in ACTIVE_STATUSES]
        if len(active) > 1:
            warnings.append(
                f"{plan_id}: {len(active)} tasks are simultaneously active "
                f"({', '.join(str(t.get('id')) for t in active)}); claim only the ones actually running"
            )
        if not active and any(
            isinstance(t, dict) and t.get("status") not in DONE_STATUSES and t.get("status") != "blocked"
            for t in tasks
        ):
            warnings.append(f"{plan_id}: no task is marked active while work remains — board may be stale")

        current = plan.get("current")
        if current is not None and not isinstance(current, dict):
            errors.append(f"{plan_id}: current must be an object")
        elif isinstance(current, dict) and isinstance(current.get("task"), str):
            if current["task"] not in seen_ids:
                warnings.append(
                    f"{plan_id}: current.task {current['task']!r} is not one of the task ids"
                )

        issues = plan.get("issues", [])
        if not isinstance(issues, list):
            errors.append(f"{plan_id}: issues must be an array")
        else:
            for issue_index, issue in enumerate(issues):
                if not isinstance(issue, dict):
                    errors.append(f"{plan_id}.issues[{issue_index}]: must be an object")
                    continue
                if issue.get("severity") not in SEVERITY_ORDER:
                    errors.append(
                        f"{plan_id}.issues[{issue_index}]: severity must be one of "
                        f"{SEVERITY_ORDER}, got {issue.get('severity')!r}"
                    )
                if not isinstance(issue.get("text"), str) or not issue["text"].strip():
                    errors.append(f"{plan_id}.issues[{issue_index}]: missing non-empty string: text")

        verification = plan.get("verification")
        if verification is not None:
            if not isinstance(verification, dict):
                errors.append(f"{plan_id}: verification must be an object")
            else:
                for key in ("command", "passed", "failed", "exit"):
                    if key not in verification:
                        errors.append(f"{plan_id}.verification: missing key: {key}")
                for key in ("passed", "failed", "exit"):
                    value = verification.get(key)
                    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                        errors.append(
                            f"{plan_id}.verification.{key}: must be a non-negative integer"
                        )
                exit_code = verification.get("exit")
                failed = verification.get("failed")
                if isinstance(exit_code, int) and isinstance(failed, int):
                    if exit_code == 0 and failed > 0:
                        errors.append(
                            f"{plan_id}.verification: exit 0 with {failed} failing tests is contradictory"
                        )
                    if exit_code != 0 and failed == 0:
                        warnings.append(
                            f"{plan_id}.verification: exit {exit_code} with 0 failing tests — say why in current.detail"
                        )

        expected = plan.get("head_expected")
        if expected:
            if repo is None:
                warnings.append(
                    f"{plan_id}: cannot compare head_expected {expected} — "
                    f"{state_path} is not inside a git repository"
                )
                continue
            code, actual = git("rev-parse", "--short", "HEAD", repo=repo)
            if code != 0:
                warnings.append(f"{plan_id}: cannot read git HEAD (not a repository?)")
            elif not actual.startswith(str(expected)) and not str(expected).startswith(actual):
                warnings.append(
                    f"{plan_id}: recorded head_expected {expected} does not match git HEAD {actual} "
                    f"— re-record after the next task lands"
                )
    return errors


def bar(done: int, total: int) -> str:
    if total <= 0:
        return "-" * BAR_WIDTH
    filled = int(round(BAR_WIDTH * done / total))
    return GLYPH_OK * filled + GLYPH_PENDING * (BAR_WIDTH - filled)


def facade(tasks: list[dict]) -> str:
    return "".join(
        GLYPH_OK
        if t["status"] == "done"
        else GLYPH_BLOCKED
        if t["status"] == "blocked"
        else GLYPH_ACTIVE
        if t["status"] in ACTIVE_STATUSES
        else GLYPH_PENDING
        for t in tasks
    )


def render_plan(plan: dict, verbose: bool) -> list[str]:
    tasks = [t for t in plan.get("tasks", []) if isinstance(t, dict)]
    total = len(tasks)
    done = sum(1 for t in tasks if t.get("status") in DONE_STATUSES)
    blocked = sum(1 for t in tasks if t.get("status") == "blocked")
    percent = int(round(100 * done / total)) if total else 0
    wave = plan.get("wave") or {}
    wave_txt = (
        f"  wave {wave.get('current')}/{wave.get('total')}"
        if wave.get("current") and wave.get("total")
        else ""
    )
    head = plan.get("head_expected", "?")
    branch = plan.get("branch", "?")
    lines = [
        f"=== {plan.get('id', '?')} — {plan.get('title', '')} ===",
        f"进度   [{bar(done, total)}] {done}/{total} 任务 {percent}%{wave_txt}  {branch} @ {head}",
        f"总线   {facade(tasks)}  (顺序: {' '.join(str(t.get('id')) for t in tasks)})",
    ]
    current = plan.get("current") or {}
    if current:
        phase = current.get("phase", "?")
        detail = current.get("detail", "")
        line = f"当前   {current.get('task', '?')} {current.get('title', '')} · 阶段 {phase}"
        if detail:
            line += f" · {detail}"
        lines.append(line)
    verification = plan.get("verification")
    if verification:
        lines.append(
            f"验证   {verification.get('command', '?')} → exit {verification.get('exit')}"
            f" · 通过 {verification.get('passed')} / 失败 {verification.get('failed')}"
        )
    issues = [i for i in plan.get("issues", []) if isinstance(i, dict)]
    if issues:
        counts = {sev: sum(1 for i in issues if i.get("severity") == sev) for sev in SEVERITY_ORDER}
        lines.append(
            "未决   " + "  ".join(f"{sev.upper()} {counts[sev]}" for sev in SEVERITY_ORDER)
        )
        for issue in issues:
            lines.append(f"       - [{issue.get('severity', '?').upper()}] {issue.get('text', '')}")
    elif verbose:
        lines.append("未决   无")
    nxt = plan.get("next") or []
    if nxt:
        lines.append("下一步 " + " → ".join(str(s) for s in nxt))
    if blocked:
        lines.append(f"阻塞   {blocked} 个任务被阻塞，见 status=blocked 的任务")
    return lines


def render(top: dict, verbose: bool) -> str:
    plans = [p for p in top.get("plans", []) if isinstance(p, dict)]
    out = [f"objective: {top.get('objective', '?')}"]
    if len(plans) > 1:
        for plan in plans:
            tasks = [t for t in plan.get("tasks", []) if isinstance(t, dict)]
            done = sum(1 for t in tasks if t.get("status") in DONE_STATUSES)
            out.append(
                f"总线   {plan.get('id', '?'):<20} {done}/{len(tasks)}  {facade(tasks)}"
            )
        out.append("")
    active = [
        p
        for p in plans
        if any(
            isinstance(t, dict) and t.get("status") in ACTIVE_STATUSES for t in p.get("tasks", [])
        )
    ]
    for plan in active or plans:
        out.extend(render_plan(plan, verbose))
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render the goal progress board")
    parser.add_argument("--file", help="path to progress.json (default: search upward)")
    parser.add_argument("--json", action="store_true", help="emit machine-readable state + validation")
    parser.add_argument("--verbose", action="store_true", help="include empty sections")
    parser.add_argument("--quiet", action="store_true", help="only print validation problems")
    args = parser.parse_args()

    try:
        state_path = find_state_file(args.file)
        top = json.loads(state_path.read_text(encoding="utf-8"))
    except (StateError, json.JSONDecodeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if not isinstance(top, dict):
        print("ERROR: state file must contain a JSON object", file=sys.stderr)
        return 2

    repo = next(
        (root for root in [state_path.parent, *state_path.parents]
         if (root / ".git").exists()),
        None,
    )
    errors = validate(top, state_path, repo)
    warnings: list[str] = []
    for plan in top.get("plans", []):
        if isinstance(plan, dict):
            tasks = [t for t in plan.get("tasks", []) if isinstance(t, dict)]
            active = [t for t in tasks if t.get("status") in ACTIVE_STATUSES]
            if len(active) > 1:
                warnings.append(
                    f"{plan.get('id')}: {len(active)} tasks simultaneously active"
                )

    if args.json:
        print(
            json.dumps(
                {
                    "state_file": str(state_path),
                    "ok": not errors,
                    "errors": errors,
                    "warnings": warnings,
                    "state": top,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2 if errors else 0

    if not args.quiet:
        print(render(top, args.verbose))
    for warning in warnings:
        print(f"! {warning}")
    for error in errors:
        print(f"x {error}")
    if errors:
        print(f"INVALID: {len(errors)} problem(s) in {state_path}")
        return 2
    if not args.quiet:
        print(f"state: {state_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
