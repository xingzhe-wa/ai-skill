#!/usr/bin/env python3
"""全量扫描 dxf2raw 实体 JSONL, 找出一切可能表示 STOP 的实体(只读, 标准库).

输出 JSON:
  text_entities   TEXT/MTEXT/ATTRIB/ATTDEF 等文字实体里文字含 stop 的(任意大小写, 任意层, 含隐藏层)
  groups          原始行里含 stop 字样的实体, 按 (entity_type, layer, block 基名) 分组计数
  block_names     块名含 stop 的 (基名, 实体数)
  layers          含 stop 的图层名及其可见性
  entity_types    全图实体类型计数
  layer_counts    全图 (layer, visible) -> 实体数

用法: python scan_stop.py <jsonl> <out_json>
"""

import json
import os
import re
import sys
from collections import Counter, defaultdict

if len(sys.argv) < 3:
    sys.exit(__doc__)
jsonl_path, out_json = sys.argv[1:3]
if not jsonl_path:
    sys.exit("参数错误: 实体文件(jsonl) 的路径是空的. 检查命令行参数和环境变量(路径变量没设时展开成空串)")
if not os.path.isfile(jsonl_path):
    sys.exit("参数错误: 实体文件不存在: %s" % jsonl_path)
TEXT_TYPES = ("TEXT", "MTEXT", "ATTRIB", "ATTDEF")
pat = re.compile(r"stop", re.I)


def block_base(name):
    # 块名形如 "Buffer Stop 1 - Buffer Stop 1-V804-GL 5_100m SHD Copy 6": 取 " - " 之前的基名
    return name.split(" - ")[0] if name else None


text_entities = []
groups = Counter()
block_names = Counter()
layer_stop = {}
entity_types = Counter()
layer_counts = Counter()
n = 0
with open(jsonl_path, encoding="utf-8") as f:
    for line in f:
        n += 1
        low = line.lower()
        if '"stop' in low or "stop\"" in low or "stop " in low or "stop_" in low or "stop-" in low or "stop'" in low:
            rec = json.loads(line)
            et = rec.get("entity_type")
            layer = rec.get("layer")
            base = block_base(rec.get("block_name"))
            groups[(et, layer, base)] += 1
            if base and pat.search(base):
                block_names[base] += 1
            if layer and pat.search(layer):
                layer_stop[layer] = rec.get("visible_by_default")
            g = rec.get("geometry") or {}
            if et in TEXT_TYPES and pat.search(str(g.get("text") or "")):
                text_entities.append(rec)
        else:
            # 不含 stop 的行也要计入结构统计: 只解析必要的头两个字段代价太高, 整行 json 解析 190 万行约 20s, 可接受
            rec = json.loads(line)
        entity_types[rec.get("entity_type")] += 1
        layer_counts[(rec.get("layer"), rec.get("visible_by_default"))] += 1

out = {
    "n_lines": n,
    "text_entities": text_entities,
    "groups": [{"etype": k[0], "layer": k[1], "block": k[2], "n": v} for k, v in groups.most_common()],
    "block_names": dict(block_names),
    "layers": layer_stop,
    "entity_types": dict(entity_types),
    "layer_counts": {"%s|visible=%s" % k: v for k, v in layer_counts.items()},
}
os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print(f"lines={n} text_stop={len(text_entities)} groups={len(groups)} -> {out_json}")
