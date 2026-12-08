# Runbook：从新版本 DWG 到交付

每条命令都对着脚本的实际参数核对过。`$PY` 是带 shapely / numpy / matplotlib 的 Python（见文末"环境"）。

## 0. 目录与变量约定

```
<工作目录>/
  scripts/        本 skill 的 scripts/ 整个拷过来
  out/            所有中间产物和清单
  <tag>/          每个版本一个目录，放该版的 <tag>.jsonl
```

每个版本起一个标签，如 `v16`、`v17`。所有脚本靠这几个环境变量找文件，**设一次全程生效**：

| 变量 | 含义 | 默认 |
|---|---|---|
| `STOPCMP_ROOT` | 工作目录 | 脚本所在目录的上一级 |
| `STOPCMP_JSONL_<标签>` | 该版本的实体文件（标签大小写都认） | `<工作目录>/<标签>/<标签>.jsonl` |
| `STOPCMP_OLD` / `STOPCMP_NEW` | 比对时的旧版、新版标签 | `v15` / `v16` |
| `STOPCMP_SRC_FILE` / `STOPCMP_SRC_MD5` | 两版 DWG 的文件名、md5，各写成 `旧\|新`，写进 Excel 的说明里 | 空 |

```bash
export STOPCMP_ROOT=<工作目录>
export STOPCMP_OLD=v16  STOPCMP_NEW=v17        # 这次要比的两个版本
export STOPCMP_JSONL_v16=<路径>/v16.jsonl
export STOPCMP_JSONL_v17=<路径>/v17.jsonl
```

`STOPCMP_JSONL_*` **必须设**：目检脚本（`review_clusters.py`）只从这个变量找实体文件，不收命令行参数。其它脚本虽然从命令行收路径，但统一用变量、命令里直接写 `$STOPCMP_JSONL_v17`，省得到某一步断了。

设完先验一下环境：

```bash
zsh scripts/drill.sh --check     # 只检查脚本和环境，不跑提取
```

脚本收到空的或不存在的路径会直接报 `参数有问题: ...`，并提示是哪个变量没设。看到 `IsADirectoryError: '.'` 这种看不懂的错，就是路径变量是空的。

下面用 `<新>`、`<旧>` 代表新旧两版的标签。**凡是写了 `<tag>` 的步骤，新旧两版各跑一遍**——比对要求两版用同一套脚本、同一个口径。

`out/` 里按标签区分的文件：`boards_` `scan_` `text_`（输入）、`gs_`（搜索结果）、`stops_` `hidden_`（清单）、`accept_`（目检白名单）；不分标签的：`compare.json`（比对结果）。改了标签记得先删旧的 `compare.json`。

## 1. 转换（每版约 1 分钟）

```bash
dwg2dxf --as r2018 -y -o <工作目录>/<tag>/<tag>.dxf  "<图纸>.dwg"     # 约 25 秒
/Users/wa/fabu/code/.dwgwork/dxf2raw --split-embedded-objects \
    --input <工作目录>/<tag>/<tag>.dxf --output <工作目录>/<tag>/<tag>.jsonl   # 约 12 秒
```

`--split-embedded-objects` 不能省，否则 MTEXT 的字高读错。日志里 `entities=` 的数量记下来，和上一版比一下。

两版的 DXF 最好用同一个转换器生成。确认办法：用同样的命令重跑一遍旧图，看 md5 是否和当时留下的一致。

## 2. 盘点：这版改了什么（每版约 20 秒）

```bash
$PY scripts/inventory.py <...>/<旧>.jsonl out/inv_<旧>.json
$PY scripts/inventory.py <...>/<新>.jsonl out/inv_<新>.json
```

对比两份结果里的 `layer_counts`（按 `图层|visible=` 累计实体数）：新增的可见图层、消失的图层、实体数骤增骤减的图层。这一步的结论决定范围要不要问用户（见 SKILL.md）。

## 3. 导出识别规则（一次性）

识别规则和字形模板在 `hdmap_service` 仓库的 `feat/tuas-landmarks` 分支，工作区里没有。导出到隔离目录，不动仓库：

```bash
cd /Users/wa/fabu/code/hdmap_service
mkdir -p <工作目录>/tool_<tag>
git archive feat/tuas-landmarks tools/tuas_cad_markers | tar -x -C <工作目录>/tool_<tag>
```

每个标签一份（各自的缓存互不干扰）。

## 4. 三路提取

### A 路：现有识别规则（每版约 0.5–1.5 分钟）

```bash
$PY scripts/stop_boards.py <工作目录>/tool_<tag>/tools/tuas_cad_markers \
    <...>/<tag>.jsonl  out/boards_<tag>.json  out/boards_<tag>.geojson
```

