# Star-Map 数据格式

一个 JSON 文件描述整张星图。顶层字段：

| 字段 | 必需 | 说明 |
|---|---|---|
| `meta` | 是 | 标题、副标题等展示信息 |
| `types` | 否 | 自定义/覆盖节点类型的名称与配色 |
| `kinds` | 否 | 自定义/覆盖关系类型的名称、颜色、线型 |
| `views` | 否 | 追加视图预设 |
| `snowflake` | 否 | 雪花创作法的北极星与剧情线命名 |
| `residentTypes` | 否 | 剧情线模式底部卡司带的节点类型，默认人物/势力/背景/道具/主题 |
| `arcs` | 否 | 章节/阶段区间，用于时间轴标签与快速定位 |
| `flowTypes` | 否 | 参与「剧情流」编号的节点类型，默认 `["mainline","subplot","quest","event","conflict"]` |
| `nodes` | 是 | 节点数组 |
| `edges` | 是 | 关系数组 |

## meta

```json
"meta": {
  "title": "斗破苍穹 · 乌坦城篇 思维星图",
  "subtitle": "主线 / 支线 / 任务 / 事件 / 矛盾 / 关系网 / 世界观",
  "description": "用于分享的一段话",
  "slug": "doupo-wutan-starmap",   // 导出文件名前缀
  "lang": "zh-CN",
  "timeUnit": "章",                 // 时间轴单位，如 章 / 集 / 话 / 回合
  "timeFormat": "chapter",          // 设为 chapter 时显示为「第 N 章」
  "summary": "一段总览，会出现在导出文件里",
  "caveat": "「本图由记忆整理，章节号为约数」之类的免责说明"
}
```

## nodes

每个节点：

| 字段 | 必需 | 类型 | 说明 |
|---|---|---|---|
| `id` | 是 | string | 唯一短 id，如 `m1` / `ev5` / `ch1` |
| `name` | 是 | string | 显示名 |
| `type` | 是 | string | 见下方类型表 |
| `time` | 强烈建议 | number | 章节号 / 集数 / 时间点，决定排序、时间轴、时序布局 |
| `timeLabel` | 否 | string | 人类可读的时间，如 `约第20—21章`、`全篇`。优先于 `time` 显示 |
| `order` | 否 | number | 覆盖顺序编号（同一节点既想按剧情排在前面，又不想改 time 时用） |
| `summary` | 否 | string | 一两句说明，出现在详情面板与悬浮提示 |
| `beats` | 否 | string[] | 关键节点要点列表 |
| `notes` | 否 | string[] | 写作备注 / 待核对项 |
| `status` | 否 | string | 如 `已完成` / `进行中` / `未解决` / `悬置`，会以高亮标签显示 |
| `weight` | 否 | number | 3–18，控制节点大小与视觉权重 |
| `chapter` / `arc` / `pov` | 否 | string | 附加元信息标签 |

### 节点类型

| type | 默认标签 | 颜色 | 用途 |
|---|---|---|---|
| `mainline` | 主线 | 金 | 主线推进的骨干节点 |
| `subplot` | 支线 | 蓝 | 独立于主干但持续存在的线 |
| `quest` | 任务 | 紫 | 角色的目标、承诺、待办 |
| `event` | 事件 | 绿 | 发生的具体场景/转折 |
| `conflict` | 矛盾 | 红 | 双方不可调和的张力 |
| `character` | 人物 | 白 | 角色 |
| `faction` | 势力 | 黄 | 家族、宗门、组织 |
| `setting` | 背景 | 橙 | 地点、世界观、规则 |
| `item` | 道具 | 青 | 关键物品、功法、技能 |
| `theme` | 主题 | 淡紫 | 反复出现的母题 |

自定义配色：

```json
"types": { "artifact": { "label": "神器", "color": "#f0abfc", "ring": 15, "tier": 3 } }
```

`ring` 是基准半径，`tier` 影响初始环形排布（0 = 最内圈）。

## edges

每条边：

| 字段 | 必需 | 说明 |
|---|---|---|
| `source` | 是 | 起点 id |
| `target` | 是 | 终点 id |
| `kind` | 否 | 关系类型，见下表，默认 `relation` |
| `label` | 否 | 边上的短标签（缩放足够大或被选中时显示） |
| `note` | 否 | 悬浮说明 |
| `weight` | 否 | 线的粗细权重 |

### 关系类型

| kind | 默认标签 | 线型 | 方向 |
|---|---|---|---|
| `main` | 主线推进 | 粗金实线 | 有向 |
| `sub` | 支线展开 | 蓝实线 | 有向 |
| `cause` | 因果 | 绿实线 | 有向 |
| `trigger` | 触发 | 灰点线 | 有向 |
| `quest` | 任务链 | 紫实线 | 有向 |
| `conflict` | 冲突 | 红虚线 | 无向 |
| `belong` | 隶属/归属 | 橙点线 | 有向 |
| `relation` | 人物关系 | 蓝灰实线 | 无向 |

同一对节点之间可以有多条边，引擎会自动把它们弯成扇形分开。

```json
"kinds": { "betray": { "label": "背叛", "color": "#f43f5e", "width": 1.7, "dash": "6 4", "directed": true, "order": 2 } }
```

## arcs

时间轴上的阶段标签，点击即可裁剪到该区间：

```json
"arcs": [ { "label": "陨落与觉醒 (1—6)", "from": 1, "to": 6 } ]
```

## snowflake

`threads` 布局使用这一组字段把数据库结构翻译成作家视图。`logline` 是北极星；`threads` 控制剧情线顺序与显示名，`nodeId` 指向对应的 `subplot` 节点（也可省略 `nodeId`、用 `label` 与节点名匹配），未列出的支线会按节点名称自动补齐。

```json
"snowflake": {
  "logline": "被退婚的废少靠传承重启修炼，在家族商战中翻盘，并立下三年之约。",
  "threads": [
    { "id": "t_main", "label": "主线", "kind": "main" },
    { "id": "t_s1", "nodeId": "s1", "label": "守护线", "kind": "sub" }
  ]
},
"residentTypes": ["character", "faction", "setting", "item", "theme"]
```

在剧情线模式中，横轴只表达时间；情节节点进入所属剧情轨道，常驻资源进入底部卡司带。跨区 `belong` 边默认压暗，选中节点时才点亮，避免 50 多条归属线把主情节淹没。

## views

```json
"views": {
  "yaoLao": {
    "label": "师徒线",
    "apply": {
      "types": ["character", "mainline", "quest", "item", "conflict"],
      "kinds": ["relation", "belong", "cause", "main", "quest"],
      "mode": "force",       // threads | bus | outline | force | time | chain
      "prune": true          // false = 保留被过滤成孤儿的节点
    }
  }
}
```

## 最小可运行示例

```json
{
  "meta": { "title": "示例", "timeUnit": "章", "timeFormat": "chapter" },
  "nodes": [
    { "id": "m1", "name": "开端", "type": "mainline", "time": 1, "summary": "故事从这里开始。", "weight": 12 },
    { "id": "c1", "name": "主角", "type": "character", "time": 1, "summary": "被迫卷入。" },
    { "id": "c2", "name": "反派", "type": "faction", "time": 1, "summary": "推动冲突。" }
  ],
  "edges": [
    { "source": "m1", "target": "c1", "kind": "cause", "label": "卷入" },
    { "source": "c2", "target": "c1", "kind": "conflict", "label": "对立" }
  ]
}
```

构建：

```bash
python3 scripts/build_starmap.py story.json -o story.html --strict --print-summary
```
