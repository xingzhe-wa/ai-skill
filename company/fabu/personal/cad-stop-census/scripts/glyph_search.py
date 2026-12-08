#!/usr/bin/env python3
"""全图 STOP 字形搜索(不限图层 / 颜色 / 图层可见性 / 有无外框). 两张网并用:

网 A 无框字形: 跨度 <= MAX_EXT 的小基元按 GAP(与管线同一个 1.5 cm)近邻聚成块(多环填充 HATCH 每个环单独算一个基元,
  否则一个实心词只留下面积最大的那个字母) -> 只留尺寸像单个字符的块 -> 管线的 _cluster_features + group_chars 得到字符轮廓
  -> 32x32 墨迹掩码对 S/T/O/P 模板的 8 个朝向/镜像变体取 IoU -> 留下与任一字母 IoU >= KEEP_IOU 的字符
  -> 每个留下的字符都当种子取邻域, 先 merge_nested 合并双线字体的内外轮廓, 用管线的 merge_stacked/_read_order 排行,
  行内每个连续 4 字符用管线的 match_line 按 "STOP" 形状读, 记下 4 个位置各自的 IoU.
网 B 有框板: 任意层的轴对齐线段拼矩形(1.0-4 m x 0.1-4 m), 框内 >= 15 段笔画 -> 与正式管线相同的
  _cluster_features + load_units 结构 + recognise_units.

注意: 管线的 tidy_token 会把与 STOP 差 <= 2 个字符的词纠成 STOP, 所以"读到 STOP"本身不是证据, 结果一律要目检;
这里把各字符 IoU 一并存下, 低分候选也输出.

用法: python glyph_search.py <tool_dir> <jsonl> <out_json>
环境: STOP_BBOX=x0,y0,x1,y1 只搜一个窗口(调试用); STOP_NET=A|B|AB(默认 AB); STOP_CACHE 版本号(缓存文件名用)
"""

import json
import math
import os
import pickle
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from shapely import LineString
from shapely.geometry import box
from shapely.ops import unary_union
from shapely.strtree import STRtree

tool_dir, jsonl_path, out_json = sys.argv[1:4]
if len(sys.argv) < 4 or not jsonl_path or not os.path.isfile(jsonl_path) or not os.path.isdir(tool_dir):
    sys.exit("用法: glyph_search.py <tool_dir> <jsonl> <out_json>\n参数有问题: tool_dir=%r jsonl=%r (路径变量没设时展开成空串)" % (tool_dir, jsonl_path))
Path(out_json).parent.mkdir(parents=True, exist_ok=True)  # 结果文件和各种缓存(<out_json>.xxx)都写在这个目录里, 先建好
NET = os.environ.get("STOP_NET", "AB")
CACHE_VER = os.environ.get("STOP_CACHE", "v2")
MIN_IOU = float(os.environ.get("STOP_MIN_IOU", "0.5"))
KEEP_IOU = float(os.environ.get("STOP_KEEP_IOU", "0.42"))
LOW_IOU = 0.3  # 低于 MIN_IOU 但不低于这个的候选也输出(目检用)
FREE_MIN_IOU = float(os.environ.get("STOP_FREE_MIN_IOU", "0.35"))  # 自由读法的最差字符 IoU 门槛
KEPT_VER = os.environ.get("STOP_KEPT_VER", "v3")  # 字符缓存版本(判据变了就换)
MAX_CLUSTER_PRIMS = 400  # 一块字符最多多少个独立基元(实心环是一整个基元, 不受此限)
MAX_CLUSTER_SEGS = 4000  # 一块字符最多多少段(环的顶点数 + 独立线段数)
BBOX = None
if os.environ.get("STOP_BBOX"):  # 只搜一个窗口(调试用). 缓存文件名带上网格范围, 否则换个窗口会命中上一个窗口的缓存
    BBOX = tuple(float(v) for v in os.environ["STOP_BBOX"].split(","))
    out_json = out_json.replace(".json", "_win_%g_%g_%g_%g.json" % BBOX)
DEBUG = tuple(float(v) for v in os.environ["STOP_DEBUG_BBOX"].split(",")) if os.environ.get("STOP_DEBUG_BBOX") else None  # 调试: 打印落在该窗口的块

