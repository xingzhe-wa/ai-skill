#!/usr/bin/env python3
"""Build a single self-contained HTML star-map from a starmap JSON file.

Usage:
  build_starmap.py DATA.json -o OUT.html [--template T.html] [--assets DIR]
  build_starmap.py --validate DATA.json

The JSON schema is documented in references/schema.md.
Output has no external dependencies (no CDN, works offline / from file://).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
DEFAULT_ASSETS = SKILL / "assets"

REQUIRED_NODE_KEYS = {"id", "name", "type"}
KNOWN_TYPES = {
    "mainline", "subplot", "quest", "event", "conflict",
    "character", "setting", "faction", "item", "theme",
}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def validate(data: dict, strict: bool = False) -> list[str]:
    errs: list[str] = []
    if not isinstance(data.get("nodes"), list) or not data["nodes"]:
        errs.append("`nodes` 必须是非空数组")
        return errs
    if not isinstance(data.get("edges"), list):
        errs.append("`edges` 必须是数组")
        return errs

    ids: set[str] = set()
    times: list[float] = []
    for i, n in enumerate(data["nodes"]):
        where = f"nodes[{i}]({n.get('id', '?')})"
        missing = REQUIRED_NODE_KEYS - set(n)
        if missing:
            errs.append(f"{where} 缺少字段: {', '.join(sorted(missing))}")
            continue
        if n["id"] in ids:
            errs.append(f"{where} id 重复")
        ids.add(n["id"])
        if strict and n["type"] not in KNOWN_TYPES and n["type"] not in (data.get("types") or {}):
            errs.append(f"{where} 未知 type `{n['type']}`（可在 types 中自定义）")
        if "time" in n:
            if not isinstance(n["time"], (int, float)):
                errs.append(f"{where} time 必须是数字")
            else:
                times.append(n["time"])
        if not (n.get("summary") or n.get("beats") or strict is False):
            errs.append(f"{where} 建议补充 summary")

    for i, e in enumerate(data["edges"]):
        where = f"edges[{i}]"
        for k in ("source", "target"):
            if k not in e:
                errs.append(f"{where} 缺少 {k}")
        if e.get("source") not in ids:
            errs.append(f"{where} source `{e.get('source')}` 不存在")
        if e.get("target") not in ids:
            errs.append(f"{where} target `{e.get('target')}` 不存在")
        if e.get("source") == e.get("target"):
            errs.append(f"{where} 自环边会被忽略")

    # timeline needs times on nodes to be useful
    timed = len(times)
    if timed and timed < len(data["nodes"]) * 0.5:
        errs.append(f"提示: 只有 {timed}/{len(data['nodes'])} 个节点带 time，时间轴模式会挤在左端")

    for i, a in enumerate(data.get("arcs") or []):
        if "label" not in a or "from" not in a or "to" not in a:
            errs.append(f"arcs[{i}] 需要 label / from / to")
        elif a["from"] > a["to"]:
            errs.append(f"arcs[{i}] from > to")
    return errs


TEMPLATE = """<!DOCTYPE html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<meta name="description" content="__DESC__">
<style id="sm-style">
__CSS__
</style>
</head>
<body>
<div id="starmap"></div>
<script id="sm-data">
window.STARMAP_DATA = __DATA__;
</script>
<script id="sm-engine">
__JS__
</script>
</body>
</html>
"""


def build(data: dict, assets: Path) -> str:
    meta = data.get("meta") or {}
    css = (assets / "starmap.css").read_text(encoding="utf-8")
    js = (assets / "starmap.js").read_text(encoding="utf-8")
    title = meta.get("title") or "小说思维星图"
    desc = (meta.get("subtitle") or meta.get("description") or title).replace('"', "'")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")  # keep </script> safe
    out = (
        TEMPLATE
        .replace("__LANG__", meta.get("lang") or "zh-CN")
        .replace("__TITLE__", title.replace("</", "<\\/"))
        .replace("__DESC__", desc)
        .replace("__CSS__", css)
        .replace("__DATA__", payload)
        .replace("__JS__", js)
    )
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Build a novel star-map HTML page.")
    ap.add_argument("data", help="starmap JSON file")
    ap.add_argument("-o", "--output", help="output HTML path")
    ap.add_argument("--assets", default=str(DEFAULT_ASSETS), help="assets dir (css/js)")
    ap.add_argument("--validate", action="store_true", help="only validate the JSON")
    ap.add_argument("--strict", action="store_true", help="stricter validation")
    ap.add_argument("--print-summary", action="store_true", help="print graph stats")
    args = ap.parse_args()

    src = Path(args.data).expanduser().resolve()
    if not src.exists():
        print(f"[error] 找不到数据文件: {src}", file=sys.stderr)
        return 2
    try:
        data = load(src)
    except json.JSONDecodeError as exc:
        print(f"[error] JSON 解析失败: {exc}", file=sys.stderr)
        return 2

    errs = validate(data, strict=args.strict)
    hard = [e for e in errs if not e.startswith("提示")]
    for e in errs:
        print(("[error] " if not e.startswith("提示") else "[warn]  ") + e, file=sys.stderr)
    if args.validate:
        print("validation:", "FAILED" if hard else "OK")
        return 1 if hard else 0
    if hard:
        print("[error] 数据校验未通过，已中止构建。用 --validate 查看详情。", file=sys.stderr)
        return 1

    if args.print_summary or not args.output:
        nodes, edges = data["nodes"], data.get("edges", [])
        kinds: dict[str, int] = {}
        types: dict[str, int] = {}
        for n in nodes:
            types[n["type"]] = types.get(n["type"], 0) + 1
        for e in edges:
            k = e.get("kind", "relation")
            kinds[k] = kinds.get(k, 0) + 1
        deg: dict[str, int] = {}
        for e in edges:
            deg[e["source"]] = deg.get(e["source"], 0) + 1
            deg[e["target"]] = deg.get(e["target"], 0) + 1
        by_id = {n["id"]: n for n in nodes}
        print(f"title      : {(data.get('meta') or {}).get('title')}")
        print(f"nodes      : {len(nodes)}  " + "  ".join(f"{k}={v}" for k, v in sorted(types.items())))
        print(f"edges      : {len(edges)}  " + "  ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
        print(f"arcs       : {len(data.get('arcs') or [])}")
        top = sorted(deg.items(), key=lambda kv: -kv[1])[:6]
        print("hub nodes  : " + ", ".join(f"{by_id[i]['name']}({d})" for i, d in top if i in by_id))
        iso = [by_id[i]["name"] for i in by_id if not deg.get(i)]
        if iso:
            print(f"isolated   : {', '.join(iso)}  <- 建议补关系")

    if not args.output:
        print("[error] 需要 -o/--output 指定输出 HTML", file=sys.stderr)
        return 2
    out = Path(args.output).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    html = build(data, Path(args.assets).expanduser())
    out.write_text(html, encoding="utf-8")
    print(f"[ok] {out}  ({len(html)/1024:.0f} KB, self-contained)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
