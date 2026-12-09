#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键验收第①步的判据：这单发到测试环境了没有（方案.md 2026-12-02 定的口径）。

判据：本单提交合到测试分支（fms-display `test` / fms-server `master`）
且 fabu-deploy 的 GitOps 镜像 tag 含该提交。没跟上就 --wait 每分钟重核。
不依赖开发机：只读本地 issues/ 和工作区三个仓（只 git fetch，不动工作区）。

    deploy_state.py <单号> [--wait N] [--dir <ui-accept 目录>]
    退出码 0 = 判据过了，可以开浏览器；1 = 有闸门没过；2 = 前置缺失

前置：本地 issues/fms/<slug>/issue.md（fms-issue-analysis 的 ones_issue_pull.py 拉的；
需求单它拉不了时从开发机拷一份，正文有就够）。共用实现从 ticket_facts.py 导入。
frontmatter 用小解析器读（只要 ones / title 两项），不拖 PyYAML 依赖。
"""
import argparse
import datetime
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import common as C  # noqa: E402
import ticket_facts as tf  # noqa: E402

REPOS = ("fms-display", "fms-server")


def read_meta(path):
    """只要 ones / title 的小解析器：容忍 BOM，frontmatter 缺了就当空。"""
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    if text.startswith("\ufeff"):
        text = text[1:]
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    meta, body = {}, text
    if m:
        for line in m.group(1).splitlines():
            mm = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
            if mm and mm.group(2).strip():
                meta[mm.group(1)] = mm.group(2).strip().strip("\"'")
        body = text[m.end():]
    return meta, body


def find_issue(number):
    """本地 issues/fms/<number> 或 <number>-*；返回 (slug, meta, body) 或 None。"""
    root = os.path.join(C.CONSOLE_REPO, "issues", "fms")
    if not os.path.isdir(root):
        return None
    names = [number] + sorted(d for d in os.listdir(root) if d.startswith(number + "-"))
    hits = [n for n in names if os.path.isfile(os.path.join(root, n, "issue.md"))]
    if not hits:
        return None
    if len(hits) > 1:
        raise SystemExit("本地有 %d 个目录对应 %s（%s），先合成一个" % (len(hits), number, hits))
    slug = hits[0]
    meta, body = read_meta(os.path.join(root, slug, "issue.md"))
    return slug, meta, body


def judge(key):
    """两个仓都核：没查到本单提交的仓标 involved=False（不算闸门）。"""
    tags, note = tf.gitops_tags()
    repos = {}
    for name in REPOS:
        r = tf.repo_state(name, key, tags)
        r["involved"] = bool(r["commits"])
        repos[name] = r
    return {"gitops_note": note, "tags": tags,
            "checked_at": datetime.datetime.now().strftime("%H:%M:%S"), "repos": repos}


def blocking(dep):
    """要等的仓：有本单提交、且结论不是 已部署 / 不涉及镜像。"""
    return [n for n, r in dep["repos"].items()
            if r["involved"] and r["verdict"] not in ("deployed", "no-service")]


def fmt(dep):
    lines = ["- GitOps：fms-k8s/global-fms.yaml @ origin/master（%s 核%s）" % (
        dep["checked_at"], "；" + dep["gitops_note"] if dep["gitops_note"] else "")]
    for name, r in dep["repos"].items():
        if not r["involved"]:
            lines.append("- %s（%s）：测试分支上没有本单提交——本单没改这个仓" % (name, r["branch"]))
            continue
        lines.append("- %s（%s）：%s；改到 %s" % (name, r["branch"], tf.VERDICT[r["verdict"]],
                                             ", ".join(r["modules"]) or "(无代码)"))
        for sha, sub in r["commits"][:6]:
            lines.append("    - 本单提交 %s %s" % (sha[:8], sub[:70]))
        for svc, s in r["services"].items():
            mark = {"yes": "含本单提交", "no": "不含本单提交", "overridden": "被别的分支的构建覆盖",
                    "unknown": "判不出"}[s["includes"]]
            lines.append("    - %s: %s → %s%s" % (svc, s["tag"], mark,
                                                  "" if s["need"] else "（本单没改到，不用核）"))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="判据：合到测试分支 + GitOps 镜像含该提交")
    ap.add_argument("number", help="单号，277814 或 CPYF10-277814 都行")
    ap.add_argument("--wait", type=int, default=0, help="镜像没跟上时最多等几分钟（每分钟重核）")
    ap.add_argument("--dir", help="facts 落盘目录（默认 issues/fms/<slug>/ui-accept/）")
    a = ap.parse_args(argv)

    number = re.sub(r"^[A-Z]+\d*-", "", a.number.strip())
    found = find_issue(number)
    if not found:
        print("本地没有这张单：先跑 ones_issue_pull.py %s 拉单子；需求单拉不了就从开发机拷 issue.md（正文有就够）。" % number)
        return 2
    slug, meta, body = found
    key = meta.get("ones") or number

    dep = judge(key)
    deadline = time.time() + max(0, a.wait) * 60
    while any(dep["repos"][n]["verdict"] == "pending" for n in blocking(dep)) and time.time() < deadline:
        print("镜像还没跟上（%s），一分钟后重核…" % ", ".join(blocking(dep)))
        time.sleep(60)
        dep = judge(key)

    out_dir = a.dir or os.path.join(C.CONSOLE_REPO, "issues", "fms", slug, "ui-accept")
    os.makedirs(out_dir, exist_ok=True)
    blocked = blocking(dep)
    overridden = [svc for r in dep["repos"].values() for svc, s in r["services"].items()
                  if s["need"] and s["includes"] == "overridden"]
    ok = not blocked
    facts = {"number": number, "key": key, "slug": slug, "title": meta.get("title"),
             "deploy": dep, "blocked": blocked, "overridden": overridden, "ok": ok,
             "console_url": C.TEST_CONSOLE_URL, "body": body,
             "checked_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    with open(os.path.join(out_dir, "facts.json"), "w", encoding="utf-8") as f:
        json.dump(facts, f, ensure_ascii=False, indent=1)

    md = ["# %s —— 一键验收 · 事实（%s）" % (key, facts["checked_at"]), "",
          "- 单子：%s" % (meta.get("title") or "(无标题)"),
          "- 本地：%s  → 判据 %s" % (os.path.dirname(out_dir), "过了，可以开浏览器" if ok else "没过，先处理闸门"),
          "- 云控：%s" % C.TEST_CONSOLE_URL, "", "## 测试环境部署", fmt(dep)]
    if overridden:
        md += ["", "⚠ 这些要核的服务被别的分支的构建覆盖着：%s——本单效果经过它们时验不了，验收单要写明。" % ", ".join(overridden)]
    md += ["", "## 单子正文（拆验收点用）", "", body[:6000] or "(空)"]
    with open(os.path.join(out_dir, "facts.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")

    print("\n".join(md[:5]))
    print("\n" + fmt(dep))
    print("\n事实落盘：%s" % out_dir)
    if not ok:
        print("闸门没过（%s）：合并没发生或镜像没跟上，不猜。" % ", ".join(blocked))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
