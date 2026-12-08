#!/usr/bin/env python3
"""盘点 dxf2raw 实体 JSONL 的图层与块名清单(只读, 标准库), 供两版对比.

用法: python inventory.py <jsonl> <out_json>
输出: layer_counts[(layer, visible)] -> n ; block_counts[block基名] -> n ; block_layers[(block基名, layer)] -> n
"""

import json
import os
import sys
from collections import Counter

jsonl_path, out_json = sys.argv[1:3]
if len(sys.argv) < 3 or not jsonl_path or not os.path.isfile(jsonl_path):
    sys.exit("用法: inventory.py <jsonl> <out_json>\n参数有问题: jsonl=%r (路径变量没设时展开成空串)" % (jsonl_path,))
layer_counts = Counter()
block_counts = Counter()
block_layers = Counter()
hidden = Counter()
with open(jsonl_path, encoding="utf-8") as f:
    for line in f:
        rec = json.loads(line)
        layer = rec.get("layer")
        vis = rec.get("visible_by_default")
        layer_counts[(layer, vis)] += 1
        name = rec.get("block_name")
        if name:
            base = name.split(" - ")[0]
            block_counts[base] += 1
            block_layers[(base, layer)] += 1
        if not vis:
            hidden[layer] += 1

out = {
    "layer_counts": {"%s|visible=%s" % k: v for k, v in layer_counts.items()},
    "block_counts": dict(block_counts),
    "block_layers": {"%s|%s" % k: v for k, v in block_layers.items()},
    "hidden_layers": sorted(hidden),
}
os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print(f"layers={len(set(k[0] for k in layer_counts))} blocks={len(block_counts)} -> {out_json}")
