#!/usr/bin/env python3
"""把 dxf2raw 实体 JSONL 里一个矩形窗口内的图画成 PNG(目检用).

几何用管线的 record_to_primitives 解析(OCS 等与管线一致); 隐藏图层的实体画成浅色虚线.
--marks 参数画叠加标记: JSON 文件, 格式 [{"x":..,"y":..,"label":"..","box":[x0,y0,x1,y1](可选),"color":"r"(可选)}]

用法: python render_window.py <tool_dir> <jsonl> <x0> <y0> <x1> <y1> <out.png> [--ppm 12] [--hidden] [--marks m.json] [--max 300000]
"""

import json
import sys

tool_dir, jsonl_path = sys.argv[1], sys.argv[2]
x0, y0, x1, y1 = map(float, sys.argv[3:7])
out_png = sys.argv[7]
args = sys.argv[8:]
opts = {"ppm": 12.0, "hidden": False, "marks": None, "max": 300000, "title": ""}


def opt(name, default, cast):
    if name in args:
        return cast(args[args.index(name) + 1])
    return default


opts["ppm"] = opt("--ppm", 12.0, float)
opts["hidden"] = "--hidden" in args
opts["marks"] = opt("--marks", None, str)
opts["max"] = opt("--max", 300000, int)
opts["title"] = opt("--title", "", str)

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402

import os  # noqa: E402
import pickle  # noqa: E402

sys.path.insert(0, tool_dir)
from cad_extract.primitives import record_to_primitives  # noqa: E402
from cad_extract.source import iter_records  # noqa: E402

W = int((x1 - x0) * opts["ppm"])
H = int((y1 - y0) * opts["ppm"])
W, H = min(W, 6000), min(H, 6000)

GEOM_TYPES = ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE", "HATCH", "SOLID", "TRACE", "3DFACE")


def load_geom():
    """全图几何缓存(每个 JSONL 解析一次): coords/offs/vis/texts."""
    cache = jsonl_path + ".geomcache.pkl"
    if os.path.exists(cache):
        with open(cache, "rb") as f:
            return pickle.load(f)
    parts, lens, vis = [], [0], []
    texts = []
    for seq, rec in iter_records(jsonl_path):  # 产出 (记录序号, 记录字典)
        et = rec.get("entity_type")
        g = rec.get("geometry") or {}
        v = bool(rec.get("visible_by_default", True))
        if et in ("TEXT", "MTEXT"):
            ins = g.get("insert")
            if ins:
                texts.append((ins[0], ins[1], str(g.get("text")), v))
            continue
        if et not in GEOM_TYPES:
            continue
        arrs = []
        for p in record_to_primitives(rec, seq):
            if p.kind == "text" or len(p.points) < 2:
                continue
            arrs.append(np.asarray(p.points, dtype=float)[:, :2])
        if not arrs:
            continue
        for a in arrs:
            parts.append(a)
            lens.append(lens[-1] + len(a))
            vis.append(v)
    z = dict(coords=np.concatenate(parts), offs=np.asarray(lens, dtype=np.int64), vis=np.asarray(vis, dtype=bool), texts=texts)
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    with open(cache, "wb") as f:
        pickle.dump(z, f, protocol=4)
    return z


G = load_geom()
coords, offs, gvis = G["coords"], G["offs"], G["vis"]
px0 = np.minimum.reduceat(coords[:, 0], offs[:-1])
px1 = np.maximum.reduceat(coords[:, 0], offs[:-1])
py0 = np.minimum.reduceat(coords[:, 1], offs[:-1])
py1 = np.maximum.reduceat(coords[:, 1], offs[:-1])
sel = np.flatnonzero((px1 >= x0) & (px0 <= x1) & (py1 >= y0) & (py0 <= y1))
vis_lines = [coords[offs[i] : offs[i + 1]] for i in sel if gvis[i]]
hid_lines = [] if not opts["hidden"] else [coords[offs[i] : offs[i + 1]] for i in sel if not gvis[i]]
texts = [(tx, ty, s, v) for tx, ty, s, v in G["texts"] if x0 <= tx <= x1 and y0 <= ty <= y1]
n = len(sel)

fig = plt.figure(figsize=(W / 100, H / 100), dpi=100)
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(x0, x1)
ax.set_ylim(y0, y1)
ax.set_aspect("equal")
ax.axis("off")
if hid_lines:
    ax.add_collection(LineCollection(hid_lines, colors="#bbbbbb", linewidths=0.4, linestyles="dashed"))
if vis_lines:
    ax.add_collection(LineCollection(vis_lines, colors="black", linewidths=0.5))
for tx, ty, s, v in texts:
    ax.plot(tx, ty, "o", ms=2.5, color="green" if v else "orange")
    ax.annotate(s, (tx, ty), fontsize=5, color="green" if v else "#b35900", xytext=(2, 2), textcoords="offset points")
if opts["marks"]:
    for m in json.load(open(opts["marks"])):
        col = m.get("color", "red")
        if m.get("box"):
            bx0, by0, bx1, by1 = m["box"]
            ax.add_patch(plt.Rectangle((bx0, by0), bx1 - bx0, by1 - by0, fill=False, ec=col, lw=1.2))
        ax.plot(m["x"], m["y"], "+", ms=9, mew=1.5, color=col)
        if m.get("label"):
            ax.annotate(m["label"], (m["x"], m["y"]), fontsize=6, color=col, xytext=(3, 3), textcoords="offset points")
if opts["title"]:
    ax.text(0.005, 0.995, opts["title"], transform=ax.transAxes, fontsize=7, va="top", bbox=dict(fc="white", ec="none", alpha=0.8, pad=1))
ax.set_xticks(np.arange(np.ceil(x0), x1 + 0.001, max(1, round((x1 - x0) / 10))))
ax.set_yticks(np.arange(np.ceil(y0), y1 + 0.001, max(1, round((y1 - y0) / 10))))
ax.tick_params(labelsize=5, length=2)
ax.xaxis.tick_top()
os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
fig.savefig(out_png, dpi=100)
print("saved %s  %dx%d px, 可见线 %d, 隐藏线 %d, 文字 %d" % (out_png, W, H, len(vis_lines), len(hid_lines), len(texts)))
