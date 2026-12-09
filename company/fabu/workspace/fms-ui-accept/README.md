# fms-ui-accept（本地 UI 验收）

开发机上的单子**交付并发布到测试**之后，在本机可见的 Chrome 里打开测试环境云控（<http://test.psa-fms.fabu.ai>），按验收点逐条核，
需要消息触发的用 fms-server 现成的 `simulate-*` 往测试 Solace 发模拟报文（先 dry-run 给用户过目），
产出「过 / 没过 / 没触达」验收单 + 截图。只在本地 Mac 跑；流程和六条规则见 `SKILL.md`。

## 安装

项目技能，在仓里（`.claude/skills/fms-ui-accept/`，`.agents/skills` 是指向 `.claude/skills` 的软链）启动就自动发现。
个人安装：`ln -s $PWD/.claude/skills/fms-ui-accept ~/.zcode/skills/`（脚本按真实路径算仓根，软链没问题）。

## 前置（缺一项脚本会直接说缺什么）

| 要什么 | 为什么 | 怎么查 |
|---|---|---|
| `ssh dev13` … `dev16` 免密 | 单子的交付 / 发布事实在开发机上 | `ssh -o BatchMode=yes dev14 true && echo ok` |
| 工作区里有 `psa-ahtfms/fms-server`、`psa-ahtfms/fms-display`、`fabu-deploy` | 核测试环境部署到含本单提交的版本没有（只 `git fetch`，不动工作区） | 工作区 = 控制台仓往上两级，本机是 `/Users/wa/fabu/code` |
| `fms-server/.venv` 里装了 `solace-pubsubplus` | 发报文用的是 fms-server 的 simulate 脚本 | `fms-server/.venv/bin/python3 -c "import solace"`；没有就 `python3 -m venv .venv && .venv/bin/pip install solace-pubsubplus` |
| 全局 Playwright + 系统 Chrome | 可见窗口 + 截图 | `npm root -g` 下有 `playwright`；没有就 `npm i -g playwright`（不用 `playwright install`） |
| 第一次登录云控 | 登录态存进 `~/.config/fms-ui-accept/chrome-profile`，以后一直有效 | `node scripts/ui_steps.mjs --login` |

## 用法

```bash
S=.claude/skills/fms-ui-accept/scripts

# 哪几台机器有「已交付并发布到测试」的单（监听 / 提示就认这个口径）
python3 $S/ticket_facts.py list --only-published

# 一张单的事实：交付 ✓ 发布 ✓ 测试环境部署 ✓ 才开始；落 issues/fms/<slug>/ui-accept/facts.md
python3 $S/ticket_facts.py facts 277814 --host dev14 --wait 20

# 验收点（从 facts.md 的单子正文拆）→ 验收单状态
python3 $S/accept_report.py init  --dir issues/fms/277814/ui-accept --points issues/fms/277814/ui-accept/points.json
python3 $S/accept_report.py set   --dir issues/fms/277814/ui-accept 1 --status pass --evidence shots/01-弹窗.png

# 需要消息触发：先 dry-run（不连 Solace）给用户看，点头后同样参数加 --send；发过的都在 sent/ 留痕
python3 $S/solace_sim.py --dir issues/fms/277814/ui-accept --tool htms -- --trans-id call_in --vehicle IGV7001 --qc QC1002
python3 $S/solace_sim.py --dir issues/fms/277814/ui-accept --tool htms --send -- --trans-id call_in --vehicle IGV7001 --qc QC1002

# 浏览器：操作 → 等 → 截图（可见 Chrome），截图落 shots/
node $S/ui_steps.mjs --steps issues/fms/277814/ui-accept/steps-1.json --out issues/fms/277814/ui-accept

# 收尾：验收单 + 完整性检查（每条有结论、每条「过」都有截图）
python3 $S/accept_report.py render --dir issues/fms/277814/ui-accept
python3 $S/accept_report.py check  --dir issues/fms/277814/ui-accept
```

`ui_steps.mjs` 的步骤：`{"open": url}`、`{"click": 选择器}`、`{"fill": [选择器, 文本]}`、`{"press": "Enter"}`、
`{"wait": "text=某段文字"}`、`{"eval": "JS"}`、`{"shot": "01-xxx.png", "note": "看什么"}`；文件头有完整说明。

## 目录

```
fms-ui-accept/
├── SKILL.md            规则 6 条 + 流程 + 排查清单（agent 读这个）
├── README.md           本文件
└── scripts/
    ├── common.py           项目事实：开发机、测试环境地址、各仓路径、测试分支、GitOps 映射
    ├── ticket_facts.py     规则 1：拉单子事实 + 核部署版本 + 列已交付并发布的单
    ├── solace_sim.py       规则 3：dry-run 门禁 + 发送留痕（发送器复用 fms-server 的 simulate-*）
    ├── ui_steps.mjs        规则 5 的截图来源：可见 Chrome + 持久登录态 + 步骤 + 截图
    ├── accept_report.py    规则 5 / 6：验收单，pass 必须有截图
    └── test_scripts.py     单测
```

## 自检

```bash
python3 -m unittest discover -s .claude/skills/fms-ui-accept/scripts -p "test_*.py"
```

`ui_steps.mjs` 自检不开真云控：`node scripts/ui_steps.mjs --headless --profile /tmp/p --out /tmp/o --steps-json '[{"open":"file:///tmp/x.html"},{"shot":"a.png"}]'`。

事实出处都写在 `scripts/common.py` 各常量旁边；开发机的 `.console/deliver.json` 结构（`runs.publish-test`）由 `core/deliver.py` 维护，
那边改了这里要跟着改。
