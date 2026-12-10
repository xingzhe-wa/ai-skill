# CAD 回显（数据 → 前端渲染）自检规范

适用：任何"从 CAD/外部图纸提取几何，经数据文件下发，由前端按家族渲染"的改动（tuas 地标是第一个实例）。
目标：同一家族在任何位置的渲染表现一致；数据推送前每条规则都有可执行的门禁，不靠目检兜底。
来源：2026-09-16 ～ 09-18 tuas 地标六轮客户目检问题的复盘（每条规则对应至少一次真实事故）。

## 1. 交付前必跑（顺序固定，任何一步失败不得推送）

| 步骤 | 命令（tuas 实例） | 通过标准 |
|---|---|---|
| 1 重生成 | `uv run python -m cad_extract.glyph_boxes` → `uv run python -m cad_extract.deliverable` → `uv run python gen_scene_elements.py …` | 三步成功，打印的家族计数与预期一致 |
| 2 审计 | `uv run python -m cad_extract.audit`（车道对齐项需先 `lane_center --dump <ecs>` 拉快照，否则该项 skipped） | `AUDIT OK`；`out/qa/audit.md` 附进总结文档 |
| 3 单测 | 工具 `pytest tests -o addopts=`；服务侧 `pytest tests/unit/hdmapecs/test_port_tuas_scene_elements.py` | 全绿（含体积门禁、零填充门禁、审计门禁） |
| 4 目检图 | 对客户反馈过的每个位置 + 每家族随机 4 个单元绘图（`out/qa/*.png`） | 与 CAD 截图逐块对照，图存档并在文档里引用 |
| 5 端到端 | B 机重建镜像 → fms-server 拉 `GetStaticMap` 成功 → 前端目检 | 用户确认 |

## 2. 规则（每条 = 事故 + 检测 + 修法）

