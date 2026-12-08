#!/usr/bin/env python3
"""汇总一版图纸的 STOP 清单: 方框牌(管线 OCR) + 文字(TEXT 实体), 中心统一取 CAD 原图位置.

用法: python build_stops.py <tag>     tag = v15 | v16
读:  out/boards_<tag>.json          管线 label_board 单元 + OCR 读数(../scripts/stop_boards.py 的产物)
     out/scan_<tag>.json            原始 JSONL 里文字含 stop 的实体(../scripts/scan_stop.py 的产物)
     out/text_<tag>.tsv             DXF 里全部 TEXT 实体的两个定位点(../scripts/dxf_text.awk 的产物)
     out/gs_<tag>.json              全图字形搜索(可选, 有则交叉核对)
写:  out/stops_<tag>.json

文字中心: DXF 的 TEXT 有两个点, 组码 10 = 基线左端(p10), 组码 11 = 对齐点(p11, 只在对齐方式非默认时才有).
dxf2raw 的 insert 带对齐标志时给的是 p11, 所以这里一律用 DXF 的 p10:
    中心 = p10 + 阅读方向 x 字宽/2 + 字面上方向 x 字高/2
字宽 = 字高 x 宽度因子 x 各字符前进宽度之和:
    arial.ttf   实测(ezdxf 字体度量) STOP = 3.80355 x 字高; 与图纸里带对齐点的 Arial 文字(含这批 STOP 自己)的 p10->p11 距离
                逐条核对, 误差 0.000
    UNIV.shx    本机无此字体. 图纸里带对齐点的同字体文字只有数字和 AHEAD/STRIPS, 推不出 S/T/O/P 的宽度;
                按该字体数字宽度(2/3 为 28/42, Arial 为 0.7769)的比例 0.858 缩放 Arial 字宽, 精度约 +/-0.1 m
"""

import csv
import json
import math
import os
import sys

