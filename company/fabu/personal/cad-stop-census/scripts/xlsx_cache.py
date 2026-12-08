#!/usr/bin/env python3
"""给 openpyxl 生成的 Excel 补公式缓存值: 用 formulas 库把全部公式算一遍, 结果写进各公式单元格的 <v>.

本机没有 LibreOffice, 跑不了 xlsx 技能的 recalc.py; 这里用 formulas 库做同样的"算一遍并把值存进文件".
Excel/WPS 打开时仍会重算(openpyxl 写了 fullCalcOnLoad), 预览 / pandas / data_only 读取则直接看到值.
任何公式算出错误就不改文件.

用法: .venv/bin/python xlsx_cache.py <file.xlsx>
"""

import os
import sys
import zipfile
import xml.etree.ElementTree as ET

import formulas
from formulas.tokens.operand import XlError
from openpyxl import load_workbook

path = sys.argv[1]
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_RNS = "http://schemas.openxmlformats.org/package/2006/relationships"
ET.register_namespace("", NS)
ET.register_namespace("r", RNS)

xl = formulas.ExcelModel().loads(path).finish()
sol = xl.calculate()
base = os.path.basename(path)
values = {}  # (sheet名, 单元格) -> 值
for key, val in sol.items():
    if "]" not in key or "!" not in key:
        continue
    sheet = key[key.index("]") + 1 : key.index("!")].strip("'")
    ref = key[key.index("!") + 1 :]
    if ":" in ref:
        continue
    try:
        v = val.value.flat[0] if hasattr(val, "value") else val
    except Exception:
        continue
    values[(sheet, ref)] = v

errors = [(k, v) for k, v in values.items() if isinstance(v, XlError)]
if errors:
    sys.exit("公式错误 %d 处, 未改文件: %s" % (len(errors), errors[:5]))


def text(v):
    if isinstance(v, XlError):
        raise SystemExit("公式错误 " + str(v))
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return repr(float(v)) if isinstance(v, float) else str(v)
    return str(v)


with zipfile.ZipFile(path) as z:
    wb_xml = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels.findall("{%s}Relationship" % PKG_RNS)}
    part_of = {}
    for s in wb_xml.find("{%s}sheets" % NS):
        t = target[s.get("{%s}id" % RNS)]
        part_of[s.get("name")] = t.lstrip("/") if t.startswith("/xl") else ("xl/" + t.lstrip("/"))
    patched, n_cells = {}, 0
    for sheet, part in part_of.items():
        root = ET.fromstring(z.read(part))
        changed = False
        for c in root.iter("{%s}c" % NS):
            f = c.find("{%s}f" % NS)
            if f is None:
                continue
            v = values.get((sheet, c.get("r")))
            if v is None:
                sys.exit("没算到 %s!%s" % (sheet, c.get("r")))
            node = c.find("{%s}v" % NS)
            if node is None:
                node = ET.SubElement(c, "{%s}v" % NS)
            node.text = text(v)
            if isinstance(v, str):
                c.set("t", "str")
            elif "t" in c.attrib:
                del c.attrib["t"]
            n_cells += 1
            changed = True
        if changed:
            patched[part] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
        for item in z.infolist():
            out.writestr(item, patched.get(item.filename, z.read(item.filename)))
os.replace(tmp, path)

# 回读核对: 公式还在, 缓存值也在
wf = load_workbook(path)
wv = load_workbook(path, data_only=True)
n_f = n_ok = 0
for ws in wf.worksheets:
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and c.value.startswith("="):
                n_f += 1
                if wv[ws.title][c.coordinate].value is not None or c.value.endswith('""")'):
                    n_ok += 1
print("写入缓存值 %d 个; 回读: 公式 %d 个 / 其中读到值 %d 个(其余是结果为空串的公式); 文件 %d 字节" % (n_cells, n_f, n_ok, os.path.getsize(path)))
print("增量对比 汇总:", [wv["增量对比"]["%s3" % col].value for col in "ABCDEF"])
