#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""采集指定周（默认本周）工作区全部 Git 仓库的个人提交与项目快照（纯标准库）。

用法：
  python3 collect_weekly_work.py [--date YYYY-MM-DD] [--author wuan] [--root /Users/wa/fabu/code] [--out /tmp/weekly-work.json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))
DEFAULT_ROOT = Path("/Users/wa/fabu/code")
CN_WEEKS = ("一", "二", "三", "四", "五")
SKIP_DIR_NAMES = {"_references", ".claude", ".agents", "node_modules", ".venv", "__pycache__"}


def resolve_week(date_str: str | None = None) -> dict:
    """按周五归属法计算目标周元数据：
    - 2026-11-27（周五） -> 2026 / 11月- 第四周 / 2026.11.23 – 2026.11.27
    - 2026-12-04（周五） -> 2026 / 12月- 第一周 / 2026.11.30 – 2026.12.04
    - 2026-12-11（周五） -> 2026 / 12月- 第二周 / 2026.12.07 – 2026.12.11
    """
    if date_str:
        target = date.fromisoformat(date_str.strip())
    else:
        target = datetime.now(TZ).date()
    monday = target - timedelta(days=target.weekday())
    friday = monday + timedelta(days=4)
    sunday = monday + timedelta(days=6)
    year = friday.year
    month = friday.month
    week_index = min(5, max(1, (friday.day - 1) // 7 + 1))
    cn = CN_WEEKS[week_index - 1]
    return {
        "target_date": target.isoformat(),
        "monday": monday.isoformat(),
        "friday": friday.isoformat(),
        "sunday": sunday.isoformat(),
        "year": str(year),
        "month": month,
        "week_index": week_index,
        "title": f"{month}月- 第{cn}周",
        "date_range": f"{monday:%Y.%m.%d} – {friday:%Y.%m.%d}",
    }


def _default_author() -> str:
    try:
        p = subprocess.run(["git", "config", "--global", "user.name"], capture_output=True, text=True, timeout=5)
        name = (p.stdout or "").strip()
        if name:
            return name
    except OSError:
        pass
    return "wuan"


def _find_git_repos(root: Path, max_depth: int = 3) -> list[Path]:
    repos: list[Path] = []
    root = root.resolve()

    def walk(cur: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = sorted(cur.iterdir(), key=lambda x: x.name)
        except OSError:
            return
        for entry in entries:
            if not entry.is_dir() or entry.is_symlink():
                continue
            if entry.name in SKIP_DIR_NAMES or entry.name.startswith("."):
                continue
            if (entry / ".git").exists():
                repos.append(entry)
                # 不再深入已是 git 仓的子目录，但允许父目录如 psa-ahtfms / fms / np-fms 继续向下找
                continue
            walk(entry, depth + 1)

    walk(root, 1)
    return repos


def _git(repo: Path, args: list[str], timeout: float = 10.0) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def _collect_repo_commits(repo: Path, author: str, since_iso: str, until_iso: str) -> dict | None:
    rc, raw = _git(
        repo,
        [
            "log",
            "--all",
            "--no-merges",
            f"--author={author}",
            f"--since={since_iso}",
            f"--until={until_iso}",
            "--date=short",
            "--format=%x1e%h%x1f%ad%x1f%cd%x1f%D%x1f%s%x1f%b",
        ],
    )
    if rc != 0 or not raw.strip():
        return None

    dedup: dict[tuple[str, str], dict] = {}
    order: list[tuple[str, str]] = []
    for chunk in raw.split("\x1e"):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = chunk.split("\x1f")
        if len(parts) < 5:
            continue
        sha, adate, cdate, refs, subj = parts[:5]
        body = (parts[5] if len(parts) > 5 else "").strip()
        key = (subj.strip(), adate.strip())
        ref_list = [r.strip() for r in refs.split(",") if r.strip()]
        if key not in dedup:
            dedup[key] = {
                "sha": sha.strip(),
                "author_date": adate.strip(),
                "commit_date": cdate.strip(),
                "refs": ref_list,
                "subject": subj.strip(),
                "body": body[:600] if body else "",
            }
            order.append(key)
        else:
            existing = dedup[key]
            for r in ref_list:
                if r not in existing["refs"]:
                    existing["refs"].append(r)
            if not existing["body"] and body:
                existing["body"] = body[:600]

    commits = [dedup[k] for k in order]
    if not commits:
        return None

    # 提取关联 ONES 工单号
    tickets = sorted({
        m.group(0)
        for c in commits
        for m in re.finditer(r"\bCPYF\d+-\d+\b", c["subject"] + "\n" + c["body"])
    })
    return {
        "repo": str(repo),
        "commit_count": len(commits),
        "tickets": tickets,
        "commits": commits,
    }


def _inspect_uncommitted(repos: list[Path], root: Path) -> list[dict]:
    """检测有本地未提交改动或尚无首次提交的新建仓库，便于周报不遗漏在研工作。"""
    out: list[dict] = []
    for repo in repos:
        rc_head, _ = _git(repo, ["rev-parse", "--verify", "HEAD"])
        rc_st, st = _git(repo, ["status", "--short"])
        if rc_head != 0:
            out.append({"repo": str(repo.relative_to(root)), "status": "no_commits_yet", "changed_files": len([l for l in st.splitlines() if l.strip()])})
        elif rc_st == 0 and st.strip():
            lines = [l for l in st.splitlines() if l.strip()]
            out.append({"repo": str(repo.relative_to(root)), "status": "dirty", "changed_files": len(lines), "sample": lines[:6]})
    return out


def _read_psa_pipeline_snapshot(root: Path) -> dict:
    p = root / "psa-pipeline" / "docs" / "CURRENT.md"
    if not p.is_file():
        return {}
    text = p.read_text(encoding="utf-8", errors="replace")
    snap: dict[str, str] = {}
    for key in ("updated_at", "version", "branch", "runtime"):
        m = re.search(rf"^- {key}:\s*(.+)$", text, re.M)
        if m:
            snap[key] = m.group(1).strip()[:500]
    return snap


def collect(root: Path, author: str, date_str: str | None) -> dict:
    week = resolve_week(date_str)
    since_iso = f"{week['monday']} 00:00:00"
    until_iso = f"{week['sunday']} 23:59:59"
    repos = _find_git_repos(root)
    repo_results: list[dict] = []
    for repo in repos:
        rel = str(repo.relative_to(root))
        # 跳过 psa-ahtfms/psa-pipeline 重复镜像仓（与根 psa-pipeline 同一仓库）
        if rel == "psa-ahtfms/psa-pipeline" and (root / "psa-pipeline" / ".git").exists():
            continue
        item = _collect_repo_commits(repo, author, since_iso, until_iso)
        if item:
            item["rel_path"] = rel
            repo_results.append(item)

    return {
        "week": week,
        "author": author,
        "workspace_root": str(root),
        "total_repos_with_commits": len(repo_results),
        "total_commits": sum(r["commit_count"] for r in repo_results),
        "repos": repo_results,
        "psa_pipeline_snapshot": _read_psa_pipeline_snapshot(root),
        "uncommitted_repos": _inspect_uncommitted(repos, root),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Collect weekly git commits and workspace snapshots for weekly report generation.")
    ap.add_argument("--date", default="", help="Any date inside the target week (YYYY-MM-DD, default today in UTC+8)")
    ap.add_argument("--author", default="", help="Git author filter (default global git user.name)")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help="Workspace root directory")
    ap.add_argument("--out", default="", help="Write JSON output to file instead of stdout")
    args = ap.parse_args()

    author = args.author.strip() or _default_author()
    result = collect(Path(args.root), author, args.date or None)
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
        sys.stderr.write(
            f"[collect] {result['week']['year']} / {result['week']['title']} ({result['week']['date_range']}): "
            f"{result['total_repos_with_commits']} repos, {result['total_commits']} commits -> {args.out}\n"
        )
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
