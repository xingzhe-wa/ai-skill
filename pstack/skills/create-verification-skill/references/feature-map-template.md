# Feature Map 单功能文档模板

在 `verify-<app>/features/<feature-slug>.md` 中为每个用户可感知的核心功能维护一份精简卡：

```markdown
# <功能名称>

## 子功能范围（Sub-features）
- <子能力 1>
- <子能力 2>

## 用户视角到达路径（How to get to it）
- 入口：<路由 / 命令 / 按钮 / 接口>
- 前置条件：<配置 / 假桩 / 数据准备>

## 驱动与实证断言（Driving & Proof）
1. 执行命令或操作步骤（精确参数/选择器）
2. 必须观测到的成功信号（响应体 / 落盘文件 / 界面可见状态 / 关键副作用）
3. 证据保存位置：`<artifact-or-log-path>`

## 已知前置与踩坑（Gotchas）
- <例如：内网需 NO_PROXY / 假桩必须校验标志防误触真服务 / 严禁触碰专用环境>
```
