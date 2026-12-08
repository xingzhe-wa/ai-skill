#!/usr/bin/env python3
"""生成 Excel(2 个 sheet): 新版 STOP 清单 + 相对旧版的增量对比; 另出一份只有 序号,x,y 的 CSV.

用法: make_excel.py <out.xlsx> <out.csv>
环境: STOPCMP_OLD / STOPCMP_NEW   版本标签(默认 v15 / v16), 对应 out/stops_<tag>.json
      STOPCMP_OUT                 产物目录(默认 <脚本上一级>/out)
      STOPCMP_SRC_FILE / STOPCMP_SRC_MD5   新旧两版 DWG 的文件名与 md5, 写成 "<旧文件>|<新文件>" / "<旧md5>|<新md5>"
读: out/stops_<旧>.json, out/stops_<新>.json, out/compare.json, out/hidden_<旧>.json, out/hidden_<新>.json
"""

import csv
import json
import math
import os
import sys

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

OLD = os.environ.get("STOPCMP_OLD", "v15")
NEW = os.environ.get("STOPCMP_NEW", "v16")
OUT = os.environ.get("STOPCMP_OUT") or os.path.join(
    os.environ.get("STOPCMP_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "out"
)
out_xlsx, out_csv = sys.argv[1:3]
for _p in sys.argv[1:3]:
    os.makedirs(os.path.dirname(os.path.abspath(_p)), exist_ok=True)


def show(tag):
    """v16 -> V1.6; 其它标签原样大写."""
    import re

    m = re.fullmatch(r"v(\d+)(\d+)", tag)
    return "V%s.%s" % (m.group(1), m.group(2)) if m else tag.upper()


OLD_N, NEW_N = show(OLD), show(NEW)
S1, S2 = "%s清单" % NEW_N, "增量对比"
A = json.load(open("%s/stops_%s.json" % (OUT, OLD)))
B = json.load(open("%s/stops_%s.json" % (OUT, NEW)))
ROWS = json.load(open("%s/compare.json" % OUT))


def _pair(name, default):
    v = os.environ.get(name)
    return v.split("|") if v else default


(old_f, new_f), (old_m, new_m) = _pair("STOPCMP_SRC_FILE", ("", "")), _pair("STOPCMP_SRC_MD5", ("", ""))
SRC_NEW = "%s%s" % (new_f, "（md5 %s）" % new_m if new_m else "")
SRC_OLD = "%s%s" % (old_f, "（md5 %s）" % old_m if old_m else "")
SCOPE = ("范围：整张图纸上默认显示的图层上的全部 STOP 标识 = 品红方框牌 + 其它图层、其它字体上的笔画 STOP（含有框和无框的）"
         "+ 文字实体 STOP；两个图层在同一处各画一遍的按 1 个计。冻结、关闭图层上的不列；没有 STOP 字样的停止线不计。")
NEAR_M = 30.0  # 新增/去掉的两项相距不超过这个数, 才在说明里把它们配成"挪了位置"


def font(**kw):
    return Font(name="Arial", **kw)


thin = Side(style="thin", color="BFBFBF")
BORDER = Border(left=thin, right=thin, top=thin, bottom=thin)
HEAD_FILL = PatternFill("solid", fgColor="E7E6E6")
NUM = "0.000"


def style_header(ws, row, ncol):
    for c in range(1, ncol + 1):
        cell = ws.cell(row, c)
        cell.font = font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center")


def nearest(x, y, pool):
    """pool 里离 (x, y) 最近的一项及距离; pool 为空返回 (None, 无穷大)."""
    if not pool:
        return None, float("inf")
    p = min(pool, key=lambda p: math.hypot(p["x"] - x, p["y"] - y))
    return p, math.hypot(p["x"] - x, p["y"] - y)


GONE_A = [A[r["v15"] - 1] for r in ROWS if r["change"] == "去掉"]  # 旧版里没配上的
ADDED_B = [B[r["v16"] - 1] for r in ROWS if r["change"] == "新增"]  # 新版里没配上的


def note_for(row):
    """对比表"说明"列: 新增/去掉的项如果离另一版里没配上的某项很近, 就指出来(多半是挪了位置或重画)."""
    if row["change"] == "新增":
        b = B[row["v16"] - 1]
        s = f"{OLD_N} 中没有的 STOP；图层 {b['layer']}"
        if row.get("was_hidden"):
            s += f"。{OLD_N} 中这个位置有一个 STOP，但画在隐藏图层上（不在本次范围内）"
        else:
            p, d = nearest(b["x"], b["y"], GONE_A)
            if d <= NEAR_M:
                s += f"。离 {OLD_N} 序号 {p['index']}（{p['x']:.2f}, {p['y']:.2f}）{d:.1f} m，多半是那个 STOP 挪过来的"
        return s
    if row["change"] == "去掉":
        a = A[row["v15"] - 1]
        if row.get("now_hidden"):
            return f"{NEW_N} 中它被挪到了隐藏图层上（原图层 {a['layer']}）"
        s = f"{NEW_N} 中此处不再有 STOP（原图层 {a['layer']}）"
        p, d = nearest(a["x"], a["y"], ADDED_B)
        if d <= NEAR_M:
            s += f"。离 {NEW_N} 序号 {p['index']}（{p['x']:.2f}, {p['y']:.2f}）{d:.1f} m，多半是挪过去了"
        return s
    a, b = A[row["v15"] - 1], B[row["v16"] - 1]
    parts = []
    if row["handle_changed"]:
        parts.append(f"{NEW_N} 中重画（句柄 {','.join(a['handles'])} → {','.join(b['handles'])}），位置不变")
    if row["layer_changed"]:
        parts.append(f"图层 {a['layer']} → {b['layer']}")
    if len(b["handles"]) > 1:
        parts.append("两个图层在同一处各画一遍，按 1 个计")
    return "；".join(parts)


# ---------------------------------------------------------------- CSV: 只有 序号,x,y
with open(out_csv, "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.writer(fh)
    w.writerow(["index", "x", "y"])
    for s in B:
        w.writerow([s["index"], "%.2f" % s["x"], "%.2f" % s["y"]])

# ---------------------------------------------------------------- sheet 1: V1.6 清单
wb = Workbook()
ws = wb.active
ws.title = S1
n1 = len(B)
for j, h in enumerate(["序号", "X", "Y"], 1):
    ws.cell(1, j, h)
for r, s in enumerate(B, 2):
    ws.cell(r, 1, s["index"])
    ws.cell(r, 2, s["x"]).number_format = NUM
    ws.cell(r, 3, s["y"]).number_format = NUM
    for c in range(1, 4):
        ws.cell(r, c).border = BORDER
style_header(ws, 1, 3)
for r in range(2, n1 + 2):
    ws.cell(r, 1).alignment = Alignment(horizontal="center")
ws.column_dimensions["A"].width = 8
ws.column_dimensions["B"].width = 14
ws.column_dimensions["C"].width = 14
ws.freeze_panes = "A2"
ws["A1"].comment = Comment(
    "按 Y 从小到大（Y 相同按 X）编号，1–%d。\n%s\n来源：%s → DXF → 逐实体解析。" % (n1, SCOPE, SRC_NEW), "导出脚本", height=230, width=540
)
ws["B1"].comment = Comment(
    "CAD 图纸坐标（米），即地图世界坐标，未做平移或旋转。", "导出脚本", height=70, width=420
)
ws["C1"].comment = Comment(
    "中心取法：有外框的取外框矩形对角线交点；没有外框的取字样包围盒中心。全部为厘米级精度。", "导出脚本", height=90, width=420
)

# ---------------------------------------------------------------- sheet 2: 增量对比
ws = wb.create_sheet(S2)
ws["A1"] = "STOP 增量统计（%s → %s）" % (OLD_N, NEW_N)
ws["A1"].font = font(bold=True, size=12)
HDR, FIRST = 5, 6
LAST = FIRST + len(ROWS) - 1
labels = ["%s 总数" % OLD_N, "%s 总数" % NEW_N, "保留", "新增", "去掉", "净变化（%s − %s）" % (NEW_N, OLD_N)]
forms = [
    "=COUNT(B%d:B%d)" % (FIRST, LAST),
    "=COUNT(E%d:E%d)" % (FIRST, LAST),
    '=COUNTIF($A$%d:$A$%d,"保留")' % (FIRST, LAST),
    '=COUNTIF($A$%d:$A$%d,"新增")' % (FIRST, LAST),
    '=COUNTIF($A$%d:$A$%d,"去掉")' % (FIRST, LAST),
    "=B3-A3",
]
for j, (lab, fm) in enumerate(zip(labels, forms), 1):
    c = ws.cell(2, j, lab)
    c.font = font(bold=True)
    c.alignment = Alignment(horizontal="center")
    v = ws.cell(3, j, fm)
    v.font = font(bold=True, size=12)
    v.alignment = Alignment(horizontal="center")
for j, h in enumerate(["变化类型", "%s序号" % OLD_N, "%s X" % OLD_N, "%s Y" % OLD_N, "%s序号" % NEW_N, "%s X" % NEW_N, "%s Y" % NEW_N, "位移(m)", "说明"], 1):
    ws.cell(HDR, j, h)
rng = "'%s'!$A$2:$A$%d" % (S1, n1 + 1)
for k, row in enumerate(ROWS):
    r = FIRST + k
    ws.cell(r, 1, row["change"])
    if row.get("v15") is not None:
        ws.cell(r, 2, row["v15"])
        ws.cell(r, 3, row["x15"]).number_format = NUM
        ws.cell(r, 4, row["y15"]).number_format = NUM
    if row.get("v16") is not None:
        ws.cell(r, 5, row["v16"])
        for col, src in ((6, "B"), (7, "C")):  # V1.6 坐标从清单取, 两处不会不一致
            ws.cell(r, col, '=IFERROR(INDEX(\'%s\'!$%s$2:$%s$%d,MATCH(E%d,%s,0)),"")' % (S1, src, src, n1 + 1, r, rng)).number_format = NUM
    ws.cell(r, 8, '=IF(A%d="保留",SQRT((F%d-C%d)^2+(G%d-D%d)^2),"")' % (r, r, r, r, r)).number_format = NUM
    ws.cell(r, 9, note_for(row))
    for c in range(1, 10):
        ws.cell(r, c).border = BORDER
    for c in (1, 2, 5):
        ws.cell(r, c).alignment = Alignment(horizontal="center")
    if row["change"] == "新增":
        ws.cell(r, 1).font = font(bold=True, color="006100")
        ws.cell(r, 1).fill = PatternFill("solid", fgColor="C6EFCE")
    elif row["change"] == "去掉":
        ws.cell(r, 1).font = font(bold=True, color="9C0006")
        ws.cell(r, 1).fill = PatternFill("solid", fgColor="FFC7CE")
style_header(ws, HDR, 9)
for j, wdt in enumerate([10, 10, 12, 12, 10, 12, 12, 10, 70], 1):
    ws.column_dimensions[get_column_letter(j)].width = wdt
ws.freeze_panes = "A%d" % FIRST
ws.auto_filter.ref = "A%d:I%d" % (HDR, LAST)
ws["A3"].comment = Comment(
    "逐行计数公式（下方明细表）。\n%s 来源：%s\n%s 来源：%s\n两版用同一口径、同一套脚本提取。" % (OLD_N, SRC_OLD, NEW_N, SRC_NEW), "导出脚本", height=120, width=460
)
ws.cell(HDR, 1).comment = Comment(
    "匹配规则：大类相同（笔画画的 / 文字实体）且中心相距 ≤ 1 m 视为同一个 → 保留；%s 中找不到的 → 去掉；%s 中找不到的 → 新增。\n%s"
    % (NEW_N, OLD_N, SCOPE),
    "导出脚本", height=140, width=460,
)
ws.cell(HDR, 4).comment = Comment(
    "%s、%s 两版的坐标都按 CAD 原图直接提取（文字用 DXF 组码 10 的基线左端点按对齐方式推，方框牌用外框矩形），没有用交付数据——"
    "交付数据在合成前做过贴车道居中的平移，和原图不一致。" % (OLD_N, NEW_N),
    "导出脚本", height=110, width=460,
)
wb.save(out_xlsx)
print("saved %s  (清单 %d 行; 对比 %d 行: %s)" % (out_xlsx, n1, len(ROWS), {k: sum(1 for r in ROWS if r["change"] == k) for k in ("保留", "新增", "去掉")}))
print("saved %s" % out_csv)
