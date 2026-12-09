#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M2 产出：把验收单 + 截图打成自包含导览 HTML（base64 内嵌，单文件可直接发人 / 打印成 PDF）。

    make_guide.py --dir <ui-accept 目录> [--out guide.html]
数据源：accept.json（验收点、结论、证据、说明）+ facts.json（单号、环境、部署说明）+ shots/。
只读这些文件，不连浏览器；观感文案不判（导览只呈现「做了什么 · 该看到什么 · 实际截图」）。
"""
import argparse
import base64
import datetime
import json
import mimetypes
import os
import re
import struct
from string import Template

VERDICT_CN = {"pass": "过", "fail": "没过", "not-reached": "没触达", "observed": "仅记录", "pending": "未验"}
VERDICT_CLS = {"pass": "ok", "fail": "bad", "not-reached": "warn", "observed": "warn", "pending": "idle"}

TEMPLATE = """<!doctype html>
<html lang="zh-CN" data-zcode-design>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>$KEY · UI 验收导览</title>
<style>
:root { color-scheme: light; --bg:#f4f6f8; --surface:#fff; --fg:#1b1f24; --muted:#5c6570; --border:#d6dbe1;
  --ok:#247047; --bad:#c0392b; --warn:#7f5a00; --brand:#1D6FD6; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--fg); font: 400 15px/1.6 "PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif; }
main { max-width: 920px; margin: 0 auto; padding: 32px 20px 64px; }
header h1 { font-size: 22px; margin: 0 0 4px; letter-spacing: -.01em; }
header .sub { color: var(--muted); font-size: 13px; margin-bottom: 14px; }
.summary { display: flex; gap: 20px; padding: 12px 16px; background: var(--surface); border: 1px solid var(--border); border-radius: 8px; font-size: 14px; margin-bottom: 10px; flex-wrap: wrap; }
.summary b { font-size: 18px; margin-right: 4px; }
.summary .ok b { color: var(--ok); } .summary .bad b { color: var(--bad); } .summary .warn b { color: var(--warn); }
.env { color: var(--muted); font-size: 12.5px; margin-bottom: 26px; }
.env code { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px; }
.card { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 18px 20px; margin-bottom: 18px; }
.card .head { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; flex-wrap: wrap; }
.card .no { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px; color: var(--muted); border: 1px solid var(--border); border-radius: 4px; padding: 1px 6px; }
.card h2 { font-size: 16px; margin: 0; font-weight: 600; }
.badge { margin-left: auto; font-size: 13px; font-weight: 600; padding: 2px 12px; border-radius: 4px; letter-spacing: .08em; }
.badge.ok { color: var(--ok); border: 2px solid var(--ok); }
.badge.bad { color: var(--bad); border: 2px solid var(--bad); }
.badge.warn { color: var(--warn); border: 2px solid var(--warn); }
.badge.idle { color: var(--muted); border: 2px solid var(--border); }
.expect { font-size: 15px; margin: 0 0 14px; }
.expect b { color: var(--muted); font-weight: 500; }
figure { margin: 10px 0; }
.howto { margin: 0 0 12px; padding-left: 22px; }
.howto li { margin: 8px 0; font-size: 14px; }
.cmd { margin: 6px 0 2px; padding: 8px 10px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12.5px; white-space: pre-wrap; word-break: break-all; }
.where { display: block; color: var(--muted); font-size: 12.5px; margin-top: 2px; }
.replay { font-size: 13px; color: var(--muted); border-top: 1px dashed var(--border); margin: 8px 0 0; padding-top: 6px; }
.manual { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 18px 20px; margin-bottom: 18px; }
.manual h2 { font-size: 16px; margin: 0 0 10px; }
.manual h3 { font-size: 14px; margin: 14px 0 6px; }
.manual ul, .manual ol { margin: 6px 0; padding-left: 22px; }
.manual li { margin: 5px 0; font-size: 14px; }
.manual code { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12.5px; background: var(--bg); padding: 1px 5px; border-radius: 3px; }
.shotbox { position: relative; }
.shotbox .mark { position: absolute; border: 3px solid #e03131; border-radius: 2px; box-shadow: 0 0 0 1px rgba(255,255,255,.55), 0 0 10px rgba(224,49,49,.45); }
figure img { width: 100%; border: 1px solid var(--border); border-radius: 6px; }
figcaption { font-size: 12px; color: var(--muted); margin-top: 4px; font-family: ui-monospace, Menlo, Consolas, monospace; }
.note { font-size: 15px; color: var(--fg); font-weight: 500; margin: 14px 0 0; background: color-mix(in srgb, var(--brand) 6%, var(--surface)); border-left: 3px solid var(--brand); border-radius: 0 6px 6px 0; padding: 10px 14px; }
.note b { color: var(--brand); font-weight: 600; }
.none { color: var(--muted); font-size: 13px; }
.muse { font-size: 14px; color: var(--fg); background: color-mix(in srgb, var(--brand) 6%, var(--surface)); border-left: 3px solid var(--brand); padding: 10px 14px; border-radius: 0 6px 6px 0; }
.msg { border: 1px solid var(--border); border-radius: 6px; padding: 12px 14px; margin: 10px 0; }
.mh { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.mn { font-size: 13px; font-weight: 600; }
.mt { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px; color: var(--muted); }
.ms { margin-left: auto; font-size: 12px; color: var(--ok); font-weight: 600; }
.mk, .mtopic, .margs { font-size: 13px; margin: 4px 0; word-break: break-all; }
.mk code, .mtopic code, .margs code { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px; background: var(--bg); padding: 1px 5px; border-radius: 3px; }
details { margin-top: 8px; }
summary { cursor: pointer; font-size: 13px; color: var(--brand); font-weight: 500; }
pre { margin: 8px 0 0; padding: 10px 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px; line-height: 1.5; white-space: pre-wrap; word-break: break-word; max-height: 320px; overflow: auto; }
footer { color: var(--muted); font-size: 12px; margin-top: 28px; }
@media print { body { background: #fff; } .card { break-inside: avoid; border-color: #ccc; } }
</style>
</head>
<body>
<main>
<header>
  <h1>$KEY · UI 验收导览</h1>
  <div class="sub">$TITLE</div>
  <div class="summary"><span class="ok"><b>$P</b>过</span><span class="bad"><b>$F</b>没过</span><span class="warn"><b>$W</b>没触达</span><span class="warn"><b>$O</b>仅记录</span><span><b>$I</b>未验</span></div>
  <div class="env">云控 <code>$CONSOLE</code> ｜ 验收车 <code>$VEH</code> ｜ 执行耗时 <code>$DUR 秒</code>（headless 自动跑） ｜ 测试环境部署：<code>$DEP</code> ｜ 结论是 agent 初判、经逐条截图核验；布局 / 配色等观感请看截图自行判断。</div>
</header>
$MANUAL
$CARDS
$MSGS
<footer>生成于 $NOW · 数据源 issues/fms/$SLUG/ui-accept/（accept.json + shots/）· 布局配色不判，观感请看截图</footer>
</main>
</body>
</html>"""


def img64(d, rel):
    p = os.path.join(d, rel)
    if not os.path.isfile(p) or os.path.getsize(p) == 0:
        return None
    mime = mimetypes.guess_type(p)[0] or "image/png"
    with open(p, "rb") as f:
        return "data:%s;base64,%s" % (mime, base64.b64encode(f.read()).decode())


def png_size(p):
    """截图原始像素尺寸（标注红框按百分比换算要用）。"""
    try:
        with open(p, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", head[16:24])
    except OSError:
        pass
    return None


def shot_html(d, rel, marks):
    """证据渲染：图片（.png/.jpg）内嵌 + 操作项红框（可选）；文本证据（.txt/.log/.json/.md）按代码块内嵌。"""
    full = os.path.join(d, rel)
    if not os.path.isfile(full) or os.path.getsize(full) == 0:
        return '<p class="none">（证据缺失：%s）</p>' % rel
    ext = os.path.splitext(rel)[1].lower()
    if ext in (".txt", ".log", ".json", ".md"):
        with open(full, encoding="utf-8", errors="replace") as f:
            content = f.read()
        return '<figure><figcaption>%s（文本证据）</figcaption><pre class="logev">%s</pre></figure>' % (
            rel, content.replace("&", "&amp;").replace("<", "&lt;"))
    src = img64(d, rel)
    if not src:
        return '<p class="none">（证据缺失：%s）</p>' % rel
    dims = png_size(full) or (1280, 720)
    boxes = ""
    for b in (marks or {}).get(rel, []):
        x, y, w, h = b
        boxes += ('<div class="mark" style="left:%.2f%%;top:%.2f%%;width:%.2f%%;height:%.2f%%"></div>'
                  % (x / dims[0] * 100, y / dims[1] * 100, w / dims[0] * 100, h / dims[1] * 100))
    cap = rel + ("（红框 = 操作项）" if boxes else "")
    return ('<figure class="shotbox"><img loading="lazy" src="%s" alt="%s">%s<figcaption>%s</figcaption></figure>'
            % (src, rel, boxes, cap))


def load_messages(d):
    """sent/index.jsonl + 各 dry-run 输出 → 报文留档（topic / trans_id / vehicle / 完整 payload JSON）。"""
    idx = os.path.join(d, "sent", "index.jsonl")
    if not os.path.isfile(idx):
        return []
    msgs = []
    with open(idx, encoding="utf-8") as f:
        entries = [json.loads(x) for x in f if x.strip()]
    for e in entries:
        topic = trans = veh = payload = None
        dr = e.get("dryrun") or {}
        drf = os.path.join(d, dr.get("file", "")) if dr.get("file") else ""
        if drf and os.path.isfile(drf):
            with open(drf, encoding="utf-8") as f:
                txt = f.read()
            m = re.search(r"^topic\s*:\s*(.+)$", txt, re.M)
            topic = m.group(1).strip() if m else None
            m = re.search(r"^trans_id\s*:\s*(\S+)", txt, re.M)
            trans = m.group(1) if m else None
            m = re.search(r"^vehicle\s*:\s*(.+)$", txt, re.M)
            veh = m.group(1).strip() if m else None
            m = re.search(r"payload\s*:.*?\n(\{.*)", txt, re.S)
            payload = m.group(1).strip() if m else None
        msgs.append({"n": e.get("n"), "tool": e.get("tool"), "args": " ".join(e.get("args", [])),
                     "sent": bool(e.get("send")), "topic": topic, "trans_id": trans, "vehicle": veh, "payload": payload})
    return msgs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    d = os.path.realpath(a.dir)
    acc = json.load(open(os.path.join(d, "accept.json"), encoding="utf-8"))
    # facts.json 由 deploy_state.py 产出；headless 直接跑用例时可以没有它（只缺部署判据那一段）
    fp = os.path.join(d, "facts.json")
    facts = json.load(open(fp, encoding="utf-8")) if os.path.isfile(fp) else {}
    out = a.out or os.path.join(d, "guide.html")

    # observed = 仅记录事实、口径待拍板，不算过但也要在导览里列出来
    cnt = {s: sum(1 for p in acc["points"] if p["status"] == s)
           for s in ("pass", "fail", "not-reached", "observed", "pending")}
    key = facts.get("key") or acc.get("key") or ""
    dep = "、".join("%s=%s" % (n, r["verdict"]) for n, r in (facts.get("deploy", {}).get("repos") or {}).items()) or "不涉及"
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    cards = []
    for p in acc["points"]:
        marks = p.get("marks") or {}
        imgs = [shot_html(d, ev, marks) for ev in p.get("evidence", [])]
        imgs = [x for x in imgs if x.startswith("<figure") or "none" in x]
        # 步骤：优先从机器可执行的 steps 生成（单一真相）；没有才回退到人写的 howto
        steps_html = ""
        if p.get("steps"):
            lis = []
            for s in p["steps"]:
                k = s.get("kind", "manual")
                if k in ("api", "ui", "verify", "observe"):
                    # headless 用例的实际执行轨迹：人读版，供手动复核照着做
                    tag = {"api": "造场景", "ui": "UI 操作", "verify": "后端核对", "observe": "记录"}[k]
                    val = s.get("r")
                    txt = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
                    lis.append("<li><b>[%s] %s</b><span class=\"where\">↳ %s</span></li>"
                               % (tag, s.get("name", ""), txt[:200]))
                elif k == "solace":
                    cmd = ("cd /Users/wa/fabu/code/psa-ahtfms/fms-server && .venv/bin/python3 "
                           ".claude/skills/simulate-htms-message/scripts/simulate_htms_message.py --env test "
                           + " ".join(s.get("args", []))
                           + ("　（先带 --dry-run 预览，去掉即真发）" if s.get("dryrun") else ""))
                    where = "topic 由脚本按模板拼；fms-jobflow 收到后处理"
                    lis.append("<li><b>%s</b><pre class=\"cmd\">%s</pre><span class=\"where\">↳ %s</span></li>" % (s.get("desc", "发送"), cmd, where))
                elif k == "loki":
                    cmd = ("curl -sG \"http://192.168.3.98:3100/loki/api/v1/query_range\" "
                           "--data-urlencode 'query=%s' --data-urlencode \"start=$(date -v-10M +%%s)000000000\" "
                           "--data-urlencode \"end=$(date +%%s)000000000\"" % s.get("query", ""))
                    lis.append("<li><b>%s（等 ≤%ss）</b><pre class=\"cmd\">%s</pre><span class=\"where\">↳ 出现：%s</span></li>" % (
                        s.get("desc", "验证日志"), s.get("withinSec", 90), cmd, s.get("expect", "")))
                elif k == "api":
                    cmd = "TOKEN=…（notes/.token 或登录接口）\ncurl -s \"http://test.psa-fms.fabu.ai/fabu-api%s\" -H \"Authorization: Bearer $TOKEN\"" % s.get("url", "")
                    lis.append("<li><b>%s</b><pre class=\"cmd\">%s</pre><span class=\"where\">↳ %s</span></li>" % (
                        s.get("desc", "查接口"), cmd, ("校验响应含：" + s["expect"]) if s.get("expect") else "取数存变量"))
                elif k == "replay":
                    lis.append("<li><b>%s</b> 云控 <b>Debug → Solace Message Log</b>（/debug/message-log）按 trans_id=<code>%s</code> 筛 → Replay（可填车号 <code>%s</code>）</li>" % (
                        s.get("desc", "Debug 重放"), s.get("transId", ""), s.get("vehicle", "留空=原车")))
                else:
                    lis.append("<li><b>%s</b>（%s）</li>" % (s.get("desc", k), k))
            steps_html = '<ol class="howto">%s</ol>' % "\n".join(lis)
        else:
            steps = []
            for i, h in enumerate(p.get("howto", []), 1):
                cmd = '<pre class="cmd">%s</pre>' % h["cmd"] if h.get("cmd") else ""
                steps.append('<li><b>%s</b>%s%s</li>' % (h.get("t", ""), cmd, ('<span class="where">↳ ' + h["where"] + "</span>") if h.get("where") else ""))
            steps_html = '<ol class="howto">%s</ol>' % "\n".join(steps) if steps else ""
        cls = VERDICT_CLS.get(p["status"], "idle")
        cards.append("""<section class="card">
  <div class="head"><span class="no">#%s</span><h2>%s · <strong>%s</strong></h2><span class="badge %s">%s</span></div>
  <p class="expect"><b>该看到：</b>%s</p>
  %s
  %s
  <p class="note"><b>操作与结果：</b>%s</p>
</section>""" % (p["id"], p["page"], p["action"], cls, VERDICT_CN.get(p["status"], p["status"]),
                  p["expect"], steps_html, "\n".join(imgs) or '<p class="none">（无截图）</p>', p.get("note") or ""))

    msgs = load_messages(d)
    if msgs:
        rows = []
        for m in msgs:
            state = '已发送' if m["sent"] else '（只 dry-run，未发送）'
            rows.append("""<div class="msg"><div class="mh"><span class="mn">第 %s 批</span><span class="mt">%s · %s</span><span class="ms">%s</span></div>
  <p class="mk">trans_id <code>%s</code> ｜ vehicle <code>%s</code> ｜ <code>%s</code></p>
  <p class="mtopic">topic <code>%s</code></p>
  <p class="margs">simulate 参数 <code>%s</code></p>
  <details><summary>完整报文 JSON（留档，供与仿真车真实报文对比）</summary><pre>%s</pre></details>
  <p class="replay">↻ 手动重发：云控 <b>Debug → Solace Message Log</b> 按 trans_id 筛出这条记录点 <b>Replay</b>（可换车号）。</p></div>""" % (
                m["n"], m["tool"], m["env"] if "env" in m else "test", state, m["trans_id"] or "—", m["vehicle"] or "—",
                m["args"], m["topic"] or "—", m["args"], m["payload"] or "（未取到 payload）"))
        msgs_html = '<section class="card"><div class="head"><h2>Solace 报文留档</h2></div><p class="muse">直推报文是云控单侧验证的基准：测试后续用仿真车发真实指令时，按 trans_id + body 关键字段与下面留档逐项对比。</p>%s</section>' % "\n".join(rows)
    else:
        msgs_html = '<section class="card"><div class="head"><h2>Solace 报文留档</h2></div><p class="none">本单未发报文（不需要消息触发）。</p></section>'

    html = Template(TEMPLATE).substitute(
        KEY=key, TITLE=facts.get("title") or "", P=cnt["pass"], F=cnt["fail"], W=cnt["not-reached"],
        O=cnt["observed"], I=cnt["pending"], VEH=acc.get("vehicle") or "", DUR=acc.get("duration_sec") or "",
        CONSOLE=facts.get("console_url") or "", DEP=dep, CARDS="\n".join(cards), MSGS=msgs_html, NOW=now, SLUG=facts.get("slug") or "",
        MANUAL=open(os.path.join(d, "manual.html"), encoding="utf-8").read() if os.path.isfile(os.path.join(d, "manual.html")) else "")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print("导览已生成：%s（%d 条验收点，%d 张截图内嵌）" % (out, len(acc["points"]), sum(len(p.get("evidence", [])) for p in acc["points"])))


if __name__ == "__main__":
    main()