ROOT = os.environ.get("STOPCMP_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
os.makedirs(OUT, exist_ok=True)
tag = sys.argv[1]


def jsonl_of(tag):
    """某个版本标签对应的 dxf2raw 实体文件. 依次找环境变量 STOPCMP_JSONL_<标签原样>、<标签大写>、<标签小写>; 都没有就用 <ROOT>/<标签>/<标签>.jsonl."""
    for name in ("STOPCMP_JSONL_%s" % tag, "STOPCMP_JSONL_%s" % tag.upper(), "STOPCMP_JSONL_%s" % tag.lower()):
        v = os.environ.get(name)
        if v:
            return v
    return os.path.join(ROOT, tag, "%s.jsonl" % tag)

ARIAL_STOP_W = 3.80355  # "STOP" 的前进宽度之和 / 字高 (arial.ttf, width factor = 1)
FONT_OF_STYLE = {"Style-STANDARD": "arial.ttf", "Style-G211ML": "UNIV.shx"}
WIDTH_FACTOR = {"arial.ttf": ARIAL_STOP_W, "UNIV.shx": ARIAL_STOP_W * (28 / 42) / 0.7769}
PRECISION = {"arial.ttf": "厘米级(字体宽度与图纸定位点逐条核对)", "UNIV.shx": "约±0.1m(本机无该字体, 字宽按比例估算)"}

boards_src = json.load(open("%s/boards_%s.json" % (OUT, tag)))
scan = json.load(open("%s/scan_%s.json" % (OUT, tag)))

# ---------------------------------------------------------------- 方框牌
stops = []
for r in boards_src:
    if r["text"] != "STOP" or r["family"] != "label_board":
        continue
    stops.append(
        dict(
            kind="方框牌", handle=r["handle"], handles=[r["handle"]], layer=r["layer"], visible=True, x=r["cx"], y=r["cy"],
            w=r["w"], h=r["h"], rot=r["rotation_deg"] or 0, min_iou=r["min_iou"], precision="矩形对角线交点(厘米级)",
            note="框 %.2fx%.2f m, OCR 最差字符 IoU %.2f" % (r["w"], r["h"], r["min_iou"] or 0),
        )
    )

# ---------------------------------------------------------------- 文字
p10 = {}
with open("%s/text_%s.tsv" % (OUT, tag), newline="") as f:
    for row in csv.reader(f, delimiter="\t"):
        if len(row) >= 12:
            p10[row[0]] = (float(row[9]), float(row[10]))

texts = []
for rec in scan["text_entities"]:
    g = rec["geometry"]
    text = str(g.get("text") or "")
    if text.strip().upper() != "STOP" or rec["entity_type"] != "TEXT":
        continue
    h = float(g.get("text_height") or 0)
    wf = float(g.get("text_width_factor") or 1.0)
    rot = float(g.get("text_rotation") or 0.0)
    style = g.get("text_style") or ""
    font = FONT_OF_STYLE.get(style)
    if font is None or h <= 0:
        raise SystemExit("未知的文字样式/字高: %s %s" % (rec["handle"], style))
    W = h * wf * WIDTH_FACTOR[font]
    th = math.radians(rot)
    d = (math.cos(th), math.sin(th))
    u = (-math.sin(th), math.cos(th))
    x0, y0 = p10[rec["handle"]]
    ins = g["insert"]
    ha, va = int(g.get("text_halign") or 0), int(g.get("text_valign") or 0)
    # 用对齐语义从 p10 推 insert(dxf2raw 给的点), 核对与图纸一致
    along = {0: 0.0, 1: W / 2, 2: W, 4: W / 2}.get(ha)
    across = {0: 0.0, 1: 0.0, 2: 0.0, 4: h / 2}.get(ha)
    if across == 0.0:
        across = {0: 0.0, 1: -h / 2, 2: 0.0, 3: h}.get(va, 0.0)
    pred = (x0 + d[0] * along + u[0] * across, y0 + d[1] * along + u[1] * across)
    gap = math.hypot(pred[0] - ins[0], pred[1] - ins[1])
    cx, cy = x0 + d[0] * W / 2 + u[0] * h / 2, y0 + d[1] * W / 2 + u[1] * h / 2
    texts.append(
        dict(
            handle=rec["handle"], handles=[rec["handle"]], layer=rec["layer"], visible=bool(rec.get("visible_by_default", True)),
            x=cx, y=cy, w=W, h=h, rot=rot, font=font, align=(ha, va), p10=(x0, y0), insert_gap=gap, precision=PRECISION[font],
            note="文字 字高 %.2f m, 宽度因子 %.2f, 朝向 %.1f°, 对齐(%d,%d), 样式 %s" % (h, wf, rot, ha, va, style),
        )
    )
worst = max(t["insert_gap"] for t in texts)
print("[%s] 文字 STOP %d 条: 由 p10 + 对齐语义推出的点与 dxf2raw 的 insert 最大相差 %.4f m" % (tag, len(texts), worst))

# 同一处的重复绘制(两个图层各画一遍)算一个物理元素
texts.sort(key=lambda t: (t["y"], t["x"]))
used = [False] * len(texts)
for i, t in enumerate(texts):
    if used[i]:
        continue
    grp = [t] + [s for j, s in enumerate(texts) if j > i and not used[j] and math.hypot(s["x"] - t["x"], s["y"] - t["y"]) <= 0.5]
    for s in grp[1:]:
        used[texts.index(s)] = True
    base = dict(grp[0])
    base["handles"] = sorted({s["handle"] for s in grp})
    base["layer"] = " / ".join(sorted({s["layer"] for s in grp}))
    base["visible"] = any(s["visible"] for s in grp)
    base["x"] = sum(s["x"] for s in grp) / len(grp)
    base["y"] = sum(s["y"] for s in grp) / len(grp)
    if len(grp) > 1:
        base["note"] += "; 两个图层在同一处各画一遍(%s), 按 1 个计" % ",".join(base["handles"])
    base["kind"] = "文字"
    stops.append(base)

# ---------------------------------------------------------------- 搜索到的笔画 STOP(白名单: 只收目检确认过的簇)
gs_path = "%s/gs_%s.json" % (OUT, tag)
acc_path = "%s/accept_%s.json" % (OUT, tag)
if os.path.exists(gs_path) and os.path.exists(acc_path):
    gs = json.load(open(gs_path))
    acc = json.load(open(acc_path))
    review = {cl["id"]: cl for cl in json.load(open(acc["list"]))}
    drop = {tuple(v) for v in acc.get("drop", [])}
    pipeline_boards = [s for s in stops if s["kind"] == "方框牌"]  # 此阶段方框牌全部来自管线
    by_key = {(round(c["cx"], 2), round(c["cy"], 2)): c for c in gs["stop_candidates"]}
    accepted_keys = set()
    for cid in acc["clusters"]:
        for k, rc in enumerate(review[cid]["cands"], 1):
            if (cid, k) in drop:
                continue
            c = by_key.get((rc["cx"], rc["cy"]))
            if c is None:
                raise SystemExit("清单里的候选在搜索结果中找不到: 簇 %d 第 %d 个" % (cid, k))
            accepted_keys.add((rc["cx"], rc["cy"]))
            if min(math.hypot(b["x"] - c["cx"], b["y"] - c["cy"]) for b in pipeline_boards) <= 2.5:
                continue  # 就是管线已经给出的那块品红方框牌
            frame = c.get("frame_bbox")
            if frame:  # 有外框: 按用户规则取矩形对角线交点
                x, y, w, h = (frame[0] + frame[2]) / 2, (frame[1] + frame[3]) / 2, frame[2] - frame[0], frame[3] - frame[1]
                kind, how = "方框牌", "外框矩形对角线交点(厘米级)"
            else:  # 没有外框: 取字样包围盒中心
                x, y, w, h = c["cx"], c["cy"], c["bbox"][2] - c["bbox"][0], c["bbox"][3] - c["bbox"][1]
                kind, how = "无框字样", "字样包围盒中心(厘米级)"
            read = "约束读法最差字符 IoU %.2f" % c["min_iou"] if c["min_iou"] >= 0.3 else "自由读法"
            stops.append(
                dict(
                    kind=kind, src="search", handle=(c["handles"] or [""])[0], handles=c["handles"][:4], layer=" / ".join(sorted(c["layers"])),
                    visible=bool(c["any_visible"]), x=x, y=y, w=w, h=h, rot=c["rot"], precision=how,
                    note="全图字形搜索(%s, %s朝向)%s" % (read, c["rot"], "" if c["any_visible"] else "; 笔画全在隐藏图层"),
                )
            )
    for ex in acc.get("extra", []):  # 搜索漏掉、目检后从 CAD 实体手工补录的
        stops.append(
            dict(
                kind=ex.get("kind", "方框牌"), src="search", handle=ex["handle"], handles=ex["handles"], layer=ex["layer"],
                visible=ex["visible"], x=ex["x"], y=ex["y"], w=ex["w"], h=ex["h"], rot=ex.get("rot", 0),
                precision=ex.get("precision", "外框矩形对角线交点(厘米级)"), note=ex["note"],
            )
        )
    outside = [c for c in gs["stop_candidates"] if (round(c["cx"], 2), round(c["cy"], 2)) not in accepted_keys
               and min(math.hypot(b["x"] - c["cx"], b["y"] - c["cy"]) for b in pipeline_boards) > 2.5]
    print("[%s] 搜索候选 %d 个: 目检接受 %d 个, 落在管线方框牌上 %d 个, 其余(隐藏图层或目检否掉) %d 个" % (
        tag, len(gs["stop_candidates"]), len(accepted_keys), len(gs["stop_candidates"]) - len(accepted_keys) - len(outside), len(outside)))

for s in stops:
    s.setdefault("src", "text" if s["kind"] == "文字" else "pipeline")
# 范围(用户 2026-11-24 定): 全图可见图层. 笔画/文字全在冻结、关闭图层上的不进清单, 只报个数
hidden = [s for s in stops if not s["visible"]]
stops = [s for s in stops if s["visible"]]
print("[%s] 在隐藏图层上、不进清单的 %d 个 (%s)" % (tag, len(hidden), {k: sum(1 for s in hidden if s["src"] == k) for k in ("pipeline", "search", "text")}))
stops.sort(key=lambda s: (round(s["y"], 2), round(s["x"], 2)))  # 先 Y 后 X; 取到厘米再排, 免得 y 相同的两个序号随机
for i, s in enumerate(stops, 1):
    s["index"] = i
    s["x"], s["y"] = round(s["x"], 3), round(s["y"], 3)

kinds = {k: sum(1 for s in stops if s["kind"] == k) for k in ("方框牌", "文字", "无框字样")}
mind = min(math.hypot(a["x"] - b["x"], a["y"] - b["y"]) for i, a in enumerate(stops) for b in stops[i + 1 :])
print("[%s] 清单(可见图层)共 %d 个: %s; 来源 %s; 最近两个相距 %.2f m" % (
    tag, len(stops), kinds, {k: sum(1 for s in stops if s["src"] == k) for k in ("pipeline", "search", "text")}, mind))
json.dump(stops, open("%s/stops_%s.json" % (OUT, tag), "w"), ensure_ascii=False, indent=1)
json.dump(hidden, open("%s/hidden_%s.json" % (OUT, tag), "w"), ensure_ascii=False, indent=1)  # 隐藏图层上的, 比对时判断"是不是只是挪进了隐藏图层"要用