| # | 规则 | 曾经的事故 | 检测（自动） | 修法 |
|---|---|---|---|---|
| R1 | **一族一表现**：同家族在数据侧只允许一种 fill/颜色/线宽规则，集中在一张常量表（`FAMILY_STYLE` + `audit.FAMILY_RULES`）；新家族未登记即失败 | 南排 chevron 灰、北排白；Y 编号灰看不清 | `audit_geojson` 颜色集合、`audit_scene_elements` 颜色分布 | 在 `FAMILY_STYLE` 指定颜色；或在 `FAMILY_RULES.colours` 列出允许的 CAD 原色 |
| R2 | **描边家族零填充**：字形/轮廓类家族（编号牌、序号、chevron、Y 编号、黄色标记、照明灯）交付的每个要素都是描边环，生成侧 `boundaryFill=false` | 未闭合的框被膨胀后只留外圈，整块实心灰块 | `audit`（geojson 无 `line`、无填充；scene 零填充）+ `test_outline_families_have_no_solid_fills` | 闭合判定用相对容差（≤ max(2 cm, 路径长 5%)）；开放笔画按 1 cm 细环交付，不交给生成侧膨胀 |
| R3 | **不重复交付**：同家族单元外接框重叠 ≥ 80% 视为重复；几何完全相同的要素只留一条 | CAD 把框线画两遍，同一块牌交付 2–4 份，轮廓叠画发虚 | `audit` dup units / dup feats；`deliverable` 按几何去重 | `find_rect_boxes` 去重（1 cm）+ 重叠 80% 合并；`_dedup_prims` |
| R4 | **单元完整**：Σ 交付笔画长 / 候选笔画长 ∈ [0.85, 1.05]（碎段按设计丢弃不计） | 字形被丢一半、"1" 只剩一个点；两个家族抓同一块框，去重后一方缺框 | `audit_coverage`（要素属性 `raw_len_m`/`stroke_len_m`） | 家族尺寸区间不重叠；`MIN_STROKE_M`/`max_features` 只丢碎段 |
| R5 | **来源完整**：某类元素在个别位置缺失时，先扫该窗口**全部图层/颜色/可见性**，再决定加来源；隐藏图层（`visible_by_default=false`）不取 | S212 的 chevron 在 `A-_DETA----_E`；黄色标记误取了关闭图层 `C-_PAINTPM_OL-` | 单元数与 CAD 块数对照（如南排 95+4 列）；越界检查（新增单元必须落在预期区域） | 来源表（`CHEVRON_SOURCES`、`GLYPH_STROKE_LAYERS`）加条目并写明理由 |
| R6 | **体积对照消费者**：真实序列化字节 ≤ 预算（fms-server 默认 4 MiB → 预算 3 MiB） | 5.1 MB `RESOURCE_EXHAUSTED` | `test_scene_elements_serialized_size_within_consumer_budget`、`audit` proto 行 | 见铁律 4.5 超限处理顺序（闭合环不膨胀 → 去缺省字段 → shapely 简化 ≤ 0.1 m） |
| R8 | **单元尺寸区间**：每个家族登记外接框长边区间（`audit.SIZE_RANGES`），越界 = 抓错东西或与底图尺度不符 | 误把 1.0 m 小框当编号牌 | `audit_geojson` size_violations | 调家族尺寸区间，两族不得重叠 |
| R9 | **跨家族不重叠**：不同家族单元外接框重叠 ≥ 50% 即失败 | 同一小框被编号牌与序号两族各抓一次，去重后一方缺框 | `audit_geojson` `_cross_family_overlaps` | 尺寸/图层区间分开 |
| R10 | **前端对比度与图层顺序**：描边类家族用不透明材质 + ≥ 0.04 m 描边 + 与车道(`4D4F56`)/junction(`5D6067`)都高对比的颜色（白/橙）；地标高度必须在车道箭头之上、停止线之下（`HeightConfigs` 登记） | junction 面上灰色细描边淡出，看起来像被盖住 | 改动 `HeightConfigs`/材质时对照登记表；目检图必须含一块落在 junction 面上的单元 | `glyphMesh` 不透明材质、`GLYPH_OUTLINE_WIDTH` |
| R11 | **与底图对齐**：落在车道内的路面文字单元中心离高精地图车道中轴 ≤ 0.2 m；偏差在 0.2–1.5 m 且框横跨车道的按配方平移（`recipes/lane_center.json`，入库可重放） | CAD 与高精地图车道差 0.3–1.2 m，编号看起来不居中 | `audit_lane_center`（需 `lane_center --dump` 的车道快照，无快照记 skipped） | `cad_extract/lane_center.py` |
| R12 | **去重只认精确重复**：基元去重键用 1 mm 端点；任何"容差去重"都要先证明不会吃掉细分曲线的相邻小段 | 1 cm 网格去重把圆弧小段当重复删掉，P 缺半边，而覆盖率审计的分母在去重之后所以没报 | 回归测试 `test_dedup_keeps_finely_subdivided_arcs_intact`；R4 的分母必须取自去重前的候选 | `PRIM_DEDUP_TOL_M = 0.001` |
| R13 | **不悬在图外**：单元中心离高精地图脚印（车道/路口/堆场/物体/POI）≤ 30 m，照明灯同样适用（2026-09-28 起不豁免）；"只该贴着某类面"的家族按那类面判更严的阈值（远离 chevron 的编号框离车道面 ≤ 5 m；车道标线类如箭头必须在路面上：面积 ≥ 50% 在车道/路口面上或中心离路面 ≤ 1 m）；服务端忽略区（外扩 100 m）交给既有规则 | 码头岸线北侧黑底上悬着 `W`/`STRIPS`/`AHEAD` 牌、远处的照明灯；箱区里成片的编号框；CAD 比高精地图多画了车道，多出来的箭头落在黑底上 | `audit_map_proximity`（需 `lane_center --dump` 的脚印快照，无快照记 skipped） | `cad_extract/map_proximity.py` → `recipes/far_from_map.json` |
| R14 | **面里的大标识填满所属面**：整块占一个路口面的标识（禁停区田字），CAD 框占该面 ≥ 45% 时填满该面（离面边 0.2 m），横跨车道的方向以平行车道外沿线为界（路口面常在车道带外多出通往弯道的接口），否则保持 CAD 原样；一处标识必须是一个单元才能整体改；斜放的按自身朝向处理，不得画成轴对齐外接框；一个标识只交付一个外框，CAD 里的内外双框只留一个（别的选区里的外框按外接框重合度 ≥ 0.6 剔除） | 第 13 轮按"离边 1.5 m 居中"缩到 0.7–0.9 倍，客户反馈偏小；斜框被画成外接框并被推走 5 m | `audit_box_fit`（不出面、任何一边再外扩 0.5 m 放不下，区域 = 路口面内缩 ∩ 车道带，与填充同口径） | `cad_extract/no_parking.py` + `cad_extract/box_fit.py` → `recipes/no_parking_fit.json` |
| R15 | **编号类元素以文字交付**：内容（数字/字母）+ 位置 + 样式确定的编号，识别成字符串交付 `name`/`labelSize`/`heading`，前端字体渲染；识别只用可复现的模板（人工标注一次入库）+ 按家族的行形状/白名单约束，认不出的保留轮廓并在报表列出；覆盖率审计跳过文字单元；同一列 / 排的编号按上下文纠正（连号、等差拟合、邻居朝向），但必须有字形证据才改；前端只按朝向旋转、不画镜像，同列编号朝向必须一致 | 把 CAD 炸开的双线字体轮廓当多边形交付：简化粗了字母歪、简化细了笔画残缺，proto 还占 57% | `audit_glyph_text`（文字单元只剩 1 个外框、字高 0.2–1.6 m、列出轮廓交付的单元、`rotation_outliers` 同列前后邻居朝向一致而自己不同的为 0）+ 目检清单 `out/qa/glyph_ocr_*.png` | `cad_extract/glyph_ocr.py` → `recipes/glyph_templates.json`、`recipes/glyph_text.json` |
| R16 | **路面文字按前端真实字宽排版，不得互相重叠**：CAD 文字的字宽由字体与压窄系数决定，前端只吃字高、按自带字母图集等比排字；生成侧按前端字母图集（fms-display `letter.json`）算渲染宽度，同朝向字框相交时整块统一缩小、位置不动 | CAD 按车道各画一份却用标准宽字（AHEAD 2.5 m 高 7.8 m 宽压在相邻车道上），只按字高下发 | `audit_scene_elements` 的 `road_text_overlaps` 为 0 | `gen_scene_elements.fit_road_text` |
| R7 | **分流兼容**：前端按前缀分流（`cad_marker/*`），新 group 值必须先发前端再发数据 | — | 部署顺序写在总结文档 | 老数据仍命中前缀匹配 |

