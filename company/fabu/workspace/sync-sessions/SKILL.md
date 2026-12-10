---
name: sync-sessions
description: 把三台开发机（dev15、dev16、dev13）上同一 workspace 的 Claude Code session 数据（~/.claude/projects/<workspace>/ 下的会话 jsonl、子目录和 memory/）取并集，让 claude --resume 在任一台都能续上别处开的会话；只拉不推，跑完必须弹结果对话框。触发：用户说「同步会话」「同步 session」「把 dev13 的会话拉过来」「同步记忆」，或 /sync-sessions [dev15|dev16|dev13|all]、/sync-sessions status [dev15|dev16|dev13|all]。用户说「删掉历史会话」「清理旧 session」「删掉 N 天 / N 个月前的会话」「删除这几个会话」「三台一起删会话」「看看我有哪些会话」时走 /sync-sessions delete / sessions（只删当前用户的会话，所有互通机器一起删）。cron 每天 01:10 在每台机器上各自跑同一个脚本；本 skill 只是手动入口。不同步 git 仓（那是 /sync-repos）。
---

# sync-sessions

## 一句话

跑 `sync-sessions.sh`（与 cron 同一脚本），它从 `hosts.conf` 里其他每台机器 `rsync --update` 把 session 目录拉到本机（只拉不推），读 `logs/last-sync-sessions.txt`，**在正文里按「标题 / 列表 / 落款」排版结果，再用 AskUserQuestion 弹一个只做导航的对话框**（明细不进弹窗，见第 4 步）。设计见同目录 `DESIGN.md`。

## 用法

| 调用 | 做什么 | 弹窗 |
|---|---|---|
| `/sync-sessions` | 本机从其他每台拉一轮，弹结果 | 弹，**没有任何更新也弹** |
| `/sync-sessions <别名>` | ssh 让那台跑同一脚本（那台从其他机器拉） | 弹 |
| `/sync-sessions all` | 三台各拉一轮，跑完三台都是并集，弹一个合并对话框 | 弹 |
| `/sync-sessions status [<别名>\|all]` | 不同步，只文字汇报上次结果（默认本机） | 不弹 |
| `/sync-sessions sessions` | 列**当前用户**在所有互通机器上的会话并集（最后改动时间 / 大小 / 目录 / UUID / 在哪几台 / 首条消息） | 不弹 |
| `/sync-sessions delete older <N>d\|<N>w\|<N>m` | 删所有互通机器上最后改动早于 N 天 / 周 / 月的会话：预览 → 确认 → 执行 | 确认时弹一次 |
| `/sync-sessions delete range <起> <止>` | 删最后改动落在某个时间段里的会话（批量勾选）：`09-02 09-10`、`2026-09-04T14:00 2026-09-04T16:30`、`3w 2w`（三周前到两周前）、`2d now` | 确认时弹一次 |
| `/sync-sessions delete list <UUID 或前缀…>` | 删指定的会话（空格 / 换行分隔；完整 UUID、≥8 位前缀、文件名都行） | 确认时弹一次 |
| `/sync-sessions delete` | 不带参数：先列并集编号表，你回编号段（`1-20,25`）或时间段（`09-02~09-10`），再删 | 确认时弹一次 |
| `/sync-sessions mesh [apply]` | 转到 `../sync-repos/ssh-mesh.sh check|apply`，贴矩阵 | 不弹 |

## 机器表

**唯一事实来源是 `../sync-repos/hosts.conf`**（`<别名> <IP>` 一行一台），先 `cat` 它再决定合法的机器名。本机是哪一台以脚本输出首行 `me=<别名>` 为准（不要凭记忆假设；2026-09-23 确认 htygpu16 = dev16）。脚本路径三台相同：`/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh`。

远程执行统一用：
```
timeout 600 ssh -o BatchMode=yes dev13 /home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh
```
stdout 与本地完全一样；ssh 本身失败（255）时 stderr 末行就是原因。

## 流程

