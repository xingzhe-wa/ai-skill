---
name: baoxiao
description: 把滴滴出行行程报销单 PDF 自动填入「杭州飞步费用报销单」并输出 xlsx。用户提到报销、填报销单、行程报销单、打车报销时使用，或调用 /baoxiao。
---

# 报销单自动填报

## 步骤

1. **归档 PDF**：把用户提供的滴滴行程报销单 PDF 存入
   `/Users/wa/workfile/ai/baoxiao/行程单/YYYY-MM/`（按行程月份建目录）。
2. **运行脚本**（务必用 zcode-python + `-I`，系统 python3 没有 openpyxl）：

   ```
   /Users/wa/.zcode/preinstalled-tools/production/bin/zcode-python -I \
     /Users/wa/workfile/ai/baoxiao/scripts/fill_baoxiao.py <pdf...>
   ```

   不带参数则扫描 `行程单/` 下所有 PDF。按月自动分单，输出到
   `/Users/wa/workfile/ai/baoxiao/报销单/YYYY.MM交通费报销单.xlsx`。
3. **核对脚本输出**并向用户汇报：
   - 被剔除的行程（21:00 前出发的不可报销，脚本只打印不入单）——必须明确告知用户；
   - `[警告]` 出现时（解析笔数/金额与单据声明不符、日期缺失），人工读 PDF 原文核对；
   - 汇报每张单的笔数、合计、大写金额。
4. **提醒**：报销单唯一留空项是 B3 项目名称，由用户决定是否填写。

## 规则维护

报销规则（21:00 后、部门、领款人、备注格式、大写静态中文等）全部定死在
`fill_baoxiao.py` 头部「定死规则」区，**改规则只改脚本**，不要改 skill。
模板在 `模板/杭州飞步费用报销单-模板.xlsx`（保持原始状态，勿手工填写）。
