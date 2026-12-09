#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则 1：事实先齐再动。从开发机拉单子的交付 / 发布事实，核测试环境部署到含本单提交的版本没有。

    ticket_facts.py facts <单号> [--host dev14] [--wait 0]
        → 本地 issues/fms/<slug>/ui-accept/facts.md + facts.json；有一项没齐退 1（文件照样写）
        --wait N：部署还没跟上时每分钟重核一次，最多等 N 分钟（CI 出镜像 + ArgoCD 同步要时间）
    ticket_facts.py list [--hosts dev13,dev14,dev15,dev16] [--only-published] [--json]
        → 各机器上单子的 交付 / 发布 状态；「已交付并发布」= phase 到 delivered 且 publish-test 无错
        （以后的监听任务就认这个口径）

「交付并发布到测试」的落盘只有两处：issue.md 的 phase，和 .console/deliver.json 的 runs.publish-test
（core/deliver.py publish_test_repo：把本单提交摘到各仓测试分支并推送，推送后 CI 自动发布）。
部署版本读 fabu-deploy origin/master 的 fms-k8s/global-fms.yaml：CI 发完镜像把 tag 写回那里（fms-display ci/bump-image-tag.sh），
ArgoCD 再同步；tag 里带提交前 8 位，拿它和本单在测试分支上的提交（提交信息里带单号）比祖先关系。
哪些服务的镜像要核：按本单提交改到的顶层目录算（profiles/psa/deploy-modules.json 的口径——改到 fms-core / fms-common
就所有服务都算，不然只算同名目录的服务；docs/ 这类不算代码）。不追调用链，所以公共组件的改动按「全部」这种保守算法。
只读：ssh 那边只读文件，本地只 git fetch（更新远端跟踪引用，不动工作区）。
"""
import argparse
import concurrent.futures
import datetime
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import common as C  # noqa: E402

# profiles/psa/deploy-modules.json：fms-server 按顶层目录有无 Dockerfile 算服务；这两个是公共组件；这些前缀不算代码
COMMON = {"fms-server": ("fms-common", "fms-core")}
NOT_CODE = ("docs/", "doc/", ".claude/", "scripts/", "README", "CLAUDE.md", "AGENTS.md")

# 在开发机上跑的那一半：stdin 喂给 python3 -，只读单子目录，输出一坨 JSON（开发机 python3 可能较老，不用新语法）
REMOTE_PY = r"""
import glob, json, os, sys
sys.path.insert(0, os.path.join(".claude", "skills", "fms-issue-analysis", "scripts"))
import issue_state

