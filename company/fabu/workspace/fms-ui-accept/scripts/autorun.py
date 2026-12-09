#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""auto rerun：自动把验收点文档里的步骤跑一遍（2026-12-03 设计，M4 前身）。

    autorun.py --dir <ui-accept 目录> [--only 1,3] [--dry-run]

- 步骤来源：accept.json 每条验收点的 steps（机器可执行）；导览的人读步骤也从它生成，单一真相。
- 步骤类型：
    {"kind":"solace","desc":…,"args":[…simulate 参数…],"dryrun":true}
        走 solace_sim.py：先 dry-run（闸门）再 --send；同一验收点内前一步 dry-run 过同参数才允许 send。
    {"kind":"loki","desc":…,"query":"{namespace=\"fms\",app=\"fms-jobflow\"} |= \"tos alarm\"",
     "expect":"已下发车端复位","withinSec":90,"everySec":10}
        轮询 Loki 直到 expect 出现在任意日志行；命中行存 notes/ 作为证据。
    {"kind":"api","desc":…,"url":"/system/bypass/search?page=1&pageSize=10",
     "save":{"var":"bid","path":"data.records","where":{"enabled":true},"key":"bypassId"},
     "expect":"…"}
        带登录 token GET 云控 /fabu-api 接口；可抽变量（后续步骤用 {{bid}} 引用）；expect 为响应正文子串。
    {"kind":"replay","desc":…,"transId":"aht_rst_alrm","vehicle":"IGV3001"}
        云控 Debug 重放：先 /solace-message-log/page?transId=… 取最新记录 id，再 POST /solace-message-log/replay/{id}。
    {"kind":"ui"} / {"kind":"manual","desc":…}
        autorun 跳过并标记 skipped（ui 需浏览器桥接，manual 需人工）。
- 可用性分层：云控（api/replay）不通时这些步骤记「网络欠账」继续跑 solace/loki 类；Loki 不通同理。
- 结论：可执行步骤全 ok → pass（evidence=notes/ 产物）；有 fail → fail（证据=现场输出）；无可执行步骤 → 不动状态。
- 全程产物：steps-run.jsonl（每步一行结果）→ 更新 accept.json → 重出 accept.md / guide.html。
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import accept_report as AR  # noqa: E402

FS_SERVER = os.path.realpath(os.path.join(HERE, "..", "..", "..", "..", "..", "psa-ahtfms", "fms-server"))
if not os.path.isdir(FS_SERVER):
    FS_SERVER = "/Users/wa/fabu/code/psa-ahtfms/fms-server"
