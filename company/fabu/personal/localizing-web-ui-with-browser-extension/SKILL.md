---
name: localizing-web-ui-with-browser-extension
description: Use when an internal or customer-delivered web app has a hardcoded-English UI with no i18n framework and someone wants a Chinese (or other language) UI without touching the app's source code, build, or branches — e.g. "做个插件把界面翻成中文", "不能侵入源码", "客户不要中文但我们自己要看".
---

# 用浏览器插件做非侵入式界面本地化

## Overview

把翻译放在浏览器一侧：Chrome MV3 内容脚本按**本地字典**替换 DOM 文本，字典从应用**部署分支的源码**抽取并人工翻译。零网络请求、零源码改动、一键恢复英文。核心原则：**字典是静态交付物，源码分支是唯一驱动源，真实页面是唯一验收标准。**

## When to Use

- 应用没有 i18n 框架、文案全是字面量，且**不允许/不值得**改源码（客户仓、私有分支合并成本高）。
- 用户担心“在线翻译 API 超时”或数据出境：本方法本来就不联网。
- 不适用：应用已有 i18n（直接补语言包）；文字主要画在 canvas/WebGL 里（DOM 替换够不到）。

## 步骤（先量化，再动手）

1. **量化**：用 `templates/tools/extract-strings.mjs --repo <仓> --branch <部署分支>` 抽取，报告条数与词数后再给方案；读源码只用 `git show <branch>:<file>`，**不 checkout、不扫工作区**。
2. **建独立目录**（不进应用仓），复制 `templates/`：`extension/`（manifest、content.js、popup、dict）+ `tools/`。改 manifest 的域名占位符。
3. **翻字典** `dict/zh-CN.json`，四层结构，匹配顺序固定：
   | 层 | 作用 | 例 |
   |---|---|---|
   | `exact` | 整段精确匹配（先于 skip） | `"Sign In": "登录"`，含大写按钮词 `"POWER": "电源"` |
   | 冒号/星号变体 | 自动处理 `Foo:`、`*Foo` | 不用单独写 |
   | `patterns` + `vars` | 带变量模板，`$1` 回填，`${VAR:x}` 查表 | `^Total:\s*(\d+)$ → 总数：$1` |
   | `antd` | 组件库内置文案 | `Today`、`/ page` |
   | `skip` | 车号、枚举、版本号、小写标识符 | `^(IGV|AGV)\d+$`、`^[A-Z0-9_]{3,}$` |
   `skip` 作用于**整段文本**：`IGV7001` 单独出现才跳过，`IGV7001 RTO Request` 这类混合串由 `patterns` 处理。术语先定表（与同系统的手册/文档一致），再翻；后端返回的数据（报警描述、名称、账号）**不进字典**。
4. **验收** `tools/check-coverage.mjs --base <站点> --pages pages.json`：逐页统计“可见且未翻译的英文”，截中文图；循环“补字典 → 重跑”直到 `untranslated` 只剩数据与枚举。验收过程只打开弹窗不点确认。
5. **交付**：README 写“加载已解压扩展”步骤；工程 CLAUDE.md 写术语表、工作流、已知限制；登记进工程登记簿。
6. **同步**：分支更新后重跑第 1 步，`report.json` 的 `missing/stale` 就是待办；源码改句式要同步 `patterns`。

## 坑表（基线测试里都踩过）

| 现象 | 原因 / 做法 |
|---|---|
| Playwright `--load-extension` 后页面毫无变化、无报错 | **Chrome 137+ 正式版忽略该参数**。验收用 `addInitScript` 注入 content.js + 字典（模板已内置），真实扩展人工“加载已解压”验证 |
| `POWER`/`RTO` 等大写按钮词没翻 | 被 `^[A-Z0-9_]{3,}$` 枚举规则吃掉。`exact` 必须先于 `skip` 判断 |
| `FAULT RESET` 没翻 | 按钮把两个词渲染成两个文本节点。按节点加 `"FAULT"`、`"RESET"` |
| `Total: 172`、`IGV7001 RTO Request` 没翻 | 带变量，走 `patterns`；`$n` 为空要回填空串 |
| 下拉、弹窗、Tooltip 没翻 | antd portal 挂在 `body` 下：Observer 挂 `documentElement`，`characterData/attributes` 一起监听 |
| 首帧英文后变中文 | React 渲染先于替换，是时序不是接口；不要为此引入网络翻译 |
| 关掉插件页面没恢复 | 每个节点记原文（`node.__mark`），关闭时还原；切换后 `location.reload()` 让缓存的 antd 节点同步 |
| 用 Google 页面翻译 | 直接改 DOM 结构会让 React `removeChild` 崩溃，且数据出境；只改 `nodeValue`，不增删节点 |
| 需要账号才能验收 | 弹有头窗口让用户登录并缓存 `storageState`；**不读、不存密码**，仓里的默认账号不拿来登录 |
| 把 mock / 权限脚本 / 画布代码里的字面量当文案 | 抽取时排除 `mock|scripts|Label|BlueprintEditor` 等目录，`isCodeLike` 过滤驼峰、路径、常量 |

## Quick Reference

```bash
node tools/extract-strings.mjs --repo ../app --branch test        # build/en.json, report.json
node tools/check-coverage.mjs --base https://host --pages pages.json  # build/coverage.json, shots/
```

`pages.json` 形如 `[["map", 8000], ["vehicle/overview", 4000]]`；页面内调试 `window.__fmsI18n.miss()`。

## Common Mistakes

- 先写方案不量化条数，或扫当前工作树而不是部署分支。
- 字典一层平铺，没有 skip 规则，结果车号、代码被“翻译”。
- 验收只看截图不看 `untranslated` 列表，或在验收时点了会改状态的确认按钮。
- 术语与团队手册不一致，两边各翻各的。
