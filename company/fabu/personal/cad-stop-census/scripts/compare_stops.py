#!/usr/bin/env python3
"""两版 STOP 清单逐项比对 -> out/compare.json, 控制台打印摘要.

用法: python compare_stops.py
环境: STOPCMP_OLD / STOPCMP_NEW  两版标签(默认 v15 / v16), 读 out/stops_<tag>.json 与 out/hidden_<tag>.json
匹配规则: 大类相同(笔画画的 = 管线方框牌 / 搜索到的方框牌·无框字样; 文字实体)且中心相距 <= MATCH_M 视为同一个;
其余旧版未匹配 = 去掉, 新版未匹配 = 新增.
"""

import json
import math
import os

ROOT = os.environ.get("STOPCMP_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
os.makedirs(OUT, exist_ok=True)

MATCH_M = 1.0  # 两版里中心相距不超过这个距离、且大类相同的, 视为同一个
OLD = os.environ.get("STOPCMP_OLD", "v15")  # 旧版、新版的标签, 与 make_excel.py / verify_outputs.py 共用
NEW = os.environ.get("STOPCMP_NEW", "v16")
A = json.load(open("%s/stops_%s.json" % (OUT, OLD)))
B = json.load(open("%s/stops_%s.json" % (OUT, NEW)))
HID_A = json.load(open("%s/hidden_%s.json" % (OUT, OLD)))  # 隐藏图层上的(不进清单), 只用来解释新增/去掉
HID_B = json.load(open("%s/hidden_%s.json" % (OUT, NEW)))
cls = lambda s: "文字" if s["kind"] == "文字" else "笔画"


def dist(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


cands = sorted((dist(a, b), i, j) for i, a in enumerate(A) for j, b in enumerate(B) if cls(a) == cls(b))
used_a, used_b, pairs = set(), set(), []
for d, i, j in cands:
    if d > MATCH_M:
        break
    if i in used_a or j in used_b:
        continue
    used_a.add(i)
    used_b.add(j)
    pairs.append((i, j, d))
gone = [i for i in range(len(A)) if i not in used_a]
added = [j for j in range(len(B)) if j not in used_b]
assert len(pairs) * 2 + len(gone) + len(added) == len(A) + len(B)

rows = []
for j in added:
    b = B[j]
    near = sorted((dist(A[i], b), i) for i in gone)
    h = min(HID_A, key=lambda s: dist(s, b))
    rows.append(dict(change="新增", v16=b["index"], v15=None, x16=b["x"], y16=b["y"], dist=None, near_gone=[(A[n[1]]["index"], round(n[0], 1)) for n in near[:2]],
                     was_hidden=bool(dist(h, b) <= MATCH_M)))
for i in gone:
    a = A[i]
    h = min(HID_B, key=lambda s: dist(s, a))
    rows.append(dict(change="去掉", v16=None, v15=a["index"], x15=a["x"], y15=a["y"], dist=None, now_hidden=bool(dist(h, a) <= MATCH_M)))
for i, j, d in sorted(pairs, key=lambda p: B[p[1]]["index"]):
    a, b = A[i], B[j]
    rows.append(
        dict(change="保留", v16=b["index"], v15=a["index"], x15=a["x"], y15=a["y"], x16=b["x"], y16=b["y"], dist=d,
             handle_changed=sorted(a["handles"]) != sorted(b["handles"]), layer_changed=a["layer"] != b["layer"],
             visible_changed=a["visible"] != b["visible"], rot_changed=abs(((a["rot"] - b["rot"]) + 180) % 360 - 180) > 0.5,
             kind_changed=a["kind"] != b["kind"])
    )

json.dump(rows, open("%s/compare.json" % OUT, "w"), ensure_ascii=False, indent=1)
n = {k: sum(1 for r in rows if r["change"] == k) for k in ("保留", "新增", "去掉")}
print("V1.5 %d 个, V1.6 %d 个: %s" % (len(A), len(B), n))
for tag, S in (("V1.5", A), ("V1.6", B)):
    print("  %s: 可见图层 %d 个, 隐藏图层 %d 个; 按来源 %s" % (
        tag, sum(s["visible"] for s in S), sum(not s["visible"] for s in S),
        {k: sum(1 for s in S if s["src"] == k) for k in ("pipeline", "search", "text")}))
for r in rows:
    if r["change"] != "保留":
        print("  %s: V1.5序号=%s V1.6序号=%s V1.5=(%s) V1.6=(%s) 近处的去掉项=%s" % (
            r["change"], r["v15"], r["v16"], (r.get("x15"), r.get("y15")) if r.get("x15") is not None else None,
            (r.get("x16"), r.get("y16")) if r.get("x16") is not None else None, r.get("near_gone", "")))
kept = [r for r in rows if r["change"] == "保留"]
print("保留 %d 个: 最大位移 %.4f m; 句柄变 %d; 图层变 %d; 可见性变 %d; 朝向变 %d" % (
    len(kept), max(r["dist"] for r in kept), sum(r["handle_changed"] for r in kept), sum(r["layer_changed"] for r in kept),
    sum(r["visible_changed"] for r in kept), sum(r["rot_changed"] for r in kept)))
for r in kept:
    if r["handle_changed"] or r["layer_changed"] or r["visible_changed"] or r["rot_changed"] or r["dist"] > 0.01:
        a, b = A[r["v15"] - 1], B[r["v16"] - 1]
        print("   V1.6序号 %d (%s): 句柄 %s -> %s, 图层 %r -> %r, 可见 %s -> %s, 位移 %.4f" % (
            r["v16"], b["kind"], ",".join(a["handles"]), ",".join(b["handles"]), a["layer"][:40], b["layer"][:40], a["visible"], b["visible"], r["dist"]))