输出 `label_board units=N ... STOP=K`。**把 K 和上一版比**：掉了说明识别规则在新图上失效了（图层改名/换色），C 路就成了必做项。

### B 路：文字实体（每版约 15 秒 + 2 分钟）

```bash
$PY scripts/scan_stop.py <...>/<tag>.jsonl out/scan_<tag>.json          # 约 10 秒
awk -f scripts/dxf_text.awk <...>/<tag>.dxf > out/text_<tag>.tsv        # 约 2 分钟
```

`scan_` 找的是文字内容含目标词的实体（任意图层，含隐藏层）；`text_` 是全部 TEXT 实体的两个定位点，用来算中心。两个都要有。

### C 路：全图字形搜索（一版约 18 分钟，放后台）

```bash
$PY scripts/glyph_search.py <工作目录>/tool_<tag>/tools/tuas_cad_markers \
    <...>/<tag>.jsonl out/gs_<tag>.json > out/gs_<tag>.log 2>&1 &
```

- 分三段（实测，单独跑一版）：聚类约 3 分钟 → 字符匹配约 3.5 分钟 → 排队识别约 11 分钟
- **两版不要同时跑。** 同时跑会互相抢 CPU，各要约 40 分钟，比一前一后跑（共约 36 分钟）还慢
- 每段结束都会落缓存（`gs_<tag>.json.clusters.*.npz` / `.kept.*.pkl` / `.neta.pkl`），中途崩了直接重跑，已完成的段不会重做
- **要重跑必须先删 `out/gs_<tag>.json*`**，否则读到旧结果
- 日志最后一行形如 `STOP 候选去重后 N 个: 约束读法 >= 0.50 的 a 个, 0.30-0.50 的 b 个`。N 通常是几百到一千，其中绝大多数是假阳性，这是正常的

只搜一个小窗口来调试：

```bash
STOP_BBOX=x0,y0,x1,y1 STOP_NET=A $PY scripts/glyph_search.py <tool> <jsonl> out/probe.json
```

输出文件名会带上窗口范围（`out/probe_win_x0_y0_x1_y1.json`），不同窗口不会串缓存。

## 5. 目检 C 路的候选（最花时间的一步）

先生成一版不含搜索结果的清单，给目检脚本当底：

```bash
$PY scripts/build_stops.py <tag>       # 此时还没有 accept_<tag>.json，清单里只有 A、B 两路
```

出目检材料：

```bash
$PY scripts/review_clusters.py <tag> out/img/rev_<tag> --visible-only --cluster 30 --per-page 24 \
    > out/rev_<tag>_report.txt 2>&1
```

- 输出 `out/img/rev_<tag>_p<N>.png`（每页 24 簇）和 `out/img/rev_<tag>_list.json`（簇与候选）
- **一定要把输出重定向到文件**。直接接 `| head` 会提前掐断进程，只出一部分页（2026-11 就这样少出了 3 页，差点漏看）
- `--visible-only` 只列可见图层上的；范围口径如果包含隐藏图层，去掉这个参数

怎么判：

1. 先看文字清单 `_report.txt`。自由读法（`自由读=`）是别的词（W2O7、H2W3、HTHO…）的基本都是车牌/标语误配
2. 再看拼图。真要素是能看清的字样或带框的牌；假的是车牌、标语块、警示牌
3. **坐标以清单为准**，不要从缩略图标题上读数字
4. 拿不准的簇单独放大看：`render_window.py` 把那一小块画出来

写白名单 `out/accept_<tag>.json`：

```json
{
  "list": "<工作目录>/out/img/rev_<tag>_list.json",
  "clusters": [12, 13, 20],
  "drop": [[22, 2]],
  "extra": []
}
```

- `clusters`：目检确认为真的簇号，整簇收
- `drop`：收下的簇里个别要剔除的候选，`[簇号, 簇内序号]`（序号见 `_report.txt`）
- `extra`：搜索漏掉、从实体里手工提取的。格式：

```json
{"handle": "C3CC08", "handles": ["C3CC08"], "layer": "图层名", "visible": true,
 "x": 3841.92, "y": 26546.48, "w": 1.70, "h": 0.80, "rot": 180,
 "kind": "方框牌", "note": "为什么漏了、怎么取的"}
```

**写完白名单回头核对簇号。** 簇号和拼图上的格子的位置容易看串行：2026-11 我两次把标语排的簇号写进了白名单（一次 21 个假候选），都是靠"收录数和预期对不上"才发现的。

两版都比对时，先定旧版的白名单，再对新版做候选级的对齐——新版里落在旧版已接受位置 6 米内的候选，可以沿用判断；剩下的才是真正要看的新增/变化。