1. **判断子命令**：`status` 走第 6 步；`mesh` 跑 `../sync-repos/ssh-mesh.sh <check|apply>` 原样贴输出后结束（若有「本机够不着」段落，把它给出的人工命令原样转给用户）；`all` 或 `hosts.conf` 里的别名记下目标；否则本机。（`sessions` / `delete` 走「## sessions 与 delete 子命令」一节）
2. **同步**：本机执行
   ```
   /home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh
   ```
   远程机器用上面的 ssh 命令。`all` 时本机 + 其他每台在**一个** Bash 调用里并行跑，各自 stdout 存到 scratchpad 文件再分段打印：
   ```
   S=/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh; D=<scratchpad>
   "$S" > "$D/local.out" 2>&1 & timeout 600 ssh -o BatchMode=yes dev15 "$S" > "$D/dev15.out" 2>&1 & timeout 600 ssh -o BatchMode=yes dev13 "$S" > "$D/dev13.out" 2>&1 & wait
   for h in local dev15 dev13; do echo "##### $h"; cat "$D/$h.out"; done
   ```
   （别名按 hosts.conf 里除本机外的机器替换。）超时 10 分钟。退出码 0 = 无失败，1 = 有 unreachable / rsync-failed，2 = 参数或机器表错，255 = ssh 连不上。
   若某台 stdout 是「另一次 session 同步进行中」→ 锁冲突；ssh 失败 → 连接失败，原因取 stderr 末行。
3. **读结果**：本机 `cat /home/portman/users/wuan/workspace/logs/last-sync-sessions.txt`；远程直接用第 2 步 stdout。首行 `时间 | synced=N up-to-date=N skipped=N failed=N | 耗时`，其余每行 `<类别> <机器> <说明>`。
4. **汇报结果 = 正文排版 + 一个极简弹窗**（两步都是硬性要求，缺一不可）。
   **4a 先在正文里按下面的结构输出**（弹窗的 `question` 会被面板吞掉换行、挤成一整段，实测过；正文是 markdown，标题 / 列表 / 落款都正常渲染，所以内容一律放正文）：
   ```markdown
   ## session 同步完成 · <本机|dev13|3 台> · <MM-DD HH:MM>

   **拉到（N 台）**
   - dev15 +43 个新会话 ~3 更新，memory +3 行
   - dev13 +3 个新会话

   **无变化**
   - dev16 已是并集

   **失败 / 跳过（N）**
   - dev13 连不上（Permission denied (publickey)）
   - dev16 没开过这个 workspace 的会话

   ---
   N 拉到 / N 无变化 / N 跳过 / N 失败 · 耗时 N 秒 · 日志 `logs/sync-sessions-<日期>.log`
   ```
   - 空的整块省略；一台都没拉到东西时「拉到」块写 `- 无，三台已是并集`。
   - 每台一行，说明照搬脚本的 `+N new ~M updated memory+K`，翻成中文（`+N 个新会话 ~M 更新，memory +K 行`）。
   - `all` 时每台一个 `### <机器>` 小节，各自带上面的块，落款汇总三台。
   - 锁冲突 / 连接失败时正文只写一句：`## 本次未执行 · <原因>`。
   **4b 再调用 AskUserQuestion**（不得跳过，不得因为「没有更新」而省略）：
   - `header`：`session 同步`（远程单台 `同步 dev13`，`all` 写 `同步 3 台`）
   - `question`：**一句话**，只做导航，不重复正文明细：`以上是本次结果（2 台拉到、1 台无变化），要展开逐台明细吗？`；有失败时 `…（dev13 连不上），要看失败原因还是逐台明细？`；锁冲突写 `本次没有执行，要看上次的结果吗？`
   - `options`（第一个是推荐项）：`知道了`（描述 `不展开，直接结束`）、`看明细`（描述 `逐台表格、拉到的会话与 memory 变化`）；有失败时加 `看失败原因`（描述 `rsync / ssh 原话与日志路径`）；锁冲突时第二项换成 `看上次结果`。