def load(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

def one(d):
    d = d.rstrip("/")
    row = {"dir": d, "slug": os.path.basename(d)}
    try:
        meta, body = issue_state.read(os.path.join(d, "issue.md"))
    except Exception as e:
        row["error"] = str(e)
        return row
    row["meta"] = meta
    row["body"] = body
    dj = load(os.path.join(d, ".console", "deliver.json")) or {}
    row["deliver"] = dict((k, {"at": v.get("at"), "done": v.get("done") or [], "skipped": v.get("skipped") or [],
                               "errors": v.get("errors") or []}) for k, v in (dj.get("runs") or {}).items())
    row["session_status"] = (load(os.path.join(d, ".console", "session.json")) or {}).get("status")
    try:
        row["files"] = sorted(os.listdir(d))
    except OSError:
        row["files"] = []
    return row

mode, num = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
dirs = sorted(glob.glob("issues/fms/*/"))
if mode == "facts":
    dirs = [d for d in dirs if os.path.basename(d.rstrip("/")) in (num,) or os.path.basename(d.rstrip("/")).startswith(num + "-")]
print(json.dumps([one(d) for d in dirs], ensure_ascii=False, default=str))
"""


def ssh_rows(host, mode, number=""):
    """在 <host> 的控制台仓里跑 REMOTE_PY，返回 (rows, err)。"""
    import subprocess
    cmd = "cd '%s' && python3 - %s %s" % (C.REMOTE_REPO, mode, number)
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host, cmd],
                           input=REMOTE_PY, capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.SubprocessError) as e:
        return None, "%s: %s" % (host, e)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["(no output)"]
        return None, "%s: %s" % (host, tail[0])
    try:
        return json.loads(r.stdout), ""
    except ValueError:
        return None, "%s: 远端输出不是 JSON：%s" % (host, r.stdout[:200])


def publish_ok(row):
    """交付并发布到测试：phase == delivered 且 publish-test 存在、errors 为空、确实做了事（done / skipped 非空）。"""
    pt = (row.get("deliver") or {}).get("publish-test") or {}
    return (row.get("meta", {}).get("phase") == "delivered" and bool(pt)
            and not pt.get("errors") and bool(pt.get("done") or pt.get("skipped")))


def touched_repos(row):
    """本单改到了哪些仓：从 squash / publish-test 的 done+skipped 文字里认仓名（publish-test 的 skipped 会写「改动已在 test 上」）。"""
    lines = []
    for step in ("squash", "publish-test"):
        r = (row.get("deliver") or {}).get(step) or {}
        lines += (r.get("done") or []) + (r.get("skipped") or [])
    text = "\n".join(lines)
    out = [name for name in C.TEST_BRANCH if re.search(r"\b%s\b" % re.escape(name), text)]
    if row.get("meta", {}).get("fms_branch") and "fms-server" not in out:
        out.append("fms-server")
    return sorted(out)


def parse_tags(text):
    """global-fms.yaml → {服务: tag}。"""
    return dict((m.group("svc"), m.group("tag")) for m in C.IMAGE_RE.finditer(text))


def gitops_tags():
    """fabu-deploy origin/master 上的镜像 tag（先 fetch，拿的是远端最新，不受本地检出影响）。"""
    d = C.repo("fabu-deploy")
    note = ""
    rc, _, err = C.git(d, "fetch", "-q", "origin", "master", timeout=60)
    if rc:
        note = "fabu-deploy fetch 失败（%s），用的是本地已有的 origin/master" % err.splitlines()[0]
    rc, out, err = C.git(d, "show", "origin/master:" + C.GITOPS_FILE)
    if rc:
        raise SystemExit("读不到 origin/master:%s：%s" % (C.GITOPS_FILE, err))
    return parse_tags(out), note


def ticket_commits(name, number):
    """本单在 <仓> 测试分支上的提交 [(sha, 标题)]（提交信息里带单号；摘到测试分支后 sha 会变，所以按单号找而不是用 fms_commit）。"""
    d = C.repo(name)
    branch = C.TEST_BRANCH[name]
    C.git(d, "fetch", "-q", "origin", branch, timeout=120)
    rc, out, _ = C.git(d, "log", "origin/" + branch, "-n", "300", "--format=%H\t%s", "--grep=" + str(number))
    return [tuple(line.split("\t", 1)) for line in out.splitlines() if "\t" in line]


def touched_modules(name, commits):
    """本单提交改到的顶层目录（去掉不算代码的）。"""
    d = C.repo(name)
    tops = set()
    for sha, _ in commits:
        rc, out, _ = C.git(d, "show", "--format=", "--name-only", sha)
        for f in out.splitlines():
            f = f.strip()
            if f and not f.startswith(NOT_CODE):
                tops.add(f.split("/", 1)[0])
    return sorted(tops)


def includes(name, commit, sha8):
    """部署的提交（sha8）含不含本单提交：yes / no / unknown（本地没这个对象，多半是别的分支的构建）。"""
    d = C.repo(name)
    rc, full, _ = C.git(d, "rev-parse", "--verify", "--quiet", sha8 + "^{commit}")
    if rc:
        return "unknown"
    rc, _, _ = C.git(d, "merge-base", "--is-ancestor", commit, full)
    return "yes" if rc == 0 else "no"


def repo_state(name, number, tags):
    """一个仓：本单提交 → 改到的模块 → 哪些服务要核 → 各含不含 → 结论。"""
    commits = ticket_commits(name, number)
    mods = touched_modules(name, commits)
    all_svc = [s for s, r in C.SERVICE_REPO.items() if r == name and s in tags]
    if name == "fms-display":
        need = all_svc if mods else []
    elif set(mods) & set(COMMON.get(name, ())):
        need = all_svc
    else:
        need = [s for s in all_svc if s in mods]
    svcs = {}
    for svc in all_svc:
        slug, sha8 = C.tag_sha(tags[svc])
        if slug != C.TEST_TAG_SLUG[name]:
            inc = "overridden"
        else:
            verdicts = [includes(name, c[0], sha8) for c in commits] if (sha8 and commits) else []
            inc = "yes" if verdicts and all(v == "yes" for v in verdicts) else "no" if verdicts else "unknown"
        svcs[svc] = {"tag": tags[svc], "sha": sha8, "need": svc in need, "includes": inc}
    vals = [s["includes"] for s in svcs.values() if s["need"]]
    # 被覆盖的服务不算「没跟上」（等也不会变），只要不是全部被覆盖，仓整体还算已部署；覆盖的另行列出来给验收单写明
    verdict = ("no-commit" if not commits else "no-service" if not vals
               else "pending" if "no" in vals else "unknown" if "unknown" in vals else "overridden" if "yes" not in vals
               else "deployed")
    return {"branch": C.TEST_BRANCH[name], "commits": commits, "modules": mods, "services": svcs, "verdict": verdict}


def deploy_state(number, rows):
    """测试环境部署到了含本单提交的版本没有：按本单调到的仓逐个算。"""
    tags, note = gitops_tags()
    names = sorted(set(sum([touched_repos(r) for r in rows], [])))
    return {"gitops_note": note, "tags": tags, "checked_at": datetime.datetime.now().strftime("%H:%M:%S"),
            "repos": dict((n, repo_state(n, number, tags)) for n in names)}


VERDICT = {"deployed": "已部署（要核的服务都含本单提交）", "pending": "GitOps 上还没跟上（CI 没出镜像 / 没写回）",
           "unknown": "判不出（部署的提交本地没有）", "no-commit": "测试分支上找不到带单号的提交",
           "overridden": "要核的服务全被别的分支的构建覆盖着，本单效果在测试环境验不了",
           "no-service": "改动不涉及服务镜像（只有 SQL / 文档之类）"}


def fmt_deploy(dep):
    lines = ["- GitOps：%s（fms-k8s/global-fms.yaml @ origin/master，%s 核）" % (dep["gitops_note"] or "fetch 正常", dep["checked_at"])]
    for name, r in dep["repos"].items():
        lines.append("- %s（%s）：%s；改到 %s" % (name, r["branch"], VERDICT[r["verdict"]], ", ".join(r["modules"]) or "(无代码)"))
        for sha, sub in r["commits"][:6]:
            lines.append("    - 本单提交 %s %s" % (sha[:8], sub[:70]))
        for svc, s in r["services"].items():
            tag = "%s: %s → %s" % (svc, s["tag"], {"yes": "含本单提交", "no": "不含本单提交", "overridden": "被别的分支的构建覆盖",
                                                  "unknown": "判不出（本地没这个提交）"}[s["includes"]])
            lines.append("    - %s%s" % (tag, "" if s["need"] else "（本单没改到，不用核）"))
    return "\n".join(lines) if len(lines) > 1 else "- 本单没调到 fms-server / fms-display（publish-test 没提到），不用核部署"


def cmd_facts(a):
    number = re.sub(r"^[A-Z]+\d*-", "", a.number.strip())
    rows, err = ssh_rows(a.host, "facts", number)
    if err:
        raise SystemExit("拉不到单子：" + err)
    errors = [r["error"] for r in rows if r.get("error")]
    rows = [r for r in rows if not r.get("error")]
    if errors:
        print("有目录读不出 issue.md（跳过）：%s" % errors)
    if not rows:
        raise SystemExit("%s 上没有这张单（issues/fms/%s 或 %s-*）" % (a.host, number, number))
    if len(rows) > 1:
        raise SystemExit("%s 上有 %d 个目录对应 %s，先合并成一个：%s" % (a.host, len(rows), number, [r["slug"] for r in rows]))
    row = rows[0]
    meta = row.get("meta", {})
    key = meta.get("ones") or number
    dep = deploy_state(key, rows)
    deadline = time.time() + max(0, a.wait) * 60
    while any(r["verdict"] == "pending" for r in dep["repos"].values()) and time.time() < deadline:
        print("部署还没跟上（%s），一分钟后重核…" % ", ".join(n for n, r in dep["repos"].items() if r["verdict"] == "pending"))
        time.sleep(60)
        dep = deploy_state(key, rows)

    out_dir = os.path.join(C.CONSOLE_REPO, "issues", "fms", row["slug"], "ui-accept")
    os.makedirs(out_dir, exist_ok=True)
    pt = (row.get("deliver") or {}).get("publish-test") or {}
    deployed = all(r["verdict"] in ("deployed", "no-service") for r in dep["repos"].values()) if dep["repos"] else True
    overridden = [svc for r in dep["repos"].values() for svc, s in r["services"].items() if s["need"] and s["includes"] == "overridden"]
    checks = [
        ("交付：phase 到 delivered", meta.get("phase") == "delivered", meta.get("phase") or "(无 phase)"),
        ("发布测试：publish-test 无错", publish_ok(row), pt.get("at") or "没走到 publish-test"),
        ("部署：测试环境已含本单提交", deployed,
         ", ".join("%s=%s" % (n, r["verdict"]) for n, r in dep["repos"].items()) or "不涉及"),
    ]
    facts = {"number": number, "key": key, "host": a.host, "dir": row["dir"], "slug": row["slug"],
             "title": meta.get("title"), "ones_url": meta.get("ones_url"), "phase": meta.get("phase"),
             "session_status": row.get("session_status"),
             "branches": dict((k, meta.get(k)) for k in ("fms_branch", "fms_commit", "case_branch", "case_commit", "mr_url", "env")
                              if meta.get(k)),
             "images": meta.get("images") or {}, "publish_test": pt, "touched": sorted(dep["repos"]),
             "deploy": dep, "console_url": C.TEST_CONSOLE_URL, "checks": checks, "overridden": overridden,
             "files": row.get("files", []),
             "body": row.get("body", ""), "pulled_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    with open(os.path.join(out_dir, "facts.json"), "w", encoding="utf-8") as f:
        json.dump(facts, f, ensure_ascii=False, indent=1, default=str)

    md = ["# %s —— 验收前的事实（%s @ %s）" % (key, a.host, facts["pulled_at"]), "",
          "- 单子：%s  %s" % (facts["title"] or "(无标题)", facts["ones_url"] or ""),
          "- 目录：%s:%s  → 本地 %s" % (a.host, row["dir"], out_dir),
          "- 云控：%s" % C.TEST_CONSOLE_URL, ""]
    md += ["- %s %s：%s" % ("✓" if ok else "✗", name, detail) for name, ok, detail in checks]
    if overridden:
        md.append("- ⚠ 要核的服务被别的分支的构建覆盖着：%s——本单效果经过这些服务时在测试环境验不了，验收单要写明" % ", ".join(overridden))
    md += ["", "## 测试环境部署", fmt_deploy(dep), "", "## 发布测试（publish-test）"]
    md += ["- 时间：%s" % (pt.get("at") or "没走到")] if pt else ["- 没走到 publish-test"]
    md += ["- 做了：%s" % s for s in pt.get("done", [])] + ["- 跳过：%s" % s for s in pt.get("skipped", [])] \
        + ["- 出错：%s" % s for s in pt.get("errors", [])]
    md += ["", "## 单子正文（拆验收点用）", "", facts["body"][:6000] or "(空)"]
    with open(os.path.join(out_dir, "facts.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:9]))
    print("\n部署：\n" + fmt_deploy(dep))
    print("\n事实落盘：%s" % out_dir)
    if not all(ok for _, ok, _ in checks):
        print("有 ✗：缺什么补什么（没交付 / 没发布就别开验），不猜。")
        return 1
    return 0


def cmd_list(a):
    hosts = [h.strip() for h in a.hosts.split(",") if h.strip()]
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(hosts)) as ex:
        for host, (rs, err) in zip(hosts, ex.map(lambda h: ssh_rows(h, "list"), hosts)):
            if err:
                rows.append({"host": host, "error": err})
                continue
            for r in rs:
                m = r.get("meta", {})
                rows.append({"host": host, "slug": r["slug"], "key": m.get("ones"), "title": m.get("title"),
                             "phase": m.get("phase"), "published": publish_ok(r),
                             "publish_at": ((r.get("deliver") or {}).get("publish-test") or {}).get("at"),
                             "session": r.get("session_status"), "error": r.get("error")})
    errors = [r for r in rows if r.get("error")]
    pubs = [r for r in rows if r.get("published")]
    if a.json:
        print(json.dumps({"errors": errors, "published": pubs, "rows": rows if not a.only_published else []}, ensure_ascii=False, indent=1))
        return 0
    for r in errors:
        print("%-6s ✗ %s" % (r["host"], r["error"]))
    if a.only_published:
        # 同一张单可能在几台机上都有目录（peers 同步）：按单号合成一行，列出的就是发布了的那些机器
        groups = {}
        for r in pubs:
            groups.setdefault(r["key"] or r["slug"], []).append(r)
        for key, rs in sorted(groups.items(), key=lambda kv: max(r["publish_at"] or "" for r in kv[1]), reverse=True):
            rs.sort(key=lambda r: r["publish_at"] or "")
            last = rs[-1]
            print("%-14s %s  发布于 %-16s %s" % (key, ",".join(r["host"] for r in rs), (last["publish_at"] or "")[:16],
                                                (last["title"] or "")[:44]))
        if not groups:
            print("四台机上没有已交付并发布的单")
        return 0
    if not rows:
        print("没拉到任何单")
        return 0
    for r in rows:
        if r.get("error"):
            continue
        print("%-6s %-4s %-20s %-10s %s %s" % (r["host"], "发布" if r["published"] else "", r["slug"], r["phase"],
                                             (r["publish_at"] or "")[:16], (r["title"] or "")[:40]))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="UI 验收前拉单子事实 / 列已交付并发布的单")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("facts", help="拉一张单的交付 / 发布 / 部署事实到本地 ui-accept/")
    f.add_argument("number", help="单号，277814 或 CPYF10-277814 都行")
    f.add_argument("--host", default="dev14", help="单子在哪台开发机上（默认 dev14）")
    f.add_argument("--wait", type=int, default=0, help="部署没跟上时最多等几分钟，每分钟重核")
    f.set_defaults(fn=cmd_facts)
    l = sub.add_parser("list", help="列各机器上单子的交付 / 发布状态")
    l.add_argument("--hosts", default=",".join(C.DEV_HOSTS))
    l.add_argument("--only-published", action="store_true", help="只列已交付并发布的，按单号合成一行")
    l.add_argument("--json", action="store_true")
    l.set_defaults(fn=cmd_list)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
