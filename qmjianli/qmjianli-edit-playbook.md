# 全民简历（qmjianli.com）自动化编辑 Playbook

> 实测沉淀：2026-12-03，两轮完整改稿（重写工作/项目/技能 + 三处分页带修复）验证通过。
> 用途：下次编辑这份简历（或同站点其他简历）直接照做，跳过全部摸索。
> 配套记忆：`qmjianli-editor-automation` / `qmjianli-resume-facts`（本地 memory 目录）；本仓库另有全局浏览器操控规则（browser-ops skill 实测版），本文只覆盖全民简历站点特有经验。

## 0. 快速路径

1. 打开 `https://www.qmjianli.com/my/cv`；未登录跳 `/login/` → 点"账号登录"文字 → 手机号（`spinbutton`）+ 密码（`textbox "密码"`）→ 点"登录"。凭据由用户在对话中提供，不落盘。
2. 编辑页直达：`https://www.qmjianli.com/cv/edit/?resumeId=221020SVOYBI4WLNI`（吴安简历）。
3. 页面结构：**上部预览**（不可编辑、非 contenteditable）+ **底部编辑面板**（`ul.edit_tab li` 模块 tabs：基本信息/求职岗位/教育背景/工作经验/技能特长/项目经验/实习经历/校园经历/荣誉证书/自我评价/兴趣爱好/自定义模块）。
4. 站点自动保存（FAQ 明示），无需手动保存；每次改动后等 ~1s 再测量。

## 1. 关键定位事实

| 目标 | 定位 |
|---|---|
| 真实富文本编辑器（唯一） | `.ql-editor[data-placeholder]`（页面共 8 个 `.ql-editor`，其余是预览只读副本，直接选必 strict violation） |
| 编辑面板模块 tab | `ul.edit_tab li` + `filter({ hasText: "工作经验" })` |
| 条目列表项 | `li` 同时含公司名和 `"· YYYY-MM"`（防与预览目录 `li.name` 撞） |
| 拖拽手柄 | 条目内 `[class*="drag"]`（el-icon-rank jingli_drag_handl），项高 54px、x=49 |
| 日期输入框 | readonly=true，必须走弹层，不能 fill |
| 工作经验结束日期 | placeholder = **"离职时间"**（取消"至今"后才出现） |
| 项目经验结束日期 | placeholder = **"结束时间"**（与工作经验不同！） |
| 下拉选项 | `.el-select-dropdown__item` + `filter({ hasText: /^4年经验$/, visible: true })` |
| 间距值显示 | `h5` 文本："模块上下间距：18" / "行间距：0.65" / "页面边距：24" |

## 2. Quill 富文本操作（全部实测有效）

```js
// 清空（❌ Cmd+A 按键不可靠：焦点漂移会把新文字插进旧文字中间）
el.focus();
document.execCommand('selectAll', false, null);
document.execCommand('delete', false, null);

// 写入：locator.type(text)，\n 会被当作 Enter 生成独立段落
// 首行"工作内容："加粗：
const firstP = el.querySelector('p');
const range = document.createRange();
range.selectNodeContents(firstP);
getSelection().removeAllRanges(); getSelection().addRange(range);
document.execCommand('bold', false, null);
getSelection().removeAllRanges();

// 定点插空行（分页修复用）：Range 放到目标行文本节点 offset 0 → cua.keypress Enter
range.setStart(node, 0); range.collapse(true);
sel.removeAllRanges(); sel.addRange(range);
// 然后 N 次：await tab.cua.keypress({ keys: ["Enter"] })
// ❌ locator.press("Enter"/"Home") 会报 "Active element is no longer the expected input target"
```

技能特长等"标签：内容"行，写完后可循环把每段行首到"："Range 选中加粗。

## 3. 日期选择器流程

readonly 输入框 `click()` → 面板头 `.el-date-picker__header-label`（"2026 年" / "12 月"）：

1. 换年：点"2026 年"标签 → `.el-year-table td` 点目标年 → 回月视图
2. 选月：`.el-month-table td` **必须用正则** `filter({ hasText: /^一月$/ })`（字符串 "一月" 会同时命中 "十一月"）
3. 点月份即直接写值（无需选日），随后校验 `input.value`

## 4. "至今" checkbox

`.el-checkbox` `filter({ hasText: "至今" })`。新增条目默认 false；取消勾选后结束日期输入框才出现。注意面板被日期弹层遮挡时点击可能不生效——操作后必读 `classList.contains('is-checked')` 校验。

## 5. 列表排序（拖拽）

`tab.cua.drag({ path: [手柄中心, …4~6 个等距中间点, 目标点] })`，目标点取**目标位置条目的上半部**（如目标项 y+13）。落完后按 `li`（height==54 且 x==49）重读文本顺序校验。新增条目总是 append 到末尾，需要拖到首位。

## 6. 间距设置面板（隐藏悬停层）⭐

- **❌ 直接对滑块 cua.click / cua.drag / 键盘方向键全部无效**：面板平时 opacity:0 藏在页面左上角，getBoundingClientRect 给出的坐标是假位置（点下去落在预览编辑器上）。
- 正确流程：
  1. `getByText("间距设置", { exact: true })` Playwright **点击**展开面板（runway x 会从 68 移到 98，以此判断真展开）
  2. 一次 evaluate 读 runway rect：`{ x, w, yCenter }`
  3. 目标坐标 `tx = x + (目标值-min)/(max-min) * w`，`cua.click({ x: tx, y: yCenter })`（点轨道即设值）
  4. 读 h5 标签校验数值
- 滑块范围：模块上下间距 5–50（默认 31）、行间距 1.3–2.2（显示 0.65）、页面边距 10–80（默认 30）。
- 当前定稿：**模块上下间距 18 / 行间距 0.65（不动）/ 页面边距 24**，共 4 页。