5. **收尾**：
   - `知道了` → 一句话结束。
   - `看明细` / `看上次结果` → last-sync-sessions.txt 除首行外放代码块，解释类别：`no-data` 是「那台没开过这个 workspace 的会话」；`unreachable` 是「ssh 连不上」；`rsync-failed` 是「rsync 出错，看日志」。
   - `看失败原因` → 从 `logs/sync-sessions-<日期>.log` 摘出 `--- <机器>: rsync` 之后的 rsync/ssh 原话，给日志路径。`Permission denied (publickey)` 和 `Could not resolve hostname` 的建议都是跑 `/sync-sessions mesh apply`；超时是检查那台是否开机。
6. **`status`**：本机读 last-sync-sessions.txt；`status dev13` 用 `ssh -o BatchMode=yes dev13 cat /home/portman/users/wuan/workspace/logs/last-sync-sessions.txt`；`status all` 三台都读。文字汇报每台一句总览，不弹窗。
7. **不要做的事**：不 `--delete`、不手动 rsync 单个文件、不改脚本、不碰 `~/.claude` 其他目录、不在远程机器上做部署以外的写操作、不用 PushNotification。

## sessions 与 delete 子命令

**只针对当前用户**：「当前用户」= workspace 的上一级 `/home/portman/users/wuan`。portman 是多人共用账号，`~/.claude/projects/` 里还有 yangchaohuan、pengminghui 等人的目录。脚本只认名字以 `-home-portman-users-wuan` 开头、且会话里记的 `cwd` 确实在 `/home/portman/users/wuan` 之下的会话——包括 workspace 以外的 `~/users/wuan`、`workspace/fms-server` 等目录里开的会话；别人的会话列都不会列出来，清单里写了也按「找不到」拒绝。`memory/` 永远不在范围内。

**空删除是常态**：同一个会话往往只在其中一台或几台上有（workspace 以外目录的会话根本不参与同步；刚开的会话还没同步过去）。脚本把同一份清单发给每台连上的机器，那台本来就没有的记 `not-found`，这叫**空删除**，不算出错、不影响退出码；`exec` 行会写明「这台有 N 个，另 M 个它本来就没有（空删除，正常）」。汇报时照这个口径说，别把 not-found 当失败。

**所有互通机器一起删**：机器 = `../sync-repos/hosts.conf` 里的每一台。脚本在本机协调：并行 ssh 各台列会话 → 取并集 → 选出要删的 → 每台各自移进自己的 `logs/trash/<时间戳>/`（7 天后自动清理）。workspace 目录的会话还会写一条**删除记录**（`.tombstones/`，随会话同步传开）：当时没连上的机器，下次同步时自己补删；别的机器也不会再把它拉回来。

脚本命令（本机跑即可，不用 ssh；都是先预览，加 `--yes` 才执行）：
```
S=/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh
"$S" --sessions                          # 并集列表，只读
"$S" --purge older 3m                    # 预览：所有机器上最后改动都早于 3 个月的；d = 天，w = 周，m = 月
"$S" --purge older 3m --yes              # 执行
"$S" --purge range 09-02 09-10           # 预览：最后改动落在这个时间段的（批量勾选）；起止写 2026-09-02 / 09-02 / 2026-09-02T14:00 / 30d / 2w / 3m / now，写反了自动对调
"$S" --purge range 09-02 09-10 --yes     # 执行
"$S" --purge list <清单文件|->            # 预览：清单一行一个，完整 UUID / ≥8 位前缀 / 文件名；# 后是注释
"$S" --purge list <清单文件|-> --yes      # 执行
```
输出每行一个标签：`host`（各台连没连上、多少会话）、`session` / `cand`（会话行：时间 大小 目录 UUID 在哪几台 首条消息）、`refused`（清单里没删的：`not-found` / `ambiguous` 前缀不唯一 / `in-use` 30 分钟内还在写 / `bad-name`）、`exec`（执行后每台的 deleted / not-found / refused / failed，括号里是「这台有几个、几个是空删除」）、`pending`（没连上的机器）；末行 `----- 预览 | …` 或 `----- 已执行 | …`。退出码：预览恒 0；执行时全部成功 0，有机器没连上或出错 1，参数错 2。

### sessions

跑 `"$S" --sessions`，正文做成表格（最后改动 / 大小 / 目录 / UUID 前 8 位 / 在哪几台 / 首条消息），按时间升序，超过 40 条只列最老的 40 条并给总数；落款写会话总数、总大小、没连上的机器。不弹窗。

