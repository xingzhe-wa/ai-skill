#!/usr/bin/env python3
"""交付前核对: Excel / CSV 里的每个数都和数据文件对一遍, 全对才退出码 0.

用法: .venv/bin/python verify_outputs.py <out.xlsx> <out.csv>
环境: 同 make_excel.py (STOPCMP_OLD / STOPCMP_NEW / STOPCMP_OUT)

核对项(任何一项不对都列出来并以非 0 退出):
  1. 两个 sheet 都在, 表头齐全("增量对比"必须是 9 列, 含"位移(m)")
  2. 清单 sheet: 行数、序号、X、Y 与 stops_<新>.json 逐个一致
  3. CSV: 行数、序号、X(2 位小数)、Y 与清单一致
  4. 对比 sheet: 类型、两版序号与坐标、位移 与 compare.json 逐行一致
  5. 汇总行: 总数 = 清单行数, 保留/新增/去掉 与明细行数一致, 且有缓存值(不是空)
"""

import csv
import json
import os
import sys

from openpyxl import load_workbook

OLD = os.environ.get("STOPCMP_OLD", "v15")
NEW = os.environ.get("STOPCMP_NEW", "v16")
OUT = os.environ.get("STOPCMP_OUT") or os.path.join(
    os.environ.get("STOPCMP_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "out"
)
xlsx, csv_path = sys.argv[1:3]


def show(tag):
    """v16 -> V1.6; 其它标签原样大写."""
    import re

    m = re.fullmatch(r"v(\d+)(\d+)", tag)
    return "V%s.%s" % (m.group(1), m.group(2)) if m else tag.upper()


def eq(cell, value, tol=1e-9):
    """单元格的值与数据相等(数值比到 tol, 空串与 None 等价). 单元格是空的、或是没算过的公式, 都算不等."""
    if value is None:
        return cell is None or cell == ""
    if isinstance(value, str):
        return cell == value
    return isinstance(cell, (int, float)) and abs(cell - value) <= tol


A = json.load(open("%s/stops_%s.json" % (OUT, OLD)))
B = json.load(open("%s/stops_%s.json" % (OUT, NEW)))
ROWS = json.load(open("%s/compare.json" % OUT))
problems = []


def check(cond, msg):
    if not cond:
        problems.append(msg)


OLD_N, NEW_N = show(OLD), show(NEW)
wb = load_workbook(xlsx, data_only=True)
name1 = "%s清单" % NEW_N
for name in (name1, "增量对比"):
    check(name in wb.sheetnames, "缺 sheet %r, 实际有 %r" % (name, wb.sheetnames))

# ---- 清单 sheet
if name1 in wb.sheetnames:
    s1 = [list(r) for r in wb[name1].iter_rows(values_only=True)]
    body1 = [r for r in s1[1:] if r and r[0] is not None]
    check(s1 and list(s1[0][:3]) == ["序号", "X", "Y"], "清单表头不对: %r" % (s1[:1]))
    check(len(body1) == len(B), "清单行数 %d != 数据 %d" % (len(body1), len(B)))
    for r, s in zip(body1, B):
        check(r[0] == s["index"] and eq(r[1], s["x"]) and eq(r[2], s["y"]), "清单 序号 %s: %r != (%s, %s, %s)" % (s["index"], r[:3], s["index"], s["x"], s["y"]))

# ---- CSV
try:
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        cs = list(csv.reader(fh))
except OSError as e:
    cs = []
    problems.append("CSV 读不了: %s" % e)
check(bool(cs) and cs[0] == ["index", "x", "y"], "CSV 表头不对: %r" % (cs[:1]))
cs = cs[1:] if cs else cs
check(len(cs) == len(B), "CSV 行数 %d != 数据 %d" % (len(cs), len(B)))
for c, s in zip(cs, B):
    ok = len(c) == 3 and c[0].strip() == str(s["index"])
    if ok:
        ok = abs(float(c[1]) - s["x"]) < 0.0051 and abs(float(c[2]) - s["y"]) < 0.0051
    check(ok, "CSV 序号 %s: %r != (%s, %.2f, %.2f)" % (s["index"], c, s["index"], s["x"], s["y"]))

# ---- 对比 sheet
need = ["变化类型", "%s序号" % OLD_N, "%s X" % OLD_N, "%s Y" % OLD_N, "%s序号" % NEW_N, "%s X" % NEW_N, "%s Y" % NEW_N, "位移(m)", "说明"]
if "增量对比" in wb.sheetnames:
    ws2 = wb["增量对比"]
    hdr = [c.value for c in ws2[5]]
    check(hdr == need, "对比表头不对(应为 9 列 %r): %r" % (need, hdr))
    s2 = []
    for r in ws2.iter_rows(min_row=6, values_only=True):
        if r and r[0] in ("保留", "新增", "去掉"):
            s2.append(list(r) + [None] * (9 - len(r)))
    check(len(s2) == len(ROWS), "对比行数 %d != 数据 %d" % (len(s2), len(ROWS)))
    for i, (r, row) in enumerate(zip(s2, ROWS)):
        ln = i + 6
        check(r[0] == row["change"], "对比 行%d 类型 %r != %r" % (ln, r[0], row["change"]))
        if row.get("v15") is None:
            check(r[1] is None and r[2] in (None, "") and r[3] in (None, ""), "对比 行%d 新增项不该有 %s 的序号/坐标: %r" % (ln, OLD_N, r[1:4]))
        else:
            a = A[row["v15"] - 1]
            check(r[1] == a["index"] and eq(r[2], a["x"]) and eq(r[3], a["y"]), "对比 行%d 的 %s 序号/坐标: %r != %r" % (ln, OLD_N, r[1:4], (a["index"], a["x"], a["y"])))
        if row.get("v16") is None:
            check(r[4] is None and r[5] in (None, "") and r[6] in (None, ""), "对比 行%d 去掉项不该有 %s 的序号/坐标: %r" % (ln, NEW_N, r[4:7]))
        else:
            b = B[row["v16"] - 1]
            check(r[4] == b["index"] and eq(r[5], b["x"]) and eq(r[6], b["y"]), "对比 行%d 的 %s 序号/坐标: %r != %r" % (ln, NEW_N, r[4:7], (b["index"], b["x"], b["y"])))
        if row["change"] == "保留":
            check(eq(r[7], row["dist"]), "对比 行%d 位移: %r != %r" % (ln, r[7], row["dist"]))
        else:
            check(r[7] is None or r[7] == "", "对比 行%d 非保留项位移应为空: %r" % (ln, r[7]))

# ---- 汇总行
summ = [wb["增量对比"].cell(3, c).value for c in range(1, 7)] if "增量对比" in wb.sheetnames else []
n = {k: sum(1 for r in ROWS if r["change"] == k) for k in ("保留", "新增", "去掉")}
nums = all(isinstance(v, (int, float)) for v in summ) and len(summ) == 6
check(nums, "汇总行不是数字(公式没算出缓存值, 或被别的程序重新保存过): %r" % summ)
if nums:
    check(summ[:5] == [len(A), len(B), n["保留"], n["新增"], n["去掉"]], "汇总 %r != %r" % (summ[:5], [len(A), len(B), n["保留"], n["新增"], n["去掉"]]))
    check(summ[5] == len(B) - len(A), "净变化 %r != %r" % (summ[5], len(B) - len(A)))

if problems:
    print("核对不通过, %d 处问题:" % len(problems))
    for p in problems[:40]:
        print("  - " + p)
    sys.exit(1)
print("核对通过: 清单 %d 行、CSV %d 行、对比 %d 行(保留 %d / 新增 %d / 去掉 %d), 汇总 %r" % (len(B), len(cs), len(ROWS), n["保留"], n["新增"], n["去掉"], summ))
