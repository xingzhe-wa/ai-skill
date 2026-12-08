#!/bin/zsh
# 按 refs/runbook.md 的步骤, 在一个空目录里把全流程跑一遍, 用来验证文档能照着跑通.
# 任何一步失败立即停止 (set -e), 不带着错往下跑.
#
# 两种用法:
#   drill.sh --check
#       只检查环境(几秒): 脚本语法、本机工具、环境变量. 开始干活前先跑这个.
#
#   drill.sh <空工作目录> <旧标签> <新标签> <旧jsonl> <新jsonl> <旧tsv> <新tsv> [旧gs] [新gs] [旧accept] [新accept]
#       在空目录里跑全流程. tsv = dxf_text.awk 的产物(要跑 2 分钟, 演练时直接用现成的).
#       gs / accept 可选: 给了就跳过 18 分钟的全图搜索, 复用已有的搜索结果和白名单, 把"合并 → 比对 → 交付"也跑通.
set -e
SK=/Users/wa/.zcode/skills/cad-stop-census
PY=/Users/wa/fabu/code/hdmap_service/.venv/bin/python
PYX=/Users/wa/fabu/code/.dwgwork/stopcmp/.venv/bin/python

# ---------------------------------------------------------------- --check: 只查环境
if [ "$1" = "--check" ]; then
  fail=0
  bad=$(for f in "$SK"/scripts/*.py; do "$PY" -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$f" 2>&1 | tail -1; done)
  if [ -n "$bad" ]; then print "脚本语法有问题:"; print "$bad"; fail=1; else print "脚本语法: 全部通过 ($(ls "$SK"/scripts/*.py | wc -l | tr -d ' ') 个)"; fi
  for t in dwg2dxf; do
    if command -v $t > /dev/null; then print "工具 $t: 有"; else print "工具 $t: !! 没装 (brew install libredwg)"; fail=1; fi
  done
  if [ -x /Users/wa/fabu/code/.dwgwork/dxf2raw ]; then print "工具 dxf2raw: 有"; else print "工具 dxf2raw: !! 没有 /Users/wa/fabu/code/.dwgwork/dxf2raw"; fail=1; fi
  if [ -x "$PY" ]; then
    miss=$("$PY" -c "
import importlib
for m in ('shapely', 'numpy', 'matplotlib'):
    try: importlib.import_module(m)
    except Exception: print(m)")
    if [ -z "$miss" ]; then print "Python 依赖(shapely/numpy/matplotlib): 有"; else print "Python 依赖: !! 缺 $miss"; fail=1; fi
  else print "Python: !! 没有 $PY"; fail=1; fi
  if [ -x "$PYX" ]; then
    miss=$("$PYX" -c "
import importlib
for m in ('openpyxl', 'formulas'):
    try: importlib.import_module(m)
    except Exception: print(m)")
    if [ -z "$miss" ]; then print "Excel 依赖(openpyxl/formulas): 有"; else print "Excel 依赖: !! 缺 $miss  (uv pip install --python $PYX openpyxl formulas)"; fail=1; fi
  else print "Excel 的 Python: !! 没有 $PYX"; fail=1; fi
  if (cd /Users/wa/fabu/code/hdmap_service && git rev-parse --verify -q feat/tuas-landmarks > /dev/null); then
    print "识别规则分支 hdmap_service@feat/tuas-landmarks: 有"
  else print "识别规则分支: !! hdmap_service 里没有 feat/tuas-landmarks"; fail=1; fi
  print ""
  print "环境变量 (不设也能查, 只是提醒):"
  print "  STOPCMP_ROOT=${STOPCMP_ROOT:-(未设, 脚本会用自己所在的上一级目录)}"
  print "  STOPCMP_OLD=${STOPCMP_OLD:-(未设, 默认 v15)}   STOPCMP_NEW=${STOPCMP_NEW:-(未设, 默认 v16)}"
  n=$(env | grep -c "^STOPCMP_JSONL_" || true)
  if [ "$n" = "0" ]; then print "  STOPCMP_JSONL_*: 未设 —— 目检那一步会断, 记得设 (见 runbook 第 0 节)"; else env | grep "^STOPCMP_JSONL_" | sed 's/^/  /'; fi
  [ $fail = 0 ] && print "环境检查通过" || print "环境检查不通过, 上面标 !! 的要先解决"
  exit $fail
fi

# ---------------------------------------------------------------- 全流程演练
W=$1; OLD=$2; NEW=$3; J_OLD=$4; J_NEW=$5; T_OLD=$6; T_NEW=$7; GS_OLD=$8; GS_NEW=$9; ACC_OLD=${10}; ACC_NEW=${11}
if [ -z "$T_NEW" ]; then print "$0: 参数不够. 用法见文件开头, 或先用 --check 检查环境"; exit 1; fi

rm -rf "$W"; mkdir -p "$W/$NEW"; cp -R "$SK/scripts" "$W/scripts"; rm -rf "$W/scripts/__pycache__"
cd "$W"

step() { print; print "=== $1 ==="; }

step "第 0 步 环境变量"
# 和 runbook 第 0 节一致: 实体文件的位置靠环境变量告诉脚本, 设一次全程生效
export STOPCMP_ROOT=$W STOPCMP_OLD=$OLD STOPCMP_NEW=$NEW
export STOPCMP_JSONL_$OLD=$J_OLD STOPCMP_JSONL_$NEW=$J_NEW
export STOPCMP_SRC_FILE="旧图.dwg|新图.dwg" STOPCMP_SRC_MD5="oldmd5|newmd5"
print "STOPCMP_ROOT=$STOPCMP_ROOT  OLD=$OLD  NEW=$NEW"
print "STOPCMP_JSONL_$OLD=$J_OLD"
print "STOPCMP_JSONL_$NEW=$J_NEW"
# 两个变量都设上了吗 (zsh 里拼变量名容易写错, 这里直接查环境)
env | grep -c "^STOPCMP_JSONL_" | read n; [ "$n" = "2" ] || { print "!! 实体文件的环境变量没设全"; exit 1; }

step "第 2 步 盘点"
$PY scripts/inventory.py "$J_OLD" "out/inv_$OLD.json"
$PY scripts/inventory.py "$J_NEW" "out/inv_$NEW.json"

step "第 3 步 导出识别规则"
for t in $OLD $NEW; do
  mkdir -p "tool_$t"
  (cd /Users/wa/fabu/code/hdmap_service && git archive feat/tuas-landmarks tools/tuas_cad_markers | tar -x -C "$W/tool_$t")
done
print "已导出 tool_$OLD tool_$NEW"

step "第 4 步 A 路"
$PY scripts/stop_boards.py "$W/tool_$OLD/tools/tuas_cad_markers" "$J_OLD" "out/boards_$OLD.json" "out/boards_$OLD.geojson" 2>&1 | grep label_board
$PY scripts/stop_boards.py "$W/tool_$NEW/tools/tuas_cad_markers" "$J_NEW" "out/boards_$NEW.json" "out/boards_$NEW.geojson" 2>&1 | grep label_board

step "第 4 步 B 路"
$PY scripts/scan_stop.py "$J_OLD" "out/scan_$OLD.json"
$PY scripts/scan_stop.py "$J_NEW" "out/scan_$NEW.json"
cp "$T_OLD" "out/text_$OLD.tsv"; cp "$T_NEW" "out/text_$NEW.tsv"

if [ -n "$GS_OLD" ]; then
  step "第 4 步 C 路 (演练: 复用已有搜索结果)"
  cp "$GS_OLD" "out/gs_$OLD.json"; cp "$GS_NEW" "out/gs_$NEW.json"
  $PY scripts/build_stops.py $OLD | tail -1
  $PY scripts/build_stops.py $NEW | tail -1
else
  print; print "(未提供搜索结果: 到 A、B 两路为止)"
  $PY scripts/build_stops.py $OLD | tail -1
  $PY scripts/build_stops.py $NEW | tail -1
  exit 0
fi

step "第 5 步 目检材料"
for t in $OLD $NEW; do
  $PY scripts/review_clusters.py $t "out/img/rev_$t" --visible-only --cluster 30 --per-page 24 > "out/rev_${t}_report.txt" 2>&1
  print "$t: $(sed -n '2p' "out/rev_${t}_report.txt")  页数 $(ls out/img | grep -c "rev_${t}_p.*png")"
done

step "第 5 步 白名单"
if [ -n "$ACC_OLD" ] && [ -n "$ACC_NEW" ]; then
  cp "$ACC_OLD" "out/accept_$OLD.json"; cp "$ACC_NEW" "out/accept_$NEW.json"
  # 上次白名单里的 list 路径指向旧目录, 改成演练目录里新生成的那份(簇号按同样的算法、同样的顺序, 应当一致)
  for t in $OLD $NEW; do
    $PY - "$t" <<'EOF'
import json, sys
t = sys.argv[1]
p = "out/accept_%s.json" % t
a = json.load(open(p)); a["list"] = "%s/out/img/rev_%s_list.json" % (__import__("os").environ["STOPCMP_ROOT"], t)
json.dump(a, open(p, "w"), ensure_ascii=False, indent=1)
EOF
  done
  print "已放入两版的白名单"
else
  print "(未提供白名单: 清单里只有 A、B 两路)"
fi

step "第 6 步 合并出清单"
$PY scripts/build_stops.py $OLD
$PY scripts/build_stops.py $NEW

step "第 7 步 比对"
$PY scripts/compare_stops.py | head -1

step "第 8 步 交付"
$PYX scripts/make_excel.py "deliver/STOP_${OLD}_vs_${NEW}.xlsx" "deliver/stop_elements_${NEW}.csv"
$PYX scripts/xlsx_cache.py "deliver/STOP_${OLD}_vs_${NEW}.xlsx" 2>&1 | tail -2
$PYX scripts/verify_outputs.py "deliver/STOP_${OLD}_vs_${NEW}.xlsx" "deliver/stop_elements_${NEW}.csv"

print; print "演练通过. 目录内容:"; ls; print "deliver/:"; ls deliver
