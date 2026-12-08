#!/usr/bin/env python3
"""列出 dxf2raw 实体 JSONL 里落在矩形窗口内的实体, 按 (类型, 图层, 颜色, 块基名, 可见) 汇总; --detail 逐条列出.

用法: python window.py <jsonl> <x0> <y0> <x1> <y1> [--detail] [--layer 子串]
"""

import json
import sys
from collections import Counter, defaultdict

args = [a for a in sys.argv[1:] if not a.startswith("--")]
detail = "--detail" in sys.argv
layer_filter = None
if "--layer" in sys.argv:
    layer_filter = sys.argv[sys.argv.index("--layer") + 1]
    args = [a for a in args if a != layer_filter]
jsonl_path = args[0]
x0, y0, x1, y1 = map(float, args[1:5])


def points_of(rec):
    g = rec.get("geometry") or {}
    t = rec.get("entity_type")
    if t == "ARC" and g.get("center") is not None:
        cx, cy = g["center"][0], g["center"][1]
        r = g.get("radius") or 0
        return [(cx - r, cy - r), (cx + r, cy + r)]
    if t == "CIRCLE" and g.get("center") is not None:
        cx, cy = g["center"][0], g["center"][1]
        r = g.get("radius") or 0
        return [(cx - r, cy - r), (cx + r, cy + r)]
    out = []

    def walk(v):
        if isinstance(v, list):
            if len(v) >= 2 and isinstance(v[0], (int, float)) and isinstance(v[1], (int, float)):
                out.append((v[0], v[1]))
            else:
                for c in v:
                    walk(c)

    for k in ("points", "insert"):
        walk(g.get(k))
    walk(g.get("rings"))
    return out


def block_base(name):
    return name.split(" - ")[0] if name else ""


groups = Counter()
rows = []
with open(jsonl_path, encoding="utf-8") as f:
    for line in f:
        rec = json.loads(line)
        if layer_filter and layer_filter not in (rec.get("layer") or ""):
            continue
        pts = points_of(rec)
        if not any(x0 <= px <= x1 and y0 <= py <= y1 for px, py in pts):
            continue
        g = rec.get("geometry") or {}
        col = rec.get("true_color") or rec.get("color")
        key = (rec.get("entity_type"), rec.get("layer"), json.dumps(col), block_base(rec.get("block_name")), rec.get("visible_by_default"))
        groups[key] += 1
        rows.append(rec)

for k, n in groups.most_common():
    print("%7d  %-10s | %-22s | color=%-14s | block=%-28s | visible=%s" % (n, k[0], k[1], k[2], k[3], k[4]))
if detail:
    print("--- detail (%d) ---" % len(rows))
    for rec in rows:
        g = rec.get("geometry") or {}
        brief = {k: v for k, v in g.items() if k not in ("points", "rings")}
        if "points" in g:
            brief["n_points"] = len(g["points"])
        print("  %-9s %-10s %-22s vis=%-5s block=%r  %s" % (rec.get("handle"), rec.get("entity_type"), rec.get("layer"), rec.get("visible_by_default"), block_base(rec.get("block_name")), json.dumps(brief, ensure_ascii=False)[:230]))