## 3. 判定方式（可观察）

总结文档"测试与自检"表里必须出现：审计表（按家族）、`AUDIT OK`、三组单测计数、目检图路径、体积与余量。缺任何一项 = 未完成，不得申请推送。

## 4. 新增家族的最小动作

1. 识别器输出 `cad.unit_id`/`bbox`/`raw_len_m`/`stroke_len_m`，全部按描边环交付；
2. `FAMILY_STYLE` 定 group 后缀与颜色；`audit.FAMILY_RULES` 登记表现与允许颜色；
3. 家族尺寸/图层区间与既有家族不重叠（R4）；
4. 跑第 1 节五步。

| R17 | **字形模板按家族隔离，加模板后对其他家族做逐单元回归**：不同字号的同名字形形似而不同（EF 牌 2.35 m vs 车道号牌 0.5 m），限定家族的模板只能被该家族使用；新增任何模板后，逐单元比对其他家族的识别结果与新增前一致 | 给 EF 牌补 `8` 模板后全局共用，28 块车道号牌原本认对的 `0` 被读成 `8`（W200→W208、2W0505→2W0585） | 单测 `test_ef_templates_are_not_shared_with_lane_boards` + 回归比对（`glyph_text.json` 新旧逐单元 diff = 0） | `cad_extract/glyph_ocr.py`（`templates_for`、模板 `family` 字段） |
| R18 | **同一位置的新旧两种交付只能留一种**：新图重画的标记改为文字交付后，旧图同位置的几何版本必须剔除，否则叠画；判定按形状（长宽比）+ 与新交付框的重叠，不写死编号 | EF 标签改为灰框 + 文字后，V1.5 的 20 块橙色几何标签仍在同一位置，审计报 20 对跨家族外接框重叠 | `audit_geojson` 的跨家族外接框重叠为 0；去重数与人工核对的旧标签数一致（20） | `cad_extract/ef_labels.py`（`drop_superseded_marks`） |
| R19 | **按 CAD 原貌核对，不靠归纳定判据；核对脚本、核对图自己也要先验证**：一个标记的"应取范围"要用它的几何/物理事实（竖线从槽底画起、斜线中点过圆心），不要用"看了一组像 7 条"去推全排；核对取没取对时按 CAD 句柄比，不按坐标取整比。数"有多少个"之前先确认它是不是在 CAD 里重复绘制（同一几何两个句柄），范围判断同时写上界和下界，图上看到"多了/少了"先用数据查询确认 | 竖线先报 159、后报"误杀 6 条共 156"，都是核对脚本取整的假象；"每 7 条一组"在特殊尺寸的泊位上不成立；第 28 轮把画了两遍的横帽数成 240 条边框条带（去重 200，实为 208），核对脚本的"下沿在槽底范围"只写了下界，并排小图里把 CAD 面板的弧线记成"改后多出来的"（数据查询两次否定） | 单测按句柄断言取/舍清单（`test_long_lines_outside_strips_keep_the_floor_rule`、`test_a_berth_strip_is_two_continuous_lines_from_the_floor_to_the_tip`）；圆心重建后叠加 CAD 原图核对；核对图一张一张看到足够大 | `spike_lines.py`（`FOOT_Y`/`HEAD_Y`）、`rail_labels.py`（`_split_slash`） |
| R20 | **本来就是线的标记按线交付，不膨胀成填充面**：开线走膨胀通道会多出封口、比原线粗，而且产物里没有"细长填充面"的先例、display 上效果无法离线验证；两端点直接进 `boundary`（补闭合点，点数 < 3 会被跳过）、`boundaryFill=false`，由 display 的描边通道画线。弧不交给串线/简化，按圆心 + 半径重建 | 禁止圆被串线切碎后简化成歪多边形、斜线膨胀后带封口（客户：有小误差）；竖线若走膨胀是产物里第一例 | 审计 `outline_lines` 风格（允许开线、不许填充），两个线家族膨胀面数 = 0；`POLYLINE_FAMILIES` 单测 | `gen_scene_elements.py`（`POLYLINE_FAMILIES`）、`rail_labels.py`（`_circle_rings`） |
| R21 | **线类标记按它在 CAD 里的完整构成交付，交付后查"标记主体上还剩多少旧几何"**：一个标记在 CAD 里可能由多段拼成（实线边每米一段、虚线边、尖头内收段、横帽），只交付其中最长的线，其余仍走旧家族的碎段通道，display 上就是"一根长线 + 一串碎块"；定位用标记自身的结构（边框条带 = 相距 0.16–0.19 m、都从槽底画到泊位顶边的两条平行线 + 中间一列虚线），不拿"最长的那根"或容易缺的附属件（横帽）当锚。旧家族轮廓多边形里串进来的那段线要裁掉；被取代的笔画记 `cad.superseded_len_m`，审计 R6 不把它算丢 | 第 27 轮只收了 ≥ 15 m 的长线（止于车道分隔横线），没查残留就交付：208 条条带的主体上留着 307 个旧碎段，虚线边和没有长线的条带整条缺失，客户再次截图"尖三角右端的边框线还是断的"；第一版清理后尖头处仍有 125 个跨在两条线上的细框、139 个屋顶轮廓带竖边 | 按位置统计"线两侧 0.25 m 内、线两端之间的旧要素"（307 → 0；裁剪后线顶端以下重叠 > 0.3 m 的为 0）；按 CAD 句柄对账：条带两边列的线段每段恰好被一条线认领；叠加 CAD 原图分区域出改前/改后图 | `spike_lines.py`（`find_strips`、`drop_superseded_spikes`、`_clip_leg`）、`audit.py`（R6 的 `superseded_len_m`） |
