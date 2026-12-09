#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则 5 / 6：证据即核、产出即停。验收单 = <dir>/accept.json（状态）+ <dir>/accept.md（给人看）。

    accept_report.py init   --dir D --points points.json
        points.json = 规则 2 列好的验收点：[{"id": "1", "page": "哪个页面", "action": "做什么 / 发什么", "expect": "该看到什么"}]
    accept_report.py set    --dir D <id> --status pass|fail|not-reached [--evidence shots/a.png,shots/b.png] [--note "…"]
        pass 必须带至少一张存在且非空的截图（相对 D 或绝对路径都行），没有就拒绝——「过」不许只凭嘴说。
        not-reached = 没触达，note 里写定位到哪一层（broker 订阅 / solace_message_log / handler 注册表）。
    accept_report.py render --dir D      # 写 accept.md：过 / 没过 / 没触达 + 截图路径 + 发过的报文
    accept_report.py check  --dir D      # 每条都有结论、每条 pass 都有截图文件；不完整退 1 并列出缺什么

验收单只核「页面有没有变成验收点描述的样子」；布局 / 配色这类观感不判，留给用户看截图。
"""
import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import common as C  # noqa: E402

# observed：只记录事实、口径待产品拍板的点（如"切模式后 override 是否复位"）。
# 它证明「验到了这个事实」，但**不算过**——避免把"记录到了"误读成"行为正确"。
STATUSES = ("pass", "fail", "not-reached", "observed")
LABEL = {"pending": "未验", "pass": "过", "fail": "没过", "not-reached": "没触达", "observed": "仅记录"}
VERDICT_CN = {"deployed": "已部署", "pending": "没跟上", "unknown": "判不出", "no-commit": "测试分支没本单提交",
              "overridden": "被覆盖", "no-service": "不涉及镜像"}


def load(d, name, default):
    p = os.path.join(d, name)
    if not os.path.isfile(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(d, name, obj):
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def rel(d, p):
    return os.path.relpath(p, d) if p.startswith(d + os.sep) else p


def evidence_ok(d, p):
    """证据文件存在且非空；路径相对 D。"""
    full = p if os.path.isabs(p) else os.path.join(d, p)
    return os.path.isfile(full) and os.path.getsize(full) > 0, full


def cmd_init(a):
    d = os.path.realpath(a.dir)
    with open(a.points, encoding="utf-8") as f:
        points = json.load(f)
    bad = [p for p in points if not all(k in p and str(p[k]).strip() for k in ("id", "page", "action", "expect"))]
    if bad:
        raise SystemExit("验收点每条都要有 id / page / action / expect：%s" % bad)
    acc = {"key": (load(d, "facts.json", {}) or {}).get("key"), "points": [
        dict({"id": str(p["id"]), "page": p["page"], "action": p["action"], "expect": p["expect"],
              "status": "pending", "evidence": [], "note": ""}) for p in points], "created_at": now()}
    os.makedirs(d, exist_ok=True)
    save(d, "accept.json", acc)
    print("验收点 %d 条 → %s" % (len(points), os.path.join(d, "accept.json")))
    return 0


def cmd_set(a):
    d = os.path.realpath(a.dir)
    acc = load(d, "accept.json", None)
    if acc is None:
        raise SystemExit("%s 里没有 accept.json，先 init" % d)
    pt = next((p for p in acc["points"] if p["id"] == a.id), None)
    if pt is None:
        raise SystemExit("没有验收点 %s（有：%s）" % (a.id, [p["id"] for p in acc["points"]]))
    ev = [x.strip() for x in (a.evidence or "").split(",") if x.strip()]
    if a.status == "pass":
        if not ev:
            raise SystemExit("拒绝标「过」：至少要一张截图（--evidence）——过不许只凭嘴说")
        bad = [e for e in ev if not evidence_ok(d, e)[0]]
        if bad:
            raise SystemExit("拒绝标「过」：这些证据文件不存在或是空的：%s" % bad)
    if a.status == "not-reached" and not (a.note or "").strip():
        raise SystemExit("「没触达」要在 --note 里写定位到哪一层（broker 订阅 / solace_message_log / handler 注册表）")
    pt.update(status=a.status, evidence=[rel(d, os.path.realpath(evidence_ok(d, e)[1])) for e in ev],
              note=a.note or "", at=now())
    if a.marks:
        pt["marks"] = json.loads(a.marks)
    save(d, "accept.json", acc)
    print("#%s %s：%s" % (pt["id"], LABEL[a.status], pt["expect"]))
    return 0


def problems(acc, d):
    out = []
    for p in acc["points"]:
        if p["status"] == "pending":
            out.append("#%s 还没验" % p["id"])
        if p["status"] in ("pass", "observed"):
            if not p["evidence"]:
                out.append("#%s 标了%s但没有证据" % (p["id"], LABEL[p["status"]]))
            for e in p["evidence"]:
                if not evidence_ok(d, e)[0]:
                    out.append("#%s 的证据不见了或空了：%s" % (p["id"], e))
    return out


def cmd_render(a):
    d = os.path.realpath(a.dir)
    acc = load(d, "accept.json", None)
    if acc is None:
        raise SystemExit("%s 里没有 accept.json，先 init" % d)
    facts = load(d, "facts.json", {})
    sent = []
    p = os.path.join(d, "sent", "index.jsonl")
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            sent = [json.loads(x) for x in f if x.strip()]
    deps = facts.get("deploy", {}).get("repos", {})
    dep = "、".join("%s=%s%s" % (n, VERDICT_CN.get(r["verdict"], r["verdict"]),
                               "（⚠ %s 被别的分支覆盖）" % ", ".join(s for s, v in r["services"].items() if v["includes"] == "overridden")
                               if any(v["includes"] == "overridden" for v in r["services"].values()) else "")
                       for n, r in deps.items()) or "不涉及"
    cnt = dict((s, [p for p in acc["points"] if p["status"] == s])
               for s in ("pass", "fail", "not-reached", "observed", "pending"))
    md = ["# %s UI 验收单 —— %s" % (facts.get("key") or acc.get("key") or "?", now()),
          "",
          "- 单子：%s  %s" % (facts.get("title") or acc.get("title") or "", facts.get("ones_url") or ""),
          "- 云控：%s ｜ 单子在 %s:%s" % (facts.get("console_url") or C.TEST_CONSOLE_URL, facts.get("host") or "?", facts.get("dir") or "?"),
          "- 测试环境部署：%s" % dep,
          "- 结论：过 %d ｜ 没过 %d ｜ 没触达 %d ｜ 仅记录 %d ｜ 未验 %d"
          % tuple(len(cnt[s]) for s in ("pass", "fail", "not-reached", "observed", "pending")),
          ]
    if acc.get("vehicle") or acc.get("duration_sec"):
        md.append("- 验收车：%s ｜ 执行耗时：%s 秒（headless 自动跑）"
                   % (acc.get("vehicle") or "?", acc.get("duration_sec") or "?"))
    md += ["- 只核「页面有没有变成验收点描述的样子」；布局 / 配色这类观感不判，看截图。", "",
          "| # | 验收点（页面 · 做什么 · 该看到什么） | 结果 | 证据 | 说明 |", "|---|---|---|---|---|"]
    for p in acc["points"]:
        md.append("| %s | %s · %s · %s | %s | %s | %s |" % (p["id"], p["page"], p["action"], p["expect"], LABEL[p["status"]],
                                                      "<br>".join(p["evidence"]) or "—", p["note"].replace("|", "／") or "—"))
    md += ["", "## 没过 / 没触达"]
    rows = ["- #%s %s：%s" % (p["id"], LABEL[p["status"]], p["note"] or "（没写说明）") for p in acc["points"] if p["status"] in ("fail", "not-reached")]
    md += rows or ["- 无"]
    obs = [p for p in acc["points"] if p["status"] == "observed"]
    if obs:
        md += ["", "## 仅记录（不算过，口径待拍板）"]
        md += ["- #%s %s：%s" % (p["id"], p["action"][:60], p["note"] or "（没写说明）") for p in obs]
    md += ["", "## 发过的报文（测试环境 Solace，都经 dry-run 过目）"]
    if sent:
        md += ["| # | 工具 | 环境 | 参数 | 发送时间 | rc |", "|---|---|---|---|---|---|"]
        md += ["| %s | %s | %s | `%s` | %s | %s |" % (e["n"], e["tool"], e["env"], " ".join(e["args"]), (e.get("send") or {}).get("at") or "（只 dry-run）",
                                                  (e.get("send") or {}).get("rc", "")) for e in sent]
    else:
        md.append("- 没发（本单不需要消息触发，或还没走到）")
    probs = problems(acc, d)
    if probs:
        md += ["", "## 未决", ""] + ["- " + x for x in probs]
    with open(os.path.join(d, "accept.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


def cmd_check(a):
    d = os.path.realpath(a.dir)
    acc = load(d, "accept.json", None)
    if acc is None:
        raise SystemExit("%s 里没有 accept.json，先 init" % d)
    probs = problems(acc, d)
    if probs:
        print("验收单不完整：\n" + "\n".join("- " + x for x in probs))
        return 1
    print("验收单完整：%d 条都有结论，每条「过」都有截图。%s" % (len(acc["points"]), os.path.join(d, "accept.md")))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="验收单：init / set / render / check")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--dir", required=True); i.add_argument("--points", required=True); i.set_defaults(fn=cmd_init)
    s = sub.add_parser("set"); s.add_argument("--dir", required=True); s.add_argument("id"); s.add_argument("--status", required=True, choices=STATUSES)
    s.add_argument("--evidence", help="截图路径，逗号分隔，相对 --dir 或绝对"); s.add_argument("--note", default="")
    s.add_argument("--marks", help='操作项标注（红框），JSON：{"shots/x.png": [[x,y,w,h],...]}（截图原始像素坐标）')
    s.set_defaults(fn=cmd_set)
    r = sub.add_parser("render"); r.add_argument("--dir", required=True); r.set_defaults(fn=cmd_render)
    c = sub.add_parser("check"); c.add_argument("--dir", required=True); c.set_defaults(fn=cmd_check)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
