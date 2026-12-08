#!/usr/bin/env python3
"""搜索候选逐簇目检: 与管线方框牌重合的候选去掉, 其余按 CLUSTER_M 聚簇, 每簇一格(画出簇的范围, 红框 = 簇内每个候选),
同时把文字清单打印出来(缩略图上的数字看不准, 以清单为准).

用法: python review_clusters.py <tag> <out_prefix> [--cluster 30] [--per-page 20] [--only-new]
  --only-new  只列"新候选"(清单文件里还没登记过的簇; 配合 out/review_<tag>.json 里记下的已看簇)
输出: <out_prefix>_list.json  簇与候选(簇号、每个候选的坐标/分数/读法/图层/可见性)
      <out_prefix>_p<N>.png   拼图
"""

import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
tag, prefix = sys.argv[1:3]
args = sys.argv[3:]
CLUSTER_M = float(args[args.index("--cluster") + 1]) if "--cluster" in args else 30.0
PER_PAGE = int(args[args.index("--per-page") + 1]) if "--per-page" in args else 20
ONLY_NEW = "--only-new" in args
VISIBLE_ONLY = "--visible-only" in args  # 范围定为"全图可见图层": 笔画全在隐藏图层的候选不看不收

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.font_manager import FontProperties  # noqa: E402

import geomcache  # noqa: E402

