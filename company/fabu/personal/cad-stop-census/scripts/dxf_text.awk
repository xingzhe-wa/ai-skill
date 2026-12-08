# 从 DXF 抽取 TEXT 实体的样式/对齐/两个定位点, 用来反推字体字宽.
# DXF 每两行一组: 组码行 + 值行. 用法: awk -f dxf_text.awk <file.dxf> > out.tsv
NR % 2 == 1 { code = $1; next }
{
    val = $0
    sub(/\r$/, "", val)
    if (code == 0) {
        if (type == "TEXT" && ("h" in rec)) {
            printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n", rec["id"], rec["layer"], rec["style"], rec["h"], rec["wf"], rec["rot"], rec["ha"] + 0, rec["va"] + 0, rec["t"], rec["x10"], rec["y10"], rec["x11"], rec["y11"], rec["col"]
        }
        type = val
        delete rec
        next
    }
    if (type != "TEXT") next
    if (code == 5) rec["id"] = val
    else if (code == 8) rec["layer"] = val
    else if (code == 7) rec["style"] = val
    else if (code == 40) rec["h"] = val
    else if (code == 41) rec["wf"] = val
    else if (code == 50) rec["rot"] = val
    else if (code == 72) rec["ha"] = val
    else if (code == 73) rec["va"] = val
    else if (code == 1) rec["t"] = val
    else if (code == 10) rec["x10"] = val
    else if (code == 20) rec["y10"] = val
    else if (code == 11) rec["x11"] = val
    else if (code == 21) rec["y11"] = val
    else if (code == 62) rec["col"] = val
}