sys.path.insert(0, tool_dir)
os.environ["TUAS_CAD_JSONL"] = jsonl_path
from cad_extract import glyph_boxes, glyph_ocr  # noqa: E402
from cad_extract.primitives import record_to_primitives, resolve_rgb  # noqa: E402
from cad_extract.source import iter_records  # noqa: E402

MAX_EXT = 3.0  # 小基元的轴向跨度上限(米)
GAP = glyph_ocr.CHAR_GAP_M
FRAME_MAX = 4.2  # 外框边长上限(米)
SMALL_TYPES = {"ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE", "SOLID", "TRACE", "3DFACE"}
T0 = time.time()


def log(msg):
    print("[%6.0fs] %s" % (time.time() - T0, msg), flush=True)


class P:
    """与管线 Primitive 同字段的轻量对象(_cluster_features / find_rect_boxes 只用到这几项)."""

    __slots__ = ("handle", "layer", "kind", "points", "params", "parent_handle")

    def __init__(self, handle, layer, kind, points, rgb):
        self.handle, self.layer, self.kind, self.points = handle, layer, kind, points
        self.params = {"rgb": rgb}
        self.parent_handle = None


def components(n, a, b):
    """连通分量(标签最小值传播), 返回每个点的分量号."""
    lab = np.arange(n, dtype=np.int64)
    it = 0
    while len(a):
        nodes = np.concatenate([lab[a], lab[b]])
        vals = np.minimum(lab[a], lab[b])
        vals = np.concatenate([vals, vals])
        order = np.lexsort((vals, nodes))
        nodes, vals = nodes[order], vals[order]
        starts = np.r_[0, np.flatnonzero(nodes[1:] != nodes[:-1]) + 1]
        nd = nodes[starts]
        lab[nd] = np.minimum(lab[nd], np.minimum.reduceat(vals, starts))
        lab = lab[lab]
        lab = lab[lab]
        key = np.unique(np.minimum(lab[a], lab[b]) * n + np.maximum(lab[a], lab[b]))
        a, b = key // n, key % n
        keep = a != b
        a, b = a[keep], b[keep]
        it += 1
    log("连通分量: %d 个, %d 轮" % (len(np.unique(lab)), it))
    return lab


def rgb_of(i):
    return ((i >> 16) & 255, (i >> 8) & 255, i & 255)


