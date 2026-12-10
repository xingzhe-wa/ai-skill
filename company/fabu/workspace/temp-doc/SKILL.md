---
name: temp-doc
description: 把「独立解析场景」的产出文档（上手地图、架构 / 链路解析、排查报告、调研结论、推演总纲、子代理侦察底稿等）落到 workspace 根的 docs/ 目录并登记索引。不适用于 coding 过程中的分析文件与需求分析文件（那些跟功能分支走仓内 docs/specs/ 或 doc/）。触发：用户说「放到 docs」「落地文档」「提交到 temp_doc」「/temp-doc」，或一次独立解析任务收尾产出了文档时主动执行。
---

# temp-doc（名字沿用，行为已改：落 workspace/docs/，不再进任何仓库分支）

## 一句话

独立解析产出的文档 → `~/users/wuan/workspace/docs/<主题>/YYYYMMDD-NN-<slug>.md` → 在**本主题的** `docs/<主题>/INDEX.md` 登记一行。docs/ 根下不放索引。
不切分支、不建 worktree、不 push。workspace 根不是 git 仓，docs/ 就是普通目录。

用户 2026-09-23 改的约定：之前进各仓 `temp/temp_doc` 分支的存量不用管，新文档一律走这里。
用户 2026-09-29 再改：索引跟主题走（`docs/<主题>/INDEX.md`），不再有 `docs/INDEX.md` 总索引；主题自己已有总纲兼目录（如 fms-solace-handlers 的 00 总纲 + 导航页）时不建 INDEX。

## 适用 / 不适用

| 放 | 不放 |
|---|---|
| 上手地图、模块 / 链路解析、排查报告、调研结论、对比评估、推演总纲、子代理侦察底稿 | coding 过程中的分析文件、需求分析文件（走仓内 `docs/specs/` 或 `doc/`，跟功能分支） |
| 与解析文档配套的 html / 图 | 代码、配置、测试、任何会进某个仓 master 的东西 |

## 目录结构

```
workspace/docs/
└── <主题>/                  # 一次独立解析任务 = 一个主题目录，小写短横线，如 simtest、fms-server-onboarding
    ├── INDEX.md                # 本主题索引，每份文档一行（主题有总纲兼目录时可省）
    ├── YYYYMMDD-NN-<slug>.md   # 正式文档；NN 是主题内阅读顺序（00 总纲、01.. 分篇）
    ├── recon/                  # 子代理侦察底稿（原始报告，带 文件:行号），按仓命名
    │   └── YYYYMMDD-<repo>.md
    └── assets/                 # 配套 html / 图（可选）
```

- 主题目录名一旦定下不改；同一主题跨天续写时日期用当天，NN 接着排。
- 草稿只写 scratchpad，定稿后 `cp` 进 docs/；不要在任何项目仓目录留副本。

## 流程

1. **定主题与序号**：看 `docs/<主题>/INDEX.md` 已到 NN 几，接着排。主题不存在就 `mkdir -p docs/<主题>/recon`。
2. **落文件**：`cp` 定稿到目标路径；侦察底稿进 `recon/`。
3. **敏感信息扫描**：`grep -nE 'PRIVATE KEY|JWT_SECRET=|password=|passwd=|PASSWD="[^<]' docs/<主题>/*.md docs/<主题>/recon/*.md`。文档里作为「模式词」列出的属误报，真值必须替换成 `<已脱敏>` 再落盘（子代理底稿常原样抄出脚本里的明文口令，重点查）。
4. **登记索引**：在 `docs/<主题>/INDEX.md` 追加一行：`- YYYYMMDD | NN | [<标题>](<文件名>) — <一句话>`（链接相对本主题目录）。底稿也登记，前缀 `recon`。新主题首次落文档时建这个文件。
5. **汇报**：给出绝对路径列表；VS Code 里直接点开。

## INDEX.md 格式

`docs/simtest/INDEX.md`：

```markdown
# simtest — 飞步仿真测试体系推演（2026-09-23 起） · 索引

- 20260923 | 00 | [总纲：定框架 + 全景图](20260923-00-framework.md) — 终点、分层图、两条路径、四步计划
- 20260923 | recon | [integration_test 侦察底稿](recon/20260923-integration_test.md) — 子代理原始报告
```

## 编码：交付给人的 HTML 必须是完整 UTF-8 文档

Artifact 发布用的是**片段**（无 DOCTYPE / html / head / body，由平台包一层 charset）。这种片段直接存盘给人在 Windows 浏览器里打开会按 GBK 解析，中文全部乱码（用户 2026-09-03 踩过）。

凡是**发给用户或落进 docs/ 的 HTML**，一律完整文档：

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>…</title> <style>…</style>
</head>
<body> …正文… </body>
</html>
```

片段留在 scratchpad 只给 Artifact 用。Markdown 保持 UTF-8 无 BOM。交付前 `file -bi <文件>` 确认 `charset=utf-8`，HTML 再 `head -c 200` 看到 `<meta charset="utf-8">`。

## 红线

- 不进任何仓库分支、不建 worktree、不 push；docs/ 是 workspace 根的普通目录。
- 不在项目仓目录（`doc/`、`docs/`、`temp_doc/`）留副本。
- 新文档不登记本主题 INDEX.md 不算落地（主题有总纲兼目录的，登记进总纲）。
- 不在 docs/ 根下建索引或散放文件。