## 7. 分页机制（分页区）与修复流程 ⭐⭐

平台按 A4 定高分页，页边界渲染为深色"分页区"条（文本含 `分页区…第N页(共M页)`）。**文字行压到条上就会被视觉切断**（半行字跨页）。平台官方解法 = 用空行垫开。

**修复循环（实测 3 处断裂 3 轮收敛）：**

1. **测量**（必须在同一次 evaluate 内做，坐标随滚动/切 tab 变化）：
   - strips：TreeWalker 找文本含 `/分页区/` 且 height>0 的元素 rect
   - 断裂点：所有 `.resume_box p, .resume_box li` 中 `textContent.trim()` 非空的元素，rect 与 strip 相交（±2px 容差）
   - ⚠️ 块级 bbox 相交 ≠ 断裂：条目尾部空行跨分页带是正常且正是目的，必须按**含文字的 p/li** 判
2. **计算**：`needShift = stripBottom + 2 - lineTop`，行数 = `ceil(needShift / 24)`（每行 ≈24px）
3. **垫行**：空行加在**断裂块之前那个块的编辑器内容末尾**（把下一块整体推过分页带）；若断裂在条目中部某行（如"技术描述："、编号项），则用 §2 定点法在该行行首插空行
4. **复测**：等 1s 自动保存 → 重跑测量。垫行会把后续内容全部下移，断裂点会移动或新增 → 循环到 `hits = []`

本轮定稿垫行位置：首展内容尾 +7 行、PSA 项目尾 +3 行、QBIZ"4.主导商户后台"行前 +2 行。

## 8. 验证与截图

- **权威判据 = 行级检测脚本 hits=[]**（附录 A），不要靠目测下结论。
- ❌ `fullPage` 截图不可用：预览面板 fixed/sticky，整页截图把简历重复渲染 4 遍。
- 目检单条分页带：预览面板内部滚动用 `tab.cua.scroll({ x: 400, y: 300, scrollY: ±N })`（锚点放预览区上）；❌ `window.scrollTo` 动不了预览；面板 scroller 无 overflow:auto 找不到，直接滚即可。底部编辑面板会遮住预览下半部，注意辨别。

## 9. 踩坑清单（❌ 勿重试）

| 坑 | 结论 |
|---|---|
| Cmd+A 全选编辑器 | 焦点漂移 → 新文字插进旧文字中间（真实事故） |
| locator.press 键盘 | "Active element is no longer…"，改 evaluate 放光标 + `cua.keypress` |
| 滑块 click/drag/方向键（面板未展开） | 假坐标，必须先点"间距设置"文字展开 |
| `.el-month-table` hasText "一月" | 命中"十一月"，用 `/^一月$/` |
| fullPage 截图 | 预览 fixed 元素重复渲染，不可用 |
| window.scrollTo 看简历 | 预览面板独立滚动，用 `cua.scroll` 锚点面板 |
| 日期框 fill | readonly，必须弹层选择 |
| 点击后被弹层/面板遮挡的 checkbox | 点击可能无效，操作后必须读 is-checked 校验 |
| 块级 bbox 交集判断断裂 | 空行尾跨带是正常，必须按含文字的行判断 |
| 新增条目位置 | 永远 append 到末尾，需要拖拽调整 |

## 附录 A：行级分页检测脚本（权威判据）

```js
// 在 mcp__node_repl__js 中（先 bootstrap setupBrowserRuntime + agent.browsers.get("iab") + tabs.get）
const res = await tab.playwright.evaluate(`(() => {
  const strips = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    if (/分页区/.test(n.textContent)) {
      const r = n.parentElement.getBoundingClientRect();
      if (r.height > 0) strips.push({ top: r.top, bottom: r.bottom });
    }
  }
  const out = [];
  const els = [...document.querySelectorAll('.resume_box p, .resume_box li')]
    .filter(p => p.textContent.trim().length > 0 && !p.textContent.includes('分页区'));
  els.forEach(el => {
    const r = el.getBoundingClientRect();
    if (r.height < 2) return;
    strips.forEach((s, i) => {
      if (r.top < s.bottom - 2 && r.bottom > s.top + 2)
        out.push({ strip: i + 1, txt: el.textContent.trim().slice(0, 30) });
    });
  });
  return out;   // 期望 []
})()`);
```

## 附录 B：简历状态快照（2026-12-03 定稿）

- **时间线**：杭州飞步科技 2026.09-至今（Java后端·自动驾驶FMS）→ 杭州派迩 2025.01-2026.08（机组后端，2026-08-31 离职）→ 杭州首展 2024.01-2024.12 → 上海小米汽车 2022.06-2023.12；工作年限"4年经验"
- **项目 5 条**：PSA自动驾驶FMS AI诊断修复流水线 → ONES工单AI分析与分诊控制台 → ROIS机组排班系统（2025.01-2026.08，恢复+精简）→ 印尼QBIZ/付呗 → 智驾云
- **排版**：模块上下间距 18 / 行间距 0.65 / 页面边距 24；共 4 页；垫行位置见 §7
- **核心量化素材**（源自 [[psa-ai-project-repos]] 两仓库，已在简历中使用）：自研 MCP×4、多模型容灾（GLM/Claude/Kimi/DeepSeek）、单案例 15-22 分钟、每日自动诊断约 10 单、1379 后端+206 前端测试全绿、变异测试 39/39、78 篇设计文档、2.5 个月 6 轮迭代、MCP 直连省约 3 万 token/案例
- **待确认**：新公司名称"杭州飞步科技有限公司"是按代码库归属（~/fabu、ones.fabu.ai）推断，用户未最终拍板