# ------------------------------------------------------------------ 1) 读入 + 聚类
def stage1(cache):
    if os.path.exists(cache):
        log("聚类缓存命中 %s" % cache)
        return np.load(cache, allow_pickle=True)

    def in_win(mn, mx):
        return BBOX is None or (BBOX[0] <= mn[0] and mx[0] <= BBOX[2] and BBOX[1] <= mn[1] and mx[1] <= BBOX[3])

    parts, lens, kinds, handles, layers, rgbs, vis = [], [0], [], [], [], [], []
    fsegs, fhan, flay, frgb = [], [], [], []
    layer_code, layer_name = {}, []
    n_rec = 0
    for seq, rec in iter_records(jsonl_path):  # 产出 (记录序号, 记录字典)
        et = rec.get("entity_type")
        if et != "LINE" and et != "HATCH" and et not in SMALL_TYPES:
            continue
        n_rec += 1
        g = rec.get("geometry") or {}
        h = str(rec.get("handle") or "")
        lc = layer_code.get(rec["layer"])
        if lc is None:
            lc = layer_code[rec["layer"]] = len(layer_name)
            layer_name.append(rec["layer"])
        rgb = resolve_rgb(rec.get("color"), rec.get("true_color")) or (255, 255, 255)
        rgbi = (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]
        v = bool(rec.get("visible_by_default", True))
        if et == "LINE":
            pts = g.get("points") or []
            if len(pts) != 2:
                continue
            x0, y0, x1, y1 = pts[0][0], pts[0][1], pts[1][0], pts[1][1]
            dx, dy = abs(x1 - x0), abs(y1 - y0)
            if (dx < 0.01 and 0.1 <= dy <= FRAME_MAX) or (dy < 0.01 and 0.1 <= dx <= FRAME_MAX):
                fsegs.append((x0, y0, x1, y1))
                fhan.append(h)
                flay.append(lc)
                frgb.append(rgbi)
            if max(dx, dy) > MAX_EXT or not in_win((min(x0, x1), min(y0, y1)), (max(x0, x1), max(y0, y1))):
                continue
            arrs, kd = [np.array([[x0, y0], [x1, y1]], dtype=np.float64)], ["segment"]
        elif et == "HATCH":
            arrs, kd = [], []
            for ring in g.get("rings") or []:  # 每个环单独一个基元: 实心词的各个字母是互不相连的环
                a = np.asarray(ring, dtype=np.float64)[:, :2]
                if len(a) < 3:
                    continue
                if not np.allclose(a[0], a[-1]):
                    a = np.vstack([a, a[:1]])
                mn, mx = a.min(0), a.max(0)
                if (mx - mn).max() > MAX_EXT or not in_win(mn, mx):
                    continue
                arrs.append(a)
                kd.append("ring")
        else:
            arrs, kd = [], []
            for p in record_to_primitives(rec, seq):
                if p.kind == "text" or len(p.points) < 2:
                    continue
                arr = np.asarray(p.points, dtype=np.float64)[:, :2]
                mn, mx = arr.min(0), arr.max(0)
                if (mx - mn).max() > MAX_EXT or not in_win(mn, mx):
                    continue
                arrs.append(arr)
                kd.append(p.kind)
        for arr, k in zip(arrs, kd):
            parts.append(arr)
            lens.append(lens[-1] + len(arr))
            kinds.append(k)
            handles.append(h)
            layers.append(lc)
            rgbs.append(rgbi)
            vis.append(v)
    log("读入 %d 条线/面记录, 小基元 %d 个, 外框候选线段 %d 条" % (n_rec, len(parts), len(fsegs)))

    coords = np.concatenate(parts)
    del parts
    offs = np.asarray(lens, dtype=np.int64)
    n = len(offs) - 1
    geoms = [LineString(coords[offs[i] : offs[i + 1]]) for i in range(n)]
    tree = STRtree(geoms)
    pairs = tree.query(geoms, predicate="dwithin", distance=GAP)
    del geoms, tree
    log("小基元 %d 个, 近邻对 %d" % (n, pairs.shape[1]))
    lab = components(n, pairs[0], pairs[1])
    del pairs
    z = dict(
        coords=coords, offs=offs, lab=lab, kinds=np.array(kinds), handles=np.array(handles), layers=np.array(layers, dtype=np.int32),
        rgbs=np.array(rgbs, dtype=np.int64), vis=np.array(vis, dtype=bool), layer_name=np.array(layer_name),
        fsegs=np.array(fsegs, dtype=np.float64).reshape(-1, 4), fhan=np.array(fhan), flay=np.array(flay, dtype=np.int32),
        frgb=np.array(frgb, dtype=np.int64), n_rec=n_rec,
    )
    np.savez(cache, **z)
    log("聚类缓存已写 %s" % cache)
    return z


