# 模板说明

复制到新工程目录后替换占位符：

| 占位符 | 位置 | 含义 |
|---|---|---|
| `<APP>` | manifest.json、popup.html | 应用名，用于插件标题 |
| `<APP_HOST>` | manifest.json | 站点域名，如 `test.example.com`（可多条） |
| `<APP_HOST_REGEX>` | popup.js | 判断当前标签页是否为目标站点的正则 |
| `<app-repo>` | tools/extract-strings.mjs | 应用源码仓相对路径（也可用 `--repo` 传入） |
| `<app-host>` | tools/check-coverage.mjs | 验收站点（也可用 `--base` 传入） |

- `extension/dict/zh-CN.json` 是骨架：`antd` 层已完整，`exact/patterns/vars/skip` 只留示例，按应用重填。
- `content.js` 不含任何应用专属逻辑，一般不需要改；调试接口 `window.__fmsI18n`。
- `tools/*.mjs` 需要本机有 `playwright` 包（`npm i playwright`，公司源 502 时加 `--registry=https://registry.npmjs.org`）与 Google Chrome；不需要下载 Chromium。
- `build/` 下会产生登录态文件 `storage-state.json`，不要提交。
