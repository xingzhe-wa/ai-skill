#!/usr/bin/env python3
"""方框 STOP 板提取: 复用 hdmap_service 分支 feat/tuas-landmarks 的 glyph_boxes.label_boards + glyph_ocr.

与管线 run_glyph_families 对 label_board 家族的处理完全一致(同一组图层、同一个加载函数), 只是不跑其余家族.

用法: python stop_boards.py <tool_dir> <jsonl> <out_boards.json> <out_boards.geojson>
  tool_dir  = 导出出来的 tools/tuas_cad_markers 目录(各自的 out/ 缓存互不干扰)
"""

import json
import os
import shutil
import sys
import time
from pathlib import Path


def need_input(path, what):
    """输入文件必须在且是文件. 路径为空或不存在时直接说清楚, 否则空路径会被下游当成当前目录, 报出看不懂的 IsADirectoryError."""
    if not path:
        sys.exit("参数错误: %s 的路径是空的. 检查命令行参数和环境变量(路径变量没设时展开成空串)" % what)
    if not os.path.isfile(path):
        sys.exit("参数错误: %s 不是存在的文件: %s" % (what, path))


if len(sys.argv) < 5:
    sys.exit(__doc__)
tool_dir, jsonl_path, out_json, out_geojson = sys.argv[1:5]
need_input(jsonl_path, "实体文件(jsonl)")
if not os.path.isdir(tool_dir):
    sys.exit("参数错误: tool_dir 不是存在的目录: %s" % tool_dir)
sys.path.insert(0, tool_dir)
os.environ["TUAS_CAD_JSONL"] = jsonl_path

from cad_extract import config, glyph_boxes, glyph_ocr  # noqa: E402
from cad_extract.recognizer import PARTS, write_fc  # noqa: E402
from cad_extract.source import load_primitives  # noqa: E402

t0 = time.time()
layers = {
    glyph_boxes.LABEL_BOARD_LAYER,
    glyph_boxes.CHEVRON_LAYER,
    glyph_boxes.Y_MARKER_LAYER,
    *glyph_boxes.GLYPH_STROKE_LAYERS,
}
prims = load_primitives(config.JSONL_PATH, layers, config.CACHE_DIR)
print(f"loaded {len(prims)} primitives in {time.time() - t0:.0f}s", flush=True)

feats = glyph_boxes.label_boards(prims)
PARTS.mkdir(parents=True, exist_ok=True)
write_fc(PARTS / "proto_glyph_label_board.shapes.geojson", "drawn-shapes", feats)
shutil.copy(PARTS / "proto_glyph_label_board.shapes.geojson", out_geojson)  # write_fc 只能写进自己的 out/

units = glyph_ocr.load_units(families=("label_board",))
templates = glyph_ocr.load_templates()
res = glyph_ocr.recognise_units(units, templates)

rows = []
for uid, u in sorted(units.items(), key=lambda kv: int(kv[0].split(":")[1])):
    r = res[uid]
    bb = u["bbox"]
    cad = u.get("cad") or {}
    rows.append(
        {
            "unit": uid,
            "handle": cad.get("handle"),
            "family": u["family"],
            "layer": cad.get("layer"),
            "bbox": list(bb),
            "cx": (bb[0] + bb[2]) / 2,
            "cy": (bb[1] + bb[3]) / 2,
            "w": bb[2] - bb[0],
            "h": bb[3] - bb[1],
            "n_strokes": cad.get("n_strokes"),
            "has_bar": cad.get("has_bar"),
            "n_pieces": len(u["pieces"]),
            "has_box": u["box"] is not None,
            "status": r.get("status"),
            "text": r.get("text"),
            "rotation_deg": r.get("rotation_deg"),
            "mirrored": r.get("mirrored"),
            "height_m": r.get("height_m"),
            "chars": r.get("chars"),
            "min_iou": r.get("min_iou"),
            "context": r.get("context"),
        }
    )
for _p in (out_json, out_geojson):
    Path(_p).parent.mkdir(parents=True, exist_ok=True)
Path(out_json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
n_stop = sum(1 for r in rows if r["text"] == "STOP")
print(f"label_board units={len(units)} features={len(feats)} STOP={n_stop} total={time.time() - t0:.0f}s")
from collections import Counter  # noqa: E402

print("status:", dict(Counter(r["status"] for r in rows)))