def poly_of(g):
    """字符轮廓只留多边形部分(裁切会产生带退化碎线的几何集合, 管线的 char_mask 处理不了). 空 -> None."""
    if g is None or g.is_empty:
        return None
    if g.geom_type == "Polygon":
        return g
    parts = [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon" and not p.is_empty]
    if not parts:
        return None
    return unary_union(parts)


# ------------------------------------------------------------------ 2) 网 A: 无框字形
def run_net_a(z, templates):
    """返回 (候选列表, 保留字符数). 每个候选是一行里连续 4 个字符被读成 STOP:
    约束读法  = 4 个位置分别只跟 S/T/O/P 的模板比, 最差字符 IoU >= LOW_IOU; 对字体敏感, 换一种字的 STOP 只有 0.44–0.48;
    自由读法  = 每个字符在全部模板里取最佳, 4 个最佳字符连起来正好是 STOP 且最差 IoU >= FREE_MIN_IOU; 不看绝对分数, 对字体不敏感."""
    coords, offs, lab, kinds = z["coords"], z["offs"], z["lab"], z["kinds"]
    handles, layers, rgbs, vis, lname = z["handles"], z["layers"], z["rgbs"], z["vis"], z["layer_name"]
    nseg = np.diff(offs) - 1  # 每个基元的线段数(2 点线段 = 1, 闭合环 = 顶点数)
    n = len(lab)
    order = np.argsort(lab, kind="stable")
    lab_s = lab[order]
    cstart = np.r_[0, np.flatnonzero(lab_s[1:] != lab_s[:-1]) + 1]
    px0 = np.minimum.reduceat(coords[:, 0], offs[:-1])
    px1 = np.maximum.reduceat(coords[:, 0], offs[:-1])
    py0 = np.minimum.reduceat(coords[:, 1], offs[:-1])
    py1 = np.maximum.reduceat(coords[:, 1], offs[:-1])
    cx0 = np.minimum.reduceat(px0[order], cstart)
    cx1 = np.maximum.reduceat(px1[order], cstart)
    cy0 = np.minimum.reduceat(py0[order], cstart)
    cy1 = np.maximum.reduceat(py1[order], cstart)
    ends = np.r_[cstart[1:], n]  # 每块的结束下标(不含), 与 cstart 等长
    cnt = ends - cstart
    cum = np.cumsum(nseg[order])
    wt = cum[ends - 1] - np.where(cstart > 0, cum[np.maximum(cstart - 1, 0)], 0)  # 每块的线段总数
    w, h = cx1 - cx0, cy1 - cy0
    lo, sh = np.maximum(w, h), np.minimum(w, h)
    ok = (wt >= 6) & (wt <= MAX_CLUSTER_SEGS) & (cnt <= MAX_CLUSTER_PRIMS) & (lo >= 0.2) & (sh >= 0.06) & (lo <= 3.2 * np.maximum(sh, 1e-6))
    cand = np.flatnonzero(ok)
    log("网A: 块总数 %d, 尺寸像单个字符且 >= 6 段的 %d 块" % (len(cstart), len(cand)))

    Tall = np.stack([t["mask"].ravel() for t in templates]).astype(np.int32)  # 全部模板
    Tallsum = Tall.sum(1)
    stop_idx = [i for i, t in enumerate(templates) if t["char"] in ("S", "T", "P", "O", "0")]
    var_list = glyph_ocr.VARIANTS
    var_index = {v: i for i, v in enumerate(var_list)}
    rows_i = np.arange(len(var_list))
    log("网A: 模板 %d 个, 其中 S/T/O/P/0 的 %d 个" % (len(templates), len(stop_idx)))

    def match_all(g):
        """字符轮廓 -> (各朝向掩码, 各朝向在 S/T/O/P 模板上的最佳 IoU, 各朝向在全部模板上的最佳 (字符, IoU))."""
        mask = glyph_ocr.char_mask(g)
        vm = [glyph_ocr.variant(mask, v[0], v[1]) for v in var_list]
        V = np.stack([m.ravel() for m in vm]).astype(np.int32)
        inter = V @ Tall.T
        iou = inter / np.maximum(V.sum(1)[:, None] + Tallsum[None, :] - inter, 1)
        bi = iou.argmax(1)
        best = iou[rows_i, bi]
        return {v: m for v, m in zip(var_list, vm)}, iou[:, stop_idx].max(1), [(templates[j]["char"], float(x)) for j, x in zip(bi, best)]

    def prep(c):
        """合并后的轮廓没有掩码: 补上; 顺带算自由读法要用的各朝向最佳字符."""
        if "variants" not in c:
            c["variants"], _, c["free"] = match_all(c["geom"])
        return c

    kept_cache = out_json + ".kept.%s.pkl" % KEPT_VER
    kept, n_chars, n_err, n_rel = [], 0, 0, 0
    t_a = time.time()
    if os.path.exists(kept_cache) and DEBUG is None:
        with open(kept_cache, "rb") as f:
            kept = pickle.load(f)
        n_bad = sum(1 for k in kept if not all(math.isfinite(v) for v in k["bounds"]))
        kept = [k for k in kept if all(math.isfinite(v) for v in k["bounds"])]  # 空几何的 bounds 是 nan, 后面的缓冲运算会报错
        n_chars = n_kept_all = len(kept)
        log("网A: 字符缓存命中 %s (%d 个, 剔除空几何 %d 个)" % (kept_cache, len(kept), n_bad))
    else:
        for ci in cand:
            idx = order[cstart[ci] : ends[ci]]
            x0, y0, x1, y1 = float(cx0[ci]), float(cy0[ci]), float(cx1[ci]), float(cy1[ci])
            L = max(x1 - x0, y1 - y0)
            if DEBUG is not None and x1 >= DEBUG[0] and x0 <= DEBUG[2] and y1 >= DEBUG[1] and y0 <= DEBUG[3]:
                print(
                    "DBG 块 %d: cnt=%d wt=%d 尺寸=%.2fx%.2f 通过=%s kinds=%s layers=%s handles=%s"
                    % (ci, cnt[ci], wt[ci], w[ci], h[ci], bool(ok[ci]), dict(Counter(str(kinds[i]) for i in idx)),
                       dict(Counter(str(lname[layers[i]]) for i in idx)), sorted({str(handles[i]) for i in idx})[:5]),
                    flush=True,
                )
            prims = []
            for i in idx:
                a, b = offs[i], offs[i + 1]
                prims.append(P(str(handles[i]), str(lname[layers[i]]), str(kinds[i]), coords[a:b].tolist(), rgb_of(int(rgbs[i]))))
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            try:
                feats = glyph_boxes._cluster_features(prims, "label_board", "c%d" % ci, {"bbox": [x0, y0, x1, y1]}, max_features=400)
                chars = glyph_ocr.group_chars(feats, bbox=(cx - 3 * L, cy - 3 * L, cx + 3 * L, cy + 3 * L))
            except Exception:
                n_err += 1
                continue
            layers_c = dict(Counter(str(lname[layers[i]]) for i in idx))
            hs = sorted({str(handles[i]) for i in idx})
            all_vis, any_vis = bool(np.all(vis[idx])), bool(np.any(vis[idx]))
            for c in chars:
                g = poly_of(c["geom"])
                if g is None:
                    continue
                b = g.bounds
                if not all(math.isfinite(v) for v in b):
                    continue
                n_chars += 1
                try:
                    vm, sbest, free = match_all(g)
                except Exception:
                    n_err += 1
                    continue
                vi = int(sbest.argmax())
                best = float(sbest[vi])
                # 留下: 跟 S/T/O/P 像(绝对阈值), 或者某个朝向下 S/T/O/P 就是这个块近乎最好的解释(相对阈值, 换字体时分数整体偏低也能留下)
                relative = [sb >= 0.85 * max(f[1], 1e-6) and f[1] >= 0.5 for sb, f in zip(sbest, free)]
                if best < KEEP_IOU and not any(relative):
                    continue
                n_rel += int(best < KEEP_IOU)
                kept.append(
                    dict(
                        bounds=[float(v) for v in b], cx=float((b[0] + b[2]) / 2), cy=float((b[1] + b[3]) / 2),
                        w=float(b[2] - b[0]), h=float(b[3] - b[1]), geom=g, best_char=templates[stop_idx[int(sbest[vi].argmax())]]["char"],
                        best_rot=int(var_list[vi][0]), best_mirror=bool(var_list[vi][1]), best_iou=round(best, 3), cluster=int(ci),
                        n_prims=int(cnt[ci]), layers=layers_c, all_visible=all_vis, any_visible=any_vis, handles=hs[:6], variants=vm, free=free,
                    )
                )
        if DEBUG is None:
            with open(kept_cache, "wb") as f:
                pickle.dump(kept, f, protocol=4)
        log("网A: 处理 %d 块得 %d 个字符, 留下 %d 个(其中按相对阈值留下的 %d 个), 几何异常 %d 块 (%.0fs)" % (
            len(cand), n_chars, len(kept), n_rel, n_err, time.time() - t_a))

    def plausible(cs, rot):
        """剪枝: STOP 的四个字母等高、相邻中心距在 0.5–2.2 倍字高之间; 混进别的牌/大小的四连不算, 省掉九成以上的模板匹配."""
        hs = [c["w"] if rot in (90, 270) else c["h"] for c in cs]
        if max(hs) > 1.6 * min(hs):
            return False
        h = sorted(hs)[1]
        pts = [((c["bounds"][0] + c["bounds"][2]) / 2, (c["bounds"][1] + c["bounds"][3]) / 2) for c in cs]
        return all(0.5 * h <= math.hypot(b[0] - a[0], b[1] - a[1]) <= 2.2 * h for a, b in zip(pts, pts[1:]))

    found = []
    n_seed_err = 0
    if kept:
        tree = STRtree([box(k["cx"] - k["w"], k["cy"] - k["h"], k["cx"] + k["w"], k["cy"] + k["h"]) for k in kept])
        t_s = time.time()
        for i, s in enumerate(kept):  # 每个留下的字符都当一次种子
            R = 4.0 * max(s["w"], s["h"])
            nb = sorted(int(j) for j in tree.query(box(s["cx"] - R, s["cy"] - R, s["cx"] + R, s["cy"] + R), predicate="intersects"))
            if len(nb) < 4:
                continue
            src = [kept[j] for j in nb]
            try:
                chars = [prep(c) for c in glyph_ocr.merge_nested([dict(k) for k in src])]
                for orient in var_list:
                    merged = [prep(c) for c in glyph_ocr.merge_stacked([dict(c) for c in chars], orient[0])]
                    vi = var_index[orient]
                    for row in glyph_ocr._read_order(merged, orient):
                        if len(row) > 12:
                            continue
                        for st in range(len(row) - 3):  # 行内每个连续 4 字符
                            cs = [merged[q] for q in row[st : st + 4]]
                            if not plausible(cs, orient[0]):
                                continue
                            text, ious = glyph_ocr.match_line(cs, templates, orient, ("STOP",))
                            fchars = [("O" if c["free"][vi][0] == "0" else c["free"][vi][0]) for c in cs]  # 字母 O 与数字 0 同形
                            fious = [c["free"][vi][1] for c in cs]
                            ok_c = text == "STOP" and min(ious) >= LOW_IOU
                            ok_f = "".join(fchars) == "STOP" and min(fious) >= FREE_MIN_IOU
                            if not (ok_c or ok_f):
                                continue
                            bs = [c["bounds"] for c in cs]
                            bx0, by0 = min(v[0] for v in bs), min(v[1] for v in bs)
                            bx1, by1 = max(v[2] for v in bs), max(v[3] for v in bs)
                            lay, clus, own = Counter(), set(), []
                            for b in bs:
                                for k in src:
                                    kb = k["bounds"]
                                    if b[0] - 1e-6 <= kb[0] and kb[2] <= b[2] + 1e-6 and b[1] - 1e-6 <= kb[1] and kb[3] <= b[3] + 1e-6:
                                        clus.add(k["cluster"])
                                        lay.update(k["layers"])
                                        if k["cluster"] not in [o["cluster"] for o in own]:
                                            own.append(k)
                            found.append(
                                dict(
                                    net="A-unframed", cx=(bx0 + bx1) / 2, cy=(by0 + by1) / 2, bbox=[bx0, by0, bx1, by1], rot=int(orient[0]),
                                    mirror=bool(orient[1]), ious=[round(float(v), 3) for v in ious],
                                    min_iou=round(float(min(ious)) if ok_c else 0.0, 3), free="".join(fchars),
                                    free_ious=[round(float(v), 3) for v in fious], free_min=round(float(min(fious)), 3),
                                    read="both" if (ok_c and ok_f) else ("constrained" if ok_c else "free"),
                                    char_bounds=[[round(v, 3) for v in b] for b in bs], clusters=sorted(clus),
                                    n_prims=int(sum(k["n_prims"] for k in own)), layers=dict(lay),
                                    all_visible=bool(all(k["all_visible"] for k in own)), any_visible=bool(any(k["any_visible"] for k in own)),
                                    handles=sorted({hh for k in own for hh in k["handles"]})[:8],
                                )
                            )
            except Exception:  # 单个种子的几何异常不影响其余
                n_seed_err += 1
        log("网A: 种子 %d 个, STOP 候选 %d 条(未去重, %.0fs), 异常种子 %d" % (len(kept), len(found), time.time() - t_s, n_seed_err))
    return found, len(kept)


# ------------------------------------------------------------------ 3) 网 B: 有框板
def run_net_b(z, templates):
    coords, offs, kinds = z["coords"], z["offs"], z["kinds"]
    handles, layers, vis, lname = z["handles"], z["layers"], z["vis"], z["layer_name"]
    fsegs, fhan, flay, frgb = z["fsegs"], z["fhan"], z["flay"], z["frgb"]
    nseg = np.diff(offs) - 1
    seg_prims = [
        P(str(fhan[i]), str(lname[flay[i]]), "segment", [(float(s[0]), float(s[1])), (float(s[2]), float(s[3]))], rgb_of(int(frgb[i])))
        for i, s in enumerate(fsegs)
    ]
    t_b = time.time()
    boxes = glyph_boxes.find_rect_boxes(seg_prims, w_range=(1.0, 4.0), h_range=(0.1, 4.0))
    log("网B: 轴对齐线段 %d 条 -> 矩形框 %d 个 (%.0fs)" % (len(seg_prims), len(boxes), time.time() - t_b))
    edge_handles = {h for _, hs in boxes for h in hs}
    handle_arr = handles.astype(object)
    seg_by_handle = defaultdict(list)
    for p in seg_prims:
        seg_by_handle[p.handle].append(p)

    n = len(offs) - 1
    midx = (np.minimum.reduceat(coords[:, 0], offs[:-1]) + np.maximum.reduceat(coords[:, 0], offs[:-1])) / 2
    midy = (np.minimum.reduceat(coords[:, 1], offs[:-1]) + np.maximum.reduceat(coords[:, 1], offs[:-1])) / 2
    grid = defaultdict(list)
    for i in range(n):
        grid[(math.floor(midx[i]), math.floor(midy[i]))].append(i)
    grid = {k: np.asarray(v) for k, v in grid.items()}

    feats_all, meta = [], []
    n_cand = 0
    for bbox, hs in boxes:
        x0, y0, x1, y1 = bbox
        inner = []
        for gx in range(math.floor(x0), math.floor(x1) + 1):
            for gy in range(math.floor(y0), math.floor(y1) + 1):
                g = grid.get((gx, gy))
                if g is None:
                    continue
                sel = g[(midx[g] >= x0) & (midx[g] <= x1) & (midy[g] >= y0) & (midy[g] <= y1)]
                inner.extend(int(i) for i in sel if str(handle_arr[i]) not in edge_handles)
        inner = np.asarray(inner, dtype=np.int64)
        if len(inner) == 0 or not (15 <= nseg[inner].sum() <= 6000):
            continue
        n_cand += 1
        uid = "board:%d" % n_cand
        ps = [P(str(handles[i]), str(lname[layers[i]]), str(kinds[i]), coords[offs[i] : offs[i + 1]].tolist(), (0, 0, 0)) for i in inner]
        edge4 = set(hs[:4])
        ps += [p for hh in edge4 for p in seg_by_handle.get(hh, ())]
        extra = {"layer": "mixed", "bbox": [round(v, 3) for v in bbox], "n_strokes": int(len(inner)), "has_bar": False, "handle": hs[0]}
        try:
            feats = glyph_boxes._cluster_features(ps, "label_board", uid, extra, max_features=80)
        except Exception:
            feats = []
        feats_all += feats
        meta.append(
            dict(
                uid=uid, handle=hs[0], bbox=list(bbox), cx=(x0 + x1) / 2, cy=(y0 + y1) / 2, n_strokes=int(len(inner)), n_segs=int(nseg[inner].sum()),
                layers=dict(Counter(str(lname[layers[i]]) for i in inner)), any_visible=bool(np.any(vis[inner])), all_visible=bool(np.all(vis[inner])),
            )
        )
    log("网B: 框内 >= 15 段笔画的候选 %d 个, 特征 %d 条" % (len(meta), len(feats_all)))
    if not feats_all:
        return []

    tmp = Path(tempfile.mkdtemp(prefix="glyph_b_"))
    (tmp / "proto_glyph_label_board.shapes.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "name": "drawn-shapes", "features": feats_all}, ensure_ascii=False), encoding="utf-8"
    )
    units = glyph_ocr.load_units(tmp, families=("label_board",))
    good, bad = {}, []
    for uid, u in units.items():  # 个别单元里有退化笔画, 管线的 group_chars 对它做缓冲运算时会报错: 先挑出去
        try:
            glyph_ocr.group_chars(u["pieces"], bbox=u["bbox"])
            good[uid] = u
        except Exception:
            bad.append((uid, [round(v, 1) for v in u["bbox"]]))
    if bad:
        log("网B: 几何退化、跳过识别的单元 %d 个: %s" % (len(bad), bad[:8]))
    try:
        res = glyph_ocr.recognise_units(good, templates)
    except Exception as e:  # 兜底: 整体识别再报错就逐个识别(丢掉按邻居纠正那一步)
        log("网B: 整体识别报错(%r), 改为逐单元识别" % (e,))
        res = {}
        for uid, u in good.items():
            try:
                res.update(glyph_ocr.recognise_units({uid: u}, templates))
            except Exception:
                bad.append((uid, [round(v, 1) for v in u["bbox"]]))
    rows = []
    for m in meta:
        r = res.get(m["uid"])
        if r is None:
            continue
        row = dict(m)
        row.update(status=r.get("status"), text=r.get("text"), rotation_deg=r.get("rotation_deg"), mirrored=r.get("mirrored"), min_iou=r.get("min_iou"))
        rows.append(row)
    with open(out_json + ".netb_all.pkl", "wb") as f:  # 网B 全部有框单元的读数(排查用)
        pickle.dump(rows, f)
    log("网B: OCR 单元 %d 个, 读到 STOP 的 %d 个" % (len(rows), sum(1 for r in rows if r.get("text") == "STOP")))
    return rows


# ------------------------------------------------------------------ main
def main():
    cache = out_json + ".clusters.%s.npz" % CACHE_VER
    z = stage1(cache)
    log("小基元 %d, 外框线段 %d" % (len(z["offs"]) - 1, len(z["fsegs"])))
    templates = glyph_ocr.load_templates()
    neta_cache = out_json + ".neta.pkl"
    if NET != "B" and os.path.exists(neta_cache):  # 无框网要跑十几分钟, 结果单独落盘, 后面哪一步崩了也不用重跑
        with open(neta_cache, "rb") as f:
            found_a, n_kept = pickle.load(f)
        log("网A: 结果缓存命中 %s (%d 条)" % (neta_cache, len(found_a)))
    else:
        found_a, n_kept = ([], 0) if NET == "B" else run_net_a(z, templates)
        if NET != "B":
            with open(neta_cache, "wb") as f:
                pickle.dump((found_a, n_kept), f, protocol=4)
            log("网A: 结果已存 %s" % neta_cache)
    rows_b = [] if NET == "A" else run_net_b(z, templates)
    del z

    # A 网内去重: 中心相距 <= 0.5 m 视为同一个, 留分最高的(分数 = 约束读法与自由读法里较高的那个最差字符 IoU)
    for c in found_a:
        c.setdefault("free_min", 0.0)
        c["score"] = max(c["min_iou"], c["free_min"])
    a_uniq = []
    for c in sorted(found_a, key=lambda c: -c["score"]):
        if any(math.hypot(c["cx"] - m["cx"], c["cy"] - m["cy"]) <= 0.5 for m in a_uniq):
            continue
        a_uniq.append(c)
    # B 网读到 STOP 的并入; 有框的把框的矩形记下来(中心按用户规则取矩形对角线交点)
    cands = [dict(c) for c in a_uniq]
    for r in rows_b:
        if r.get("text") != "STOP":
            continue
        hit = next((c for c in cands if math.hypot(c["cx"] - r["cx"], c["cy"] - r["cy"]) <= 0.5), None)
        if hit is not None:
            hit["net"] = "AB-both"
            hit.setdefault("framed", []).append(r["uid"])
            fb = hit.get("frame_bbox")
            if fb is None or r["n_segs"] > fb[4]:
                hit["frame_bbox"] = list(r["bbox"]) + [r["n_segs"]]
        else:
            cands.append(
                dict(
                    net="B-framed", cx=r["cx"], cy=r["cy"], bbox=r["bbox"], rot=r.get("rotation_deg"), mirror=r.get("mirrored"),
                    ious=[], min_iou=r.get("min_iou") or 0.0, free="", free_ious=[], free_min=0.0, read="framed", score=r.get("min_iou") or 0.0,
                    char_bounds=[], clusters=[], n_prims=r["n_strokes"], layers=r["layers"],
                    all_visible=r["all_visible"], any_visible=r["any_visible"], handles=[r["handle"]], framed=[r["uid"]], status=r.get("status"),
                    frame_bbox=list(r["bbox"]) + [r["n_segs"]],
                )
            )
    for c in cands:
        c.setdefault("status", "A")
    cands.sort(key=lambda c: (-c["cy"], -c["cx"]))
    out = dict(
        source=jsonl_path, bbox=BBOX, min_iou=MIN_IOU, keep_iou=KEEP_IOU, low_iou=LOW_IOU, free_min_iou=FREE_MIN_IOU,
        elapsed_s=round(time.time() - T0), net_a_raw=len(found_a), net_a_uniq=len(a_uniq), net_a_kept_chars=n_kept, stop_candidates=cands,
    )
    Path(out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(out_json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    log("STOP 候选去重后 %d 个: 约束读法 >= %.2f 的 %d 个, %.2f-%.2f 的 %d 个, 只靠自由读法入选的 %d 个 -> %s" % (
        len(cands), MIN_IOU, sum(1 for c in cands if c["min_iou"] >= MIN_IOU), LOW_IOU, MIN_IOU,
        sum(1 for c in cands if LOW_IOU <= c["min_iou"] < MIN_IOU), sum(1 for c in cands if c["min_iou"] < LOW_IOU), out_json))


if __name__ == "__main__":
    main()