CONSOLE = os.environ.get("FMS_UI_ACCEPT_CONSOLE_URL", "http://test.psa-fms.fabu.ai")
GATEWAY = CONSOLE + "/fabu-api"
LOKI = "http://192.168.3.98:3100"
MEMO = os.path.expanduser("~/.gemini/config/GEMINI.md")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def http(url, method="GET", headers=None, body=None, timeout=15):
    req = urllib.request.Request(url, method=method, data=body.encode() if isinstance(body, str) else body,
                                 headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def cloud_ok():
    try:
        s, _ = http(CONSOLE + "/", timeout=8)
        return s in (200, 301, 302, 304)
    except Exception:
        return False


def loki_ok():
    try:
        s, _ = http(LOKI + "/ready", timeout=8)
        return s == 200
    except Exception:
        return False


def token_for(d, force=False):
    tf = os.path.join(d, "notes", ".token")
    if not force and os.path.isfile(tf) and os.path.getsize(tf) > 100:
        return open(tf, encoding="utf-8").read().strip()
    memo = open(MEMO, encoding="utf-8").read()
    m = re.search(r"公司内网通用账号：`([^`]+)`\s*/\s*`([^`]+)`", memo)
    if not m:
        raise RuntimeError("备忘里没有内网账号")
    _, body = http(GATEWAY + "/system/user/login", "POST", {"Content-Type": "application/json"},
                   json.dumps({"username": m.group(1), "password": m.group(2)}))
    tok = (json.loads(body).get("data") or {}).get("token") or ""
    if not tok:
        raise RuntimeError("登录没拿到 token")
    os.makedirs(os.path.dirname(tf), exist_ok=True)
    with open(tf, "w", encoding="utf-8") as f:
        f.write(tok)
    return tok


def loki_lines(query, seconds):
    end = int(time.time())
    start = end - seconds
    q = (LOKI + "/loki/api/v1/query_range?query=" + urllib.parse.quote(query) +
         "&start=%d&end=%d&limit=200" % (start * 1e9, end * 1e9))
    _, body = http(q, timeout=20)
    d = json.loads(body)
    rows = []
    for stream in d.get("data", {}).get("result", []):
        for ts, line in stream.get("values", []):
            try:
                rows.append((int(ts), json.loads(line).get("message", line)))
            except Exception:
                rows.append((int(ts), line))
    rows.sort()
    return [m for _, m in rows]


def save_evidence(d, pid, si, kind, text):
    rel = "notes/autorun-p%s-s%d-%s.txt" % (pid, si, kind)
    full = os.path.join(d, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(text if text.endswith("\n") else text + "\n")
    return rel


def templ(s, variables):
    for k, v in variables.items():
        s = s.replace("{{%s}}" % k, str(v))
    return s


def main(argv=None):
    ap = argparse.ArgumentParser(description="auto rerun：按验收点的 steps 自动执行并出结论")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--only", help="只跑这些验收点，逗号分隔（默认跑所有带 steps 的）")
    ap.add_argument("--dry-run", action="store_true", help="只解析步骤和探活，不真执行")
    a = ap.parse_args(argv)

    d = os.path.realpath(a.dir)
    acc = json.load(open(os.path.join(d, "accept.json"), encoding="utf-8"))
    points = acc["points"]
    if a.only:
        want = {x.strip() for x in a.only.split(",")}
        points = [p for p in points if p["id"] in want]
    targets = [p for p in points if p.get("steps")]
    if not targets:
        raise SystemExit("没有带 steps 的验收点（accept.json 里 points[].steps 为空）")

    cloud, loki = cloud_ok(), loki_ok()
    print("探活：云控 %s ｜ Loki %s ｜ 云控不通时 api/replay 步骤记「网络欠账" % ("✓" if cloud else "✗", "✓" if loki else "✗"))

    token = None
    if cloud:
        try:
            token = token_for(d)
        except Exception as e:
            print("token 获取失败（api/replay 步骤将记欠账）：", e)
    runlog_path = os.path.join(d, "steps-run.jsonl")
    runlog = open(runlog_path, "a", encoding="utf-8")

    sim_python = os.path.join(FS_SERVER, ".venv", "bin", "python3")
    sim_script = os.path.join(FS_SERVER, ".claude", "skills", "simulate-htms-message", "scripts", "simulate_htms_message.py")
    dryrun_done = {}

    summary = []
    for p in targets:
        pid = p["id"]
        variables, ev_files, results = {}, [], []
        for si, step in enumerate(p["steps"], 1):
            kind = step.get("kind", "manual")
            desc = step.get("desc") or kind
            entry = {"point": pid, "step": si, "kind": kind, "desc": desc}
            if a.dry_run:
                results.append({"ok": None, "state": "dry-run 未执行"})
                continue
            if kind == "solace":
                args = [templ(x, variables) for x in step.get("args", [])]
                fp = json.dumps(args, ensure_ascii=False)
                # --send 是封装层自己的开关，必须在 -- 之前；-- 之后原样给 simulate
                base = [sys.executable, os.path.join(HERE, "solace_sim.py"), "--dir", d, "--tool", "htms"]
                if step.get("dryrun", True) or dryrun_done.get(fp) != "ok":
                    r = subprocess.run(base + ["--"] + args + ["--dry-run"], capture_output=True, text=True, timeout=120)
                    if r.returncode != 0:
                        ev = save_evidence(d, pid, si, "solace-dryrun", r.stdout + r.stderr)
                        entry.update(ok=False, state="dry-run 失败", evidence=ev)
                        results.append(entry); runlog.write(json.dumps(entry, ensure_ascii=False) + "\n"); break
                    dryrun_done[fp] = "ok"
                r = subprocess.run(base + ["--send", "--"] + args, capture_output=True, text=True, timeout=120)
                ev = save_evidence(d, pid, si, "solace-send", r.stdout + r.stderr)
                entry.update(ok=r.returncode == 0, state="rc=%d" % r.returncode, evidence=ev)
            elif kind == "loki":
                if not loki:
                    entry.update(ok=None, state="Loki 不可达，欠账")
                    results.append(entry); runlog.write(json.dumps(entry, ensure_ascii=False) + "\n"); break
                expect, within, every = step.get("expect", ""), int(step.get("withinSec", 90)), int(step.get("everySec", 10))
                hit, lines = False, []
                end = time.time() + within
                while time.time() < end:
                    lines = loki_lines(step.get("query", ""), max(60, within))
                    if expect in "".join(lines):
                        hit = True
                        break
                    time.sleep(every)
                ev = save_evidence(d, pid, si, "loki", "\n".join(lines) or "(无日志)")
                entry.update(ok=hit, state="expect %s" % ("命中" if hit else "%ds 未出现" % within), evidence=ev)
            elif kind in ("api", "replay"):
                if not cloud or not token:
                    entry.update(ok=None, state="云控不可达，网络欠账")
                    results.append(entry); runlog.write(json.dumps(entry, ensure_ascii=False) + "\n"); break
                try:
                    if kind == "api":
                        url = GATEWAY + templ(step.get("url", ""), variables)
                        tmo = int(step.get("timeoutSec", 20))
                        try:
                            _, body = http(url, headers={"Authorization": "Bearer " + token}, timeout=tmo)
                        except Exception:
                            # 云控走 VPN fake-ip，偶发超时：只重试一次，再失败才算这一步挂
                            time.sleep(3)
                            _, body = http(url, headers={"Authorization": "Bearer " + token}, timeout=tmo)
                        text = body
                        if step.get("save"):
                            sv = step["save"]
                            data = json.loads(body)
                            for k in sv.get("path", "").split("."):
                                data = data.get(k) if isinstance(data, dict) else data
                            rows = data if isinstance(data, list) else []
                            w = sv.get("where") or {}
                            match = [x for x in rows if all(x.get(k) == v for k, v in w.items())]
                            pool = match or rows
                            variables[sv["var"]] = pool[0].get(sv.get("key")) if pool else None
                            text = "%s\n→ 变量 %s=%s" % (body[:600], sv["var"], variables.get(sv["var"]))
                        ok = (not step.get("expect")) or (step["expect"] in body)
                    else:
                        q = templ(step.get("transId", ""), variables)
                        _, body = http(GATEWAY + "/solace-message-log/page?transId=%s&pageSize=5" % urllib.parse.quote(q),
                                       headers={"Authorization": "Bearer " + token}, timeout=20)
                        data = json.loads(body).get("data") or {}
                        rowsd = data.get("records") or data.get("list") or []
                        if not rowsd:
                            entry.update(ok=False, state="消息日志里没有 transId=%s 的记录" % q)
                            results.append(entry); runlog.write(json.dumps(entry, ensure_ascii=False) + "\n"); break
                        mid = rowsd[0].get("id")
                        veh = templ(step.get("vehicle", ""), variables)
                        payload = json.dumps({"vehicleName": veh}) if veh else "{}"
                        s2, body2 = http(GATEWAY + "/solace-message-log/replay/%s" % mid, "POST",
                                         {"Authorization": "Bearer " + token, "Content-Type": "application/json"}, payload, timeout=30)
                        text = "replay id=%s vehicle=%s → HTTP %s %s" % (mid, veh or "(原车)", s2, body2[:300])
                        ok = s2 == 200
                    ev = save_evidence(d, pid, si, kind, text)
                    entry.update(ok=ok, state="ok" if ok else "expect 未命中", evidence=ev)
                except Exception as e:
                    entry.update(ok=False, state=str(e)[:160])
            else:
                entry.update(ok=None, state="skipped（%s）" % ("需浏览器桥接" if kind == "ui" else "需人工"))
            results.append(entry)
            runlog.write(json.dumps(entry, ensure_ascii=False) + "\n")
            if entry.get("ok") is False:
                break

        execs = [r for r in results if r.get("ok") is not None]
        if not execs:
            note = "autorun 无可执行步骤（%s）" % "；".join(r.get("state", "") for r in results)
            p["note"] = (p.get("note") + "｜" if p.get("note") else "") + note
            summary.append({"point": pid, "verdict": "skipped"})
            continue
        all_ok = all(r["ok"] for r in execs)
        evs = [r["evidence"] for r in results if r.get("evidence")]
        p["status"] = "pass" if all_ok else "fail"
        p["evidence"] = evs
        p["note"] = "autorun %s：%s" % (now(), "；".join("%s.%s %s %s" % (r["point"], r["step"], r.get("kind", ""), r.get("state", "")) for r in results))
        summary.append({"point": pid, "verdict": p["status"], "steps": len(execs)})

    runlog.close()
    with open(os.path.join(d, "accept.json"), "w", encoding="utf-8") as f:
        json.dump(acc, f, ensure_ascii=False, indent=1)
    subprocess.run([sys.executable, os.path.join(HERE, "accept_report.py"), "render", "--dir", d],
                   capture_output=True, text=True)
    subprocess.run([sys.executable, os.path.join(HERE, "make_guide.py"), "--dir", d], capture_output=True, text=True)
    for s in summary:
        print(s)
    print("已更新 accept.json / accept.md / guide.html；逐步结果在 steps-run.jsonl")


import urllib.parse  # noqa: E402


def String(x):  # 防手误兜底
    return str(x)


if __name__ == "__main__":
    main()