## 6. 合并出清单

```bash
$PY scripts/build_stops.py <旧>
$PY scripts/build_stops.py <新>
```

输出三行，逐行看：

- `搜索候选 N 个: 目检接受 a 个, 落在管线方框牌上 b 个, 其余(...) c 个` — `a` 应等于你白名单里的数量
- `在隐藏图层上、不进清单的 h 个` — 这个数要告诉用户
- `清单(可见图层)共 k 个` — 最终数量，按来源分列

清单在 `out/stops_<tag>.json`，隐藏图层上的另存在 `out/hidden_<tag>.json`。

## 7. 比对

```bash
$PY scripts/compare_stops.py
```

输出 `保留 / 新增 / 去掉` 的计数，并列出每一项新增、去掉。**每一项新增和去掉都要看图确认**：

- 新增项离某个去掉项很近（几十米内）：多半是挪了位置或重画
- 同类要素在同一位置两版数量不同：确认是画了还是删了，不是搜索漏了（2026-11 新版有一对双连排小牌，搜索只抓到左边那块，右边那块是看图才发现漏的）

## 8. 交付

```bash
$PY_VENV/scripts/make_excel.py <交付.xlsx> <交付.csv>
$PY_VENV/scripts/xlsx_cache.py <交付.xlsx>
$PY_VENV/scripts/verify_outputs.py <交付.xlsx> <交付.csv>      # 退出码非 0 就不能交付
```

`make_excel.py` 的来源说明从环境变量取，写成交付前的最后一步：

```bash
export STOPCMP_SRC_FILE="<旧文件名>|<新文件名>"
export STOPCMP_SRC_MD5="<旧md5>|<新md5>"
```

产物：
- `<交付>.csv`：只有 `index,x,y`，新版清单
- `<交付>.xlsx`：sheet「`<新版>清单`」（序号、X、Y）+ sheet「增量对比」（统计 + 逐项明细）
- 旧版的 CSV 另外从 `out/stops_<旧>.json` 写一份，格式相同

**改了任何脚本之后，从第 6 步起重跑到第 8 步。** 不要只重跑改过的那个。

## 排查用的两个脚本

某个位置为什么是这个结果、这里到底画了什么：

```bash
$PY scripts/window.py <...>/<tag>.jsonl <x0> <y0> <x1> <y1> [--detail] [--layer 图层名子串]
```
列出窗口内的实体，按（类型、图层、颜色、块名、是否可见）汇总。

```bash
$PY scripts/render_window.py <工作目录>/tool_<tag>/tools/tuas_cad_markers \
    <...>/<tag>.jsonl <x0> <y0> <x1> <y1> <输出.png> [--ppm 40] [--hidden] [--marks m.json]
```
把窗口画成图。`--hidden` 把隐藏图层画成浅色虚线；`--marks` 叠加标记点（JSON 列表，每项 `x`、`y`，可选 `label`、`box`）。第一次跑某个 `<tag>` 会建几何缓存（约 1 分钟，之后秒出）。

## 环境

| 用途 | 用什么 |
|---|---|
| 转换 DWG | Homebrew LibreDWG：`dwg2dxf`（本机已装，不需要 docker） |
| DXF → 实体文件 | `/Users/wa/fabu/code/.dwgwork/dxf2raw` |
| `$PY`：A、B、C 路，目检，清单，比对 | `/Users/wa/fabu/code/hdmap_service/.venv/bin/python`（Python 3.8） |
| `$PY_VENV`：Excel | 任一装了 `openpyxl` + `formulas` 的 venv，如 `uv venv --python 3.12 && uv pip install openpyxl formulas` |

本机没有 LibreOffice，所以 Excel 公式不能用 xlsx 技能里的 `recalc.py` 重算；`xlsx_cache.py` 用 `formulas` 库做同一件事。

## 代码里防住的坑（改脚本时别改回去）

- 建输出目录要在脚本**一开头**做：除了最终结果，中间缓存也会写盘，建晚了缓存那一步就崩
- `cad_extract.source.iter_records()` 直接产出 `(序号, 记录)`，外面**不要**再套 `enumerate`
- `write_fc()` 只能往它自己的 `out/` 里写，别的地方用 `shutil.copy`
- HATCH 的每个环要单独算一个基元，否则一个实心词只剩面积最大的那个字母
- 不要"剔除贯穿整块的长线"——轮廓字母自己的长边（T 的横杠、P 的竖干）会被当成外框线删掉
- 比对结果里的键名 `v15` / `v16` 是"旧版/新版"的字段名，和标签无关
