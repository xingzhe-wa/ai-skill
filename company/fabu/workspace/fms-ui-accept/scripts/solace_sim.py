#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则 3：发 Solace 先过目。发送器不重写——直接用 fms-server 现成的 simulate-*（六个都带 --dry-run / --env，
topic 模板、消息体、前置条件都在那边的 SKILL.md 里），这里只加两道闸：

    solace_sim.py --dir D --tool htms [--env test] -- <simulate 参数…>      # dry-run：只打印 topic + 报文，不连 Solace
    solace_sim.py --dir D --tool htms [--env test] --send -- <同样的参数…>   # 真发：测试环境的 broker

① 没 dry-run 过的参数不许发：--send 按参数指纹找最近一次 dry-run，对不上 / dry-run 失败过 → 拒绝。
② 发过的都留痕在 D/sent/：dry-run 和真发各一份输出 + index.jsonl，验收单的报文清单从这里读。

--dir 必须是 ticket_facts.py facts 落过 facts.json 的目录（先齐事实再发消息）。
默认 --env test = tcp://192.168.3.192:55555，和 global-fms.yaml 里测试环境的 solace.host 一致；发别的环境要显式写出来。
工具：htms（陆侧 TOS 作业 JSON）/ ns（车端二进制）/ alarm（车端告警）/ job-scenario / cockpit / endfeed，
参数见 fms-server/.claude/skills/simulate-<x>/SKILL.md。
"""
import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import common as C  # noqa: E402


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load_index(d):
    p = os.path.join(d, "sent", "index.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def save_index(d, entries):
    os.makedirs(os.path.join(d, "sent"), exist_ok=True)
    with open(os.path.join(d, "sent", "index.jsonl"), "w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def fingerprint(tool, env_args, args):
    h = hashlib.sha256(json.dumps([tool, env_args, args], ensure_ascii=False, sort_keys=False).encode("utf-8"))
    return h.hexdigest()[:16]


def run(cmd, cwd, out_file):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=180)
    text = "$ %s\n\n%s%s" % (" ".join(cmd), r.stdout, ("\n[stderr]\n" + r.stderr) if r.stderr.strip() else "")
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(text)
    return r.returncode, text


def main(argv=None):
    p = argparse.ArgumentParser(description="dry-run 门禁 + 发送留痕；-- 后面是 simulate 脚本自己的参数")
    p.add_argument("--dir", required=True, help="ui-accept 目录（里面有 facts.json）")
    p.add_argument("--tool", required=True, choices=sorted(C.TOOLS), help="哪个 simulate 工具")
    p.add_argument("--env", default=C.TEST_SOLACE_ENV, help="simulate 脚本的 --env（默认 test）")
    p.add_argument("--send", action="store_true", help="真发（默认只 dry-run）")
    p.add_argument("--python", help="覆盖跑脚本的 python（测试用）")
    p.add_argument("--tool-script", help="覆盖 simulate 脚本路径（测试用）")
    p.add_argument("args", nargs="*", help="-- 之后的参数原样给 simulate 脚本")
    a = p.parse_args(argv)

    d = os.path.realpath(a.dir)
    if not os.path.isfile(os.path.join(d, "facts.json")):
        raise SystemExit("%s 里没有 facts.json：先跑 ticket_facts.py facts <单号>（规则 1，事实先齐再发消息）" % d)
    args = [x for x in a.args if x != "--dry-run"]
    env_args = [] if any(x in ("--env", "--host") for x in args) else ["--env", a.env]
    env = a.env if not any(x in ("--env", "--host") for x in args) else "(参数里显式指定)"
    if env != C.TEST_SOLACE_ENV:
        print("注意：发的不是 test 环境（%s），而验收的云控是测试环境——确认这是你要的\n" % env)
    skill, script = C.TOOLS[a.tool]
    srv = C.repo("fms-server")
    tool = a.tool_script or os.path.join(srv, ".claude", "skills", skill, "scripts", script)
    py = a.python or os.path.join(srv, ".venv", "bin", "python3")
    if not os.path.isfile(tool):
        raise SystemExit("找不到 simulate 脚本：%s" % tool)
    if not os.path.isfile(py):
        raise SystemExit("找不到 %s：fms-server 要先建 .venv 并装 solace-pubsubplus（见 fms-server/.claude/skills/%s/SKILL.md 前置条件）" % (py, skill))

    fp = fingerprint(a.tool, env_args, args)
    os.makedirs(os.path.join(d, "sent"), exist_ok=True)
    entries = load_index(d)
    entry = next((e for e in entries if e["fp"] == fp), None)
    if entry is None:
        entry = {"n": len(entries) + 1, "fp": fp, "tool": a.tool, "env": env, "args": args}
        entries.append(entry)
    base = os.path.join(d, "sent", "%02d-%s-%s.txt" % (entry["n"], "%s", a.tool))

    if not a.send:
        rc, text = run([py, tool] + env_args + args + ["--dry-run"], srv, base % "dryrun")
        entry["dryrun"] = {"file": os.path.relpath(base % "dryrun", d), "at": now(), "rc": rc}
        save_index(d, entries)
        print(text)
        print("--- dry-run 保存：%s（rc=%d）" % (base % "dryrun", rc))
        print("过目没问题就用一模一样的参数加 --send 发；要改参数先重新 dry-run。" if rc == 0 else "dry-run 本身失败了，先改参数。")
        return rc

    dr = entry.get("dryrun") or {}
    if dr.get("rc") != 0 or not os.path.isfile(os.path.join(d, dr.get("file", ""))):
        raise SystemExit("拒绝发送：这组参数还没有成功的 dry-run（先不带 --send 跑一遍，给用户过目）")
    if entry.get("send"):
        print("注意：这组参数 %s 已经发过一次，这次是重发" % entry["send"]["at"])
    rc, text = run([py, tool] + env_args + args, srv, base % "send")
    entry["send"] = {"file": os.path.relpath(base % "send", d), "at": now(), "rc": rc}
    save_index(d, entries)
    print(text[-3000:])
    print("--- 发送记录：%s（rc=%d）" % (base % "send", rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