ROOT = os.environ.get("STOPCMP_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.makedirs(os.path.dirname(os.path.abspath(prefix)), exist_ok=True)  # 拼图和清单所在的目录
os.makedirs("%s/out" % ROOT, exist_ok=True)


def jsonl_of(tag):
    """某个版本标签对应的 dxf2raw 实体文件. 依次找环境变量 STOPCMP_JSONL_<标签原样>、<标签大写>、<标签小写>; 都没有就用 <ROOT>/<标签>/<标签>.jsonl."""
    for name in ("STOPCMP_JSONL_%s" % tag, "STOPCMP_JSONL_%s" % tag.upper(), "STOPCMP_JSONL_%s" % tag.lower()):
        v = os.environ.get(name)
        if v:
            return v
    return os.path.join(ROOT, tag, "%s.jsonl" % tag)


JSONL = jsonl_of(tag)
G = geomcache.load(JSONL, "%s/tool_%s/tools/tuas_cad_markers" % (ROOT, tag))
gs = json.load(open("%s/out/gs_%s.json" % (ROOT, tag)))
stops = json.load(open("%s/out/stops_%s.json" % (ROOT, tag)))
boards = [s for s in stops if s.get("src", "pipeline") == "pipeline"]  # 只拿管线给的品红方框牌去重合
CJK = FontProperties(fname="/System/Library/Fonts/Supplemental/Arial Unicode.ttf", size=7.5)


cands = []
n_hidden = 0
for c in gs["stop_candidates"]:
    d = min(math.hypot(b["x"] - c["cx"], b["y"] - c["cy"]) for b in boards) if boards else 1e9
    if d <= 2.5:  # 与管线方框牌重合的不用再看
        continue
    if VISIBLE_ONLY and not c["any_visible"]:
        n_hidden += 1
        continue
    cands.append(dict(c))
print("笔画全在隐藏图层、按范围不收的候选 %d 个" % n_hidden)
clusters = []  # 单链聚簇: 依次并入 30 m 内已有的簇
for c in sorted(cands, key=lambda c: -c["score"]):
    for cl in clusters:
        if any(math.hypot(o["cx"] - c["cx"], o["cy"] - c["cy"]) <= CLUSTER_M for o in cl["cands"]):
            cl["cands"].append(c)
            break
    else:
        clusters.append({"cands": [c]})
for i, cl in enumerate(clusters, 1):
    cl["id"] = i
    cl["best"] = max(c["score"] for c in cl["cands"])
for cl in clusters:
    cl["cands"].sort(key=lambda c: (c["cy"], c["cx"]))
json.dump(
    [{"id": cl["id"], "best": round(cl["best"], 3), "n": len(cl["cands"]),
      "cands": [{"cx": round(c["cx"], 2), "cy": round(c["cy"], 2), "iou": c["min_iou"], "free": c.get("free"), "free_min": c.get("free_min"),
                 "layers": list(c["layers"]), "visible": c["any_visible"], "read": c["read"]} for c in cl["cands"]]}
     for cl in clusters],
    open("%s_list.json" % prefix, "w"), ensure_ascii=False, indent=1,
)
seen_file = "%s/out/review_%s.json" % (ROOT, tag)
seen = set(json.load(open(seen_file))) if os.path.exists(seen_file) else set()
todo = [cl for cl in clusters if cl["id"] not in seen] if ONLY_NEW else clusters
print("候选 %d 个(去掉与管线方框牌重合的) -> %d 簇; 本次画 %d 簇" % (len(cands), len(clusters), len(todo)))

COLS = 4
CELL = 3.6
pages = [todo[i : i + PER_PAGE] for i in range(0, len(todo), PER_PAGE)]
for pi, page in enumerate(pages, 1):
    rows = (len(page) + COLS - 1) // COLS
    fig, axes = plt.subplots(rows, COLS, figsize=(COLS * CELL, rows * CELL), dpi=110, squeeze=False)
    for ax, cl in zip(axes.ravel(), page):
        cs = cl["cands"]
        pad = 4.0
        x0 = min(c["bbox"][0] for c in cs) - pad
        y0 = min(c["bbox"][1] for c in cs) - pad
        x1 = max(c["bbox"][2] for c in cs) + pad
        y1 = max(c["bbox"][3] for c in cs) + pad
        vis, hid = geomcache.window(G, x0, y0, x1, y1)
        if hid:
            ax.add_collection(LineCollection(hid, colors="#d0d0d0", linewidths=0.35, linestyles="dashed"))
        if vis:
            ax.add_collection(LineCollection(vis, colors="black", linewidths=0.45))
        for k, c in enumerate(cs):
            bx0, by0, bx1, by1 = c["bbox"]
            ax.add_patch(plt.Rectangle((bx0, by0), bx1 - bx0, by1 - by0, fill=False, ec="red", lw=0.9))
            ax.annotate(str(k + 1), ((bx0 + bx1) / 2, by1), fontsize=7, color="red", fontweight="bold", xytext=(0, 2), textcoords="offset points", ha="center")
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        lay = sorted({l for c in cs for l in c["layers"]})
        ax.set_title(
            "簇 %d | %d 个候选 | 最高 %.2f | %s%s\n中心 (%.0f, %.0f) | %s" % (
                cl["id"], len(cs), cl["best"], "可见" if any(c["any_visible"] for c in cs) else "全在隐藏层",
                "" if len(cs) == 1 else "  注意: 可能不止一个", sum(c["cx"] for c in cs) / len(cs), sum(c["cy"] for c in cs) / len(cs),
                ",".join(lay)[:34]),
            fontsize=7.5, fontproperties=CJK,
        )
    for ax in axes.ravel()[len(page):]:
        ax.axis("off")
    fig.tight_layout()
    out = "%s_p%d.png" % (prefix, pi)
    fig.savefig(out, dpi=110)
    print("saved %s" % out)
    for cl in page:
        print("簇 %d (%d 个, 最高 %.2f, %s):" % (cl["id"], len(cl["cands"]), cl["best"], "可见" if any(c["any_visible"] for c in cl["cands"]) else "全在隐藏层"))
        for k, c in enumerate(cl["cands"]):
            print("    %d) (%.2f, %.2f) 约束IoU=%.3f 读法=%s 自由读=%s(%.2f) 层=%s%s" % (
                k + 1, c["cx"], c["cy"], c["min_iou"], c["read"], c.get("free"), c.get("free_min") or 0, ",".join(list(c["layers"])[:3]),
                "" if c["any_visible"] else " [隐藏]"))
