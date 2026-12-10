---
name: fms-docs-sync
description: 让 docs/fms-solace-handlers 解析系列跟上相关仓的主分支（CI 里合并后自动发布到 fms 测试 / fms-test 预发的分支）。先 fetch + 核对：机械部分（行号顺延、基线顺延、新鲜度提示、重建页面）自动落地；引用的代码被改了的篇，逐篇读新代码改正文和动画，再标记完成。触发：/fms-docs-sync、「文档同步一下」「代码更新了文档跟上」「核对下解析系列」「哪些篇过时了」。
---

# fms-docs-sync：解析系列跟着主分支走

工具全在 `docs/fms-solace-handlers/tooling/sync/`（下称 `SYNC`），原理和配置见系列的 `CONTRIBUTING.md`「代码变了怎么办」。这里只写操作流程。

## 0. 先看现状（只读）

```bash
SYNC=~/users/wuan/workspace/docs/fms-solace-handlers/tooling/sync
node $SYNC/sync.js status          # 上次核对到哪、哪些篇待更新
bash $SYNC/run.sh --check          # fetch 后重新分析，不改文件
```

把结论用人话告诉用户：各仓主分支是哪条（发到哪个环境）、新进来几个提交、模式（局部 / 增量 / 全量）、哪些篇要改内容、为什么。

## 1. 落地机械部分

```bash
bash $SYNC/run.sh                  # fetch + apply：顺延行号与基线、写新鲜度提示、写更新记录、全量重建
```

输出末尾必须有构建的 ✓；报告在 `docs/更新记录/<日期>-自动核对.md`，当前待办在 `docs/更新记录/待更新清单.md`。

## 2. 改内容（增量：清单里的每一篇）

一篇一篇来，每篇四步：

1. `node $SYNC/sync.js rebase NN`：没受影响的行号顺延到新版本，生成工作包 `$SYNC/work/NN.md`（被改的每处引用的新旧代码、主类 diff、相关提交）。
2. 读工作包，再按需读新代码：**只用 `git -C <仓> show origin/<主分支>:<路径>`**，不 checkout、不切分支（fms-server 工作区通常停在别人的功能分支上）。
3. 改 `docs/NN-*.md` 和 `tooling/data/NN-*.js`：
   - 行为变了：改对应小节的叙述（物理事件 → 代码 → 为什么），动画里对应场景的步骤、数据面板、逐帧也要跟着改；必要时加一条坑或场景。
   - 只是挪了位置：改行号即可。
   - 工作包里标了「文件是按上下文推断的」的引用，先确认到底是哪个文件。
   - 写作规范按 `tooling/BRIEF.md` 和 `CONTRIBUTING.md`：新人向、先物理场景后代码、区分代码证据与 ⚠️ 推断。
   - 顶部「写作基线」那一行不用改（它记的是最初写作时读的版本，核对状态由工具写在 nav 下面）；在「十、证据与推断」里补一行「YYYY-MM-DD 按 <sha> 核对：改了什么」。
4. `cd tooling && node build.js data/NN-*.js` 必须 ✓；然后 `node $SYNC/sync.js done NN`。

篇数多时可以开子 agent 并行改（每个 agent 负责一篇：rebase → 改 → 单篇构建），`done` 由主会话串行跑。`rebase` / `done` 有文件锁，撞锁（退出码 3）稍等重试。

## 3. 全量信号

- **新增 HTMS handler**：按 `CONTRIBUTING.md`「加一篇」写新篇（编号接在最后、family.json / order.json 各加一行）；有篇引用了这个 handler 文件后，结构待办自动销账。
- **handler 被删**：引用它的篇会因「文件已删除」进清单；改写成「已下线」并说明替代路径。
- **七段骨架公共代码改了**：先改 00 / 01，再逐篇核对 01–24 的「收认门」「存派发」描述。
- **主分支换了 / 一次进来的提交太多**：和用户商量是否整体重审。

## 4. 收尾

告诉用户：处理了哪几篇、每篇改了什么（一句话）、还剩哪些、构建结果。产出只落本地。

## 定时任务

`run.sh --cron` 只在 `config.json` 的 `ownerHost` 上执行（文档靠 sync-repos 的仓外文件并集传到其他机器，多台同时改会互相覆盖）。cron 行由用户自己加，不要替用户改 crontab：

```
30 1 * * * bash /home/portman/users/wuan/workspace/docs/fms-solace-handlers/tooling/sync/run.sh --cron  # wuan fms-docs-sync
```

定时任务只做第 1 步（机械部分 + 标出待更新），内容改写留给本 skill 手动触发。

## 红线

- 代码仓只允许 `git fetch` 和读 git 对象；不 checkout、不 merge、不提交。
- 文档里不出现内网 IP、口令、token；`.env` 不整文件打印。
- 产出只落本地，不发布。
- 自测：改了 `SYNC` 下的代码先跑 `node $SYNC/test.js`（全 ✓ 才算完）。
