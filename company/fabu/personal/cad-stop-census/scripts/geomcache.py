"""全图几何缓存(每个 JSONL 只解析一次), 供窗口渲染 / 叠图脚本共用.

load(jsonl_path, tool_dir) -> dict(coords, offs, vis, texts)
    第 i 条线: coords[offs[i]:offs[i+1]]; vis[i] = 所在图层默认可见; texts = [(x, y, 文字, 可见), ...] (insert 点)
"""

import os
import pickle
import sys

import numpy as np

GEOM_TYPES = ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE", "HATCH", "SOLID", "TRACE", "3DFACE")


def load(jsonl_path, tool_dir):
    cache = jsonl_path + ".geomcache.pkl"
    if os.path.exists(cache):
        with open(cache, "rb") as f:
            return pickle.load(f)
    if tool_dir not in sys.path:
        sys.path.insert(0, tool_dir)
    from cad_extract.primitives import record_to_primitives
    from cad_extract.source import iter_records

    parts, lens, vis, texts = [], [0], [], []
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
        for a in arrs:
            parts.append(a)
            lens.append(lens[-1] + len(a))
            vis.append(v)
    z = dict(coords=np.concatenate(parts), offs=np.asarray(lens, dtype=np.int64), vis=np.asarray(vis, dtype=bool), texts=texts)
    with open(cache, "wb") as f:
        pickle.dump(z, f, protocol=4)
    return z


def window(z, x0, y0, x1, y1):
    """落在窗口内的线 -> (可见线的点列列表, 隐藏线的点列列表)."""
    coords, offs, vis = z["coords"], z["offs"], z["vis"]
    px0 = np.minimum.reduceat(coords[:, 0], offs[:-1])
    px1 = np.maximum.reduceat(coords[:, 0], offs[:-1])
    py0 = np.minimum.reduceat(coords[:, 1], offs[:-1])
    py1 = np.maximum.reduceat(coords[:, 1], offs[:-1])
    sel = np.flatnonzero((px1 >= x0) & (px0 <= x1) & (py1 >= y0) & (py0 <= y1))
    return [coords[offs[i] : offs[i + 1]] for i in sel if vis[i]], [coords[offs[i] : offs[i + 1]] for i in sel if not vis[i]]
