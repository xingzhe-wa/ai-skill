#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四源月度工作采集脚本（纯标准库）：
1. 本地 git 提交（psa-ahtfms/*、psa-pipeline、fms/*）
2. ONES 国际版 FMS 工单（UhR21gFD 负责 + git 提交关联的 CPYF10-*）
3. ONES Wiki（吴安 > OKR 下已有当月/上月 OKR + 吴安 > 周报下当月周报）
4. psa-pipeline 的 docs/CURRENT.md 与 ITERATIONS.md 当月条目

用法：
  python3 collect_monthly_work.py --month 2026-11 [--out /tmp/work-2026-11.json]
"""
from __future__ import annotations

import argparse
import calendar
import json
import pathlib
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

CODE_ROOT = pathlib.Path("/Users/wa/fabu/code")
ONES_CLIENT_DIR = CODE_ROOT / "psa-ahtfms/fms-server/.claude/skills/ones-issue-pull/scripts"
BASE_URL = "http://ones.fabu.ai"
TEAM_UUID = "XFjaUSGp"
SPACE_UUID = "3YtWT8bx"
OKR_PARENT_UUID = "Nr7wae6P"
WEEKLY_PARENT_UUID = "G2BQJjwC"
FMS_PROJECT_UUID = "U2Cb4ypoTJan39yz"
USER_UUID = "UhR21gFD"
AUTHOR_PATTERN = r"wuan\|吴安"
TZ = timezone(timedelta(hours=8))


def _load_ones_client():
    sys.path.insert(0, str(ONES_CLIENT_DIR))
    import ones_client as oc  # noqa: PLC0415
    return oc


def _month_bounds(month: str) -> tuple[str, str, int, int]:
    y, m = (int(x) for x in month.split("-"))
    last_day = calendar.monthrange(y, m)[1]
    start_dt = datetime(y, m, 1, 0, 0, 0, tzinfo=TZ)
    end_dt = datetime(y, m, last_day, 23, 59, 59, tzinfo=TZ) + timedelta(seconds=1)
    return (
        start_dt.strftime("%Y-%m-%d"),
        end_dt.strftime("%Y-%m-%d"),
        int(start_dt.timestamp()),
        int(end_dt.timestamp()),
    )


def _norm_ts(v) -> int:
    if not v:
        return 0
    v = int(v)
    if v > 10**15:
        return v // 10**6
    if v > 10**12:
        return v // 10**3
    return v


def _fmt_ts(v) -> str:
    ts = _norm_ts(v)
    return datetime.fromtimestamp(ts, TZ).strftime("%Y-%m-%d") if ts else ""


def collect_git(since: str, until: str) -> tuple[dict, set[int]]:
    repos: list[tuple[str, pathlib.Path, bool]] = []
    psa_root = CODE_ROOT / "psa-ahtfms"
    if psa_root.exists():
        for p in sorted(psa_root.iterdir()):
            if (p / ".git").exists():
                repos.append((f"psa-ahtfms/{p.name}", p, True))
    pp = CODE_ROOT / "psa-pipeline"
    if (pp / ".git").exists():
        repos.append(("psa-pipeline", pp, False))
    fms_root = CODE_ROOT / "fms"
    for name in ("fms-diagnose", "fms-e2e-platform", "fms-simulate", "diag-registry", "diag-packs", "ones-issue-analysis"):
        p = fms_root / name
        if (p / ".git").exists():
            repos.append((f"fms/{name}", p, True))

    summary: dict[str, dict] = {}
    ticket_nums: set[int] = set()
    for label, path, filter_author in repos:
        cmd = [
            "git", "-C", str(path), "log", "--all",
            f"--since={since}", f"--until={until}",
            "--format=%ad|%an|%s", "--date=short",
        ]
        if filter_author:
            cmd.append(f"--author={AUTHOR_PATTERN}")
        proc = subprocess.run(cmd, capture_output=True, text=True)
        seen_subj: set[str] = set()
        items = []
        raw_count = 0
        for ln in proc.stdout.splitlines():
            if not ln.strip():
                continue
            raw_count += 1
            parts = ln.split("|", 2)
            if len(parts) != 3:
                continue
            dt, author, subj = parts
            for num in re.findall(r"CPYF10-(\d+)", subj):
                ticket_nums.add(int(num))
            # Skip repetitive daily handbook mirror commits in summary list
            if label == "fms/ones-issue-analysis" and subj.startswith("handbook: 镜像"):
                continue
            if subj in seen_subj:
                continue
            seen_subj.add(subj)
            items.append({"date": dt, "author": author, "subject": subj})
        if raw_count:
            summary[label] = {
                "raw_commits": raw_count,
                "unique_subjects": len(items),
                "commits": items[:60],
            }
    return summary, ticket_nums


def collect_ones_tasks(oc, tok: str, start_ts: int, end_ts: int, git_nums: set[int]) -> dict:
    q = f"""query {{
      tasks(filter: {{ project_in: ["{FMS_PROJECT_UUID}"], assign_in: ["{USER_UUID}"] }}, orderBy: {{ number: DESC }}, limit: 150) {{
        uuid number name createTime serverUpdateStamp deadline
        issueType {{ name }}
        status {{ name category }}
        sprint {{ name statusCategory }}
        assign {{ uuid name }}
      }}
    }}"""
    assigned = oc.graphql(tok, q).get("tasks") or []
    month_items, active_next = [], []
    seen_nums: set[int] = set()

    def _pack(t: dict) -> dict:
        return {
            "key": f"CPYF10-{t.get('number')}",
            "number": t.get("number"),
            "type": (t.get("issueType") or {}).get("name") or "",
            "status": (t.get("status") or {}).get("name") or "",
            "status_category": (t.get("status") or {}).get("category") or "",
            "sprint": (t.get("sprint") or {}).get("name") or "",
            "assign": (t.get("assign") or {}).get("name") or "",
            "created": _fmt_ts(t.get("createTime")),
            "updated": _fmt_ts(t.get("serverUpdateStamp")),
            "title": t.get("name") or "",
        }

    for t in assigned:
        num = int(t.get("number") or 0)
        seen_nums.add(num)
        upd = _norm_ts(t.get("serverUpdateStamp"))
        cre = _norm_ts(t.get("createTime"))
        st_cat = (t.get("status") or {}).get("category") or ""
        st_name = (t.get("status") or {}).get("name") or ""
        row = _pack(t)
        if (start_ts <= upd < end_ts) or (start_ts <= cre < end_ts):
            month_items.append(row)
        if st_cat != "done" and st_name not in ("已关闭", "关闭", "已完成", "已拒绝", "不予处理", "已取消"):
            active_next.append(row)

    extra_nums = sorted(git_nums - seen_nums)
    git_linked = []
    if extra_nums:
        nums_str = ", ".join(str(n) for n in extra_nums)
        q2 = f"""query {{
          tasks(filter: {{ project_in: ["{FMS_PROJECT_UUID}"], number_in: [{nums_str}] }}, limit: 100) {{
            uuid number name createTime serverUpdateStamp
            issueType {{ name }}
            status {{ name category }}
            sprint {{ name }}
            assign {{ name }}
          }}
        }}"""
        for t in (oc.graphql(tok, q2).get("tasks") or []):
            git_linked.append(_pack(t))

    return {
        "month_assigned_touched": month_items,
        "git_referenced_other_assignee": git_linked,
        "active_for_next_month": active_next,
    }


def _wiki_get_json(oc, tok: str, path: str) -> dict:
    req = urllib.request.Request(BASE_URL + path, headers=oc._headers(tok))
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _render_online_doc_text(doc: dict) -> str:
    def _txt(b: dict) -> str:
        return "".join(x.get("insert", "") for x in (b.get("text") or []) if isinstance(x.get("insert"), str))

    lines: list[str] = []
    for b in doc.get("blocks") or []:
        bt = b.get("type")
        if bt == "text":
            t = _txt(b).strip()
            if not t:
                continue
            h = b.get("heading")
            lines.append(f"{'#' * int(h)} {t}" if h else t)
        elif bt == "list":
            t = _txt(b).strip()
            if t:
                lvl = int(b.get("level", 1))
                lines.append("  " * (lvl - 1) + "- " + t)
        elif bt == "table":
            rows, cols = int(b.get("rows") or 0), int(b.get("cols") or 0)
            ch = b.get("children") or []
            for r in range(rows):
                vals = []
                for cid in ch[r * cols:(r + 1) * cols]:
                    cblks = doc.get(cid) or []
                    ct = " / ".join(_txt(cb).strip() for cb in cblks if isinstance(cb, dict) and _txt(cb).strip())
                    vals.append(ct)
                lines.append("| " + " | ".join(vals) + " |")
    return "\n".join(lines)


def collect_ones_wiki(oc, tok: str, month: str) -> dict:
    y, m = (int(x) for x in month.split("-"))
    pages = (_wiki_get_json(oc, tok, f"/wiki/api/wiki/team/{TEAM_UUID}/space/{SPACE_UUID}/pages")).get("pages") or []
    by_parent: dict[str, list[dict]] = {}
    for p in pages:
        by_parent.setdefault(p.get("parent_uuid", ""), []).append(p)

    okr_pages = []
    for p in by_parent.get(OKR_PARENT_UUID, []):
        okr_pages.append({"uuid": p["uuid"], "title": p["title"], "updated": _fmt_ts(p.get("updated_time"))})

    target_okr_title = f"{y}-{m:02d}月OKR"
    existing_okr = None
    for p in by_parent.get(OKR_PARENT_UUID, []):
        if p.get("title", "").strip() == target_okr_title:
            raw = _wiki_get_json(oc, tok, f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{p['uuid']}/content")
            doc = json.loads(raw["content"])
            existing_okr = {
                "uuid": p["uuid"],
                "title": p["title"],
                "text": _render_online_doc_text(doc),
            }
            break

    weekly_reports = []
    # Traverse children under 周报 -> YYYY -> MM-Week*
    for yr_node in by_parent.get(WEEKLY_PARENT_UUID, []):
        if yr_node.get("title", "").strip() != str(y):
            continue
        for w in by_parent.get(yr_node["uuid"], []):
            wt = w.get("title", "").strip()
            if wt.startswith(f"{m}-") or wt.startswith(f"{m:02d}-") or f"{m}月" in wt:
                raw = _wiki_get_json(oc, tok, f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{w['uuid']}/content")
                doc = json.loads(raw["content"])
                weekly_reports.append({
                    "uuid": w["uuid"],
                    "title": wt,
                    "text": _render_online_doc_text(doc),
                })

    return {
        "okr_pages": okr_pages,
        "existing_month_okr": existing_okr,
        "month_weekly_reports": weekly_reports,
    }


def collect_pipeline_docs(month: str) -> dict:
    pp = CODE_ROOT / "psa-pipeline"
    out = {}
    cur = pp / "docs/CURRENT.md"
    if cur.exists():
        txt = cur.read_text(encoding="utf-8", errors="replace")
        ver_m = re.search(r"version:\s*([^\s]+)", txt)
        out["current_md_version"] = ver_m.group(1) if ver_m else ""
    init_py = pp / "pipeline/__init__.py"
    if init_py.exists():
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', init_py.read_text(encoding="utf-8", errors="replace"))
        out["code_version"] = m.group(1) if m else ""
    iters = pp / "ITERATIONS.md"
    if iters.exists():
        lines = iters.read_text(encoding="utf-8", errors="replace").splitlines()
        hits = [ln for ln in lines if month in ln and ln.startswith("## ")]
        out["month_iteration_headings"] = hits
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Collect 4-source monthly work evidence for OKR review & planning.")
    ap.add_argument("--month", required=True, help="Target month YYYY-MM (e.g. 2026-11)")
    ap.add_argument("--out", default="", help="Optional JSON output file path")
    args = ap.parse_args()

    since, until, start_ts, end_ts = _month_bounds(args.month)
    git_data, git_nums = collect_git(since, until)

    oc = _load_ones_client()
    tok = oc.fetch_token()
    ones_tasks = collect_ones_tasks(oc, tok, start_ts, end_ts, git_nums)
    wiki_data = collect_ones_wiki(oc, tok, args.month)
    pp_docs = collect_pipeline_docs(args.month)

    result = {
        "month": args.month,
        "collected_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "git": git_data,
        "ones_tasks": ones_tasks,
        "ones_wiki": wiki_data,
        "psa_pipeline_docs": pp_docs,
    }

    if args.out:
        out_path = pathlib.Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved 4-source collection to {out_path}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))

    # Concise stderr summary
    sys.stderr.write(
        f"[collect_monthly_work] {args.month}: "
        f"repos={len(git_data)}, "
        f"ones_month={len(ones_tasks['month_assigned_touched'])}, "
        f"ones_git_linked={len(ones_tasks['git_referenced_other_assignee'])}, "
        f"ones_next_open={len(ones_tasks['active_for_next_month'])}, "
        f"weekly_reports={len(wiki_data['month_weekly_reports'])}, "
        f"pipeline_ver={pp_docs.get('code_version')}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