### delete

1. **定选择方式**：
   - `older <N>d|<N>w|<N>m`，或用户说「三个月前」「两周前」「半年前」→ 换算成 `3m` / `2w` / `6m`（一年 = `12m`）。
   - `range <起> <止>`，或用户说「9 月 2 号到 9 月 10 号的」「三周前到两周前的」→ `--purge range 09-02 09-10` / `--purge range 3w 2w`。
   - `list …` 或用户直接给了 UUID / 前缀 → 一行一个写进 scratchpad 的 `list.txt`。
   - 不带参数 → 先跑 `--sessions`，正文出**编号表格**（按时间升序，超过 40 条只列最老的 40 条），正文里问要删哪些，告诉用户三种回法：编号与编号段 `1-20,25`（→ 把对应 UUID 写进 `list.txt` 走 list）、时间段 `09-02~09-10` 或 `3w~2w`（→ 走 range，不用逐个挑）、`取消`。**停下等用户回复**。
2. **预览**：跑对应的 `--purge … `（不带 `--yes`，只读，几秒钟，前台跑即可）。
3. **正文排版**（标题 / 列表 / 落款）：
   ```markdown
   ## 将要删除的会话 · <older 3m | range 09-02~09-10 | 指定 N 个> · 4 台中 3 台连上

   **会话（N 个，共 X MB）**
   - 06-20 14:02 · workspace · 11111111 · 很老的会话（在 dev15、dev16；其余机器空删除）
   - …

   **不删（N）**
   - 77777777（30 分钟内还在写，可能就是当前会话）

   **没连上（N）**
   - dev14：workspace 目录的会话它下次同步时自动补删；其他目录的要等它在线再跑一次

   ---
   N 个会话 / X MB · 执行后各台先进 logs/trash/，7 天后自动清理
   ```
   会话超过 40 个时只列最老的 40 个，写明「另有 N 个」。一个都没选中就写 `## 没有要删的会话` 加原因，**不弹确认**，结束。
4. **确认**：AskUserQuestion，`question` 一句话（如 `确认删除这 12 个会话吗？`），选项 `确认删除`（描述写明「N 个会话、X MB，所有连上的机器一起删，先进各台回收站，7 天内可找回」）、`取消`。取消就结束，什么都不做。
5. **执行**：同一条命令加 `--yes`，`run_in_background: true` 跑，等完成通知。
6. **报告**：同第 3 步的结构，标题改成 `## 删除完成 · <MM-DD HH:MM>`，列已删的会话（写「时间 + 首条消息」，不要只给 UUID）；加一块「各台」，每台一行「删了 N 个，M 个本来就没有（空删除）」；`exec` 行里 refused / failed 的原样列出，`pending` 的机器写进「没连上」块；落款写回收站位置与保留期。
7. **恢复**（用户后悔时）：会话在删它那台的 `logs/trash/<时间戳>/<目录名>/<UUID>.jsonl`（同名子目录在旁边），拷回 `~/.claude/projects/<目录名>/`；workspace 目录的还要把 `.tombstones/*.txt` 里那一行删掉——**每台都删**，否则下次同步又会被补删。
8. **不要做的事**：不在用户确认前加 `--yes`；不手工 `rm` 会话文件、不绕过脚本直接 ssh 删；不设 `SYNC_SESSIONS_FORCE`（它会跳过「正在使用」保护）；不碰 `memory/`；不替别的用户删；用户手动删了 `logs/` 时回收站也一起没了，恢复前先看它还在不在。

## 类别速查

| 类别 | 含义 |
|---|---|
| `synced` | 拉成功且有变化，说明 `+N new ~M updated memory+K` |
| `up-to-date` | 拉成功，0 新增 0 更新 |
| `no-data` | 那台没有这个 workspace 的 session 目录，跳过 |
| `unreachable` | ssh 连不上，说明是 stderr 末行 |
| `rsync-failed` | rsync 非 0，看日志 |
| `purged local` | 同步后按删除记录把本机残留的已删会话移进回收站（不计入按机器的计数） |
