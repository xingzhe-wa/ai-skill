---
name: sync-repos
description: 同步 workspace 到最新：先从 hosts.conf 里其他开发机取并集（克隆本机缺的仓、拉仓外的项目产出文件如 docs/ .claude/skills/ .specstory/；日志和机器专用配置不同步），再对所有已有的 git 仓只 fetch（不合并、不动工作区，缺的仓才克隆），同步完必须弹结果对话框；支持本机和 dev16 / dev13 两台开发机（通过 ssh 远程执行同一脚本）；或查看上次同步结果。触发：用户说「同步代码」「拉一下所有仓」「更新一下 workspace」「拉取最新代码」「同步 dev16 / dev13」，或 /sync-repos [dev16|dev13|all]、/sync-repos status [dev16|dev13|all]。用户说「删掉 docs 下某个文件」「这些文档不要了」「三台一起删」时走 /sync-repos delete（只管仓外文件，仓内走 git）。cron 每天 01:00 在每台机器上各自跑同一个脚本；本 skill 只是手动入口，不要用它做单仓 pull。
---

# sync-repos

## 一句话

跑 `sync-repos.sh`（与 cron 同一脚本；先从其他机器取并集——克隆本机缺的仓、`rsync --update` 拉仓外的项目产出文件（文档、脚本、skill、hook、agent 相关都同步；`logs/`、`.claude/settings.local.json`、node_modules / venv 等按机器装的环境不同步），只拉不推——再逐仓**只 fetch**：不 merge、不动工作区与本地分支，报「拉到几个新提交、工作区落后远端几个」），读 `logs/last-sync.txt`，**在正文里按「标题 / 列表 / 落款」排版「更新了什么 / 跳过了什么 / 失败了什么」，再用 AskUserQuestion 弹一个只做导航的对话框**（明细不进弹窗，见第 4 步），用户点了再展开逐仓表格。设计见同目录 `DESIGN.md`。

## 用法

| 调用 | 做什么 | 弹窗 |
|---|---|---|
| `/sync-repos` | 本机立即同步一次，然后弹结果对话框 | 弹，**没有任何更新也弹** |
| `/sync-repos dev16` / `dev13` | 通过 ssh 在那台机器上跑同一个脚本，弹结果对话框 | 弹 |
| `/sync-repos all` | 本机 + dev16 + dev13 一起跑，弹一个合并的对话框 | 弹 |
| `/sync-repos status [dev16\|dev13\|all]` | 不同步，只文字汇报上次结果（默认本机） | 不弹 |
| `/sync-repos delete [路径前缀]` | 列可删的**仓外文件** → 你回编号 → 三台一起移进回收站 | 确认时弹一次 |
| `/sync-repos bootstrap <别名>` | 把一台 workspace 还空着的新机器接入：推 skill 目录 + 凭据，再远程跑一次首同步 | 不弹，贴结果 |

cron 的定时运行不经过本 skill，天然没有弹窗。

## 机器表

**唯一事实来源是同目录 `hosts.conf`**（`<别名> <IP>` 一行一台），先 `cat` 它再决定合法的机器名。三台都是 portman 账号、脚本路径相同：`/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh`。每台 `~/.ssh/config` 都有其他机器的别名（由 `ssh-mesh.sh apply` 维护），所以 `ssh <别名>` 在任一台上都可用。当前三台：dev15 = 192.168.50.15（linux-dev）、dev16 = 192.168.50.16（htygpu16）、dev13 = 192.168.50.13（htygpu13）。**skill 目录三台共用，所以别把某台当成「本机」**——要确认当前在哪台，看 `ssh-mesh.sh check` 的首行或 `hostname -I`。

| 调用 | 做什么 | 弹窗 |
|---|---|---|
| `/sync-repos mesh` | 跑 `ssh-mesh.sh check`，把免密矩阵原样贴给用户 | 不弹 |
| `/sync-repos mesh apply` | 跑 `ssh-mesh.sh apply`：补齐缺的密钥、authorized_keys、别名，再贴矩阵 | 不弹 |

接入新机器分两步，**别混为一谈**：`add-host.sh <别名> <IP>`（用户在 Mac 上跑）只扩互通网和机器表；`sync-repos.sh --bootstrap <别名>`（可在任一成员机上跑）才把 skill 目录 + 凭据推过去并触发它的首次同步。首同步要克隆约 1.7G / 30 个仓，8 路并行约 1.5~2 分钟，用 `run_in_background: true` 跑，进度看 `>>> ` 行。跑完脚本会打印两条 cron 命令，**转给用户自己加**（crontab 是共用账号）。

`mesh` 输出里若有「本机够不着」段落，把它给出的那条人工命令原样转给用户（那是需要在别的机器上执行的一步），不要自己想别的办法。加新机器 = 用户在自己 Mac 上跑 `add-host.sh <别名> <IP>`（同目录，已固化「取脚本 → 临时副本登记 → apply → 全通才写回权威 hosts.conf」五步，失败不碰权威表）。全新机器通常只有用户 Mac 的公钥，成员机够不着它，所以这一步归用户，别自己在成员机上硬试；细节见 DESIGN.md「多机」。全新机器通常只有用户 Mac 的公钥（装机时带的），成员机够不着它，所以第 2 条多半要用户在 Mac 上跑——把命令原样给用户，不要自己在成员机上硬试。

远程执行统一用：
```
timeout 3600 ssh -o BatchMode=yes dev16 /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh
```
超时给 1 小时：某台第一次克隆大仓（如 2.5G 的 fabutest/integration_test）会远超 10 分钟。Bash 工具上限只有 10 分钟，所以同步命令一律 `run_in_background: true` 跑，等完成通知再读输出。
stdout 与本地完全一样（逐仓一行 + `----- 摘要 (total N)`），退出码也一样；ssh 本身失败（255）时 stderr 末行就是原因（`Permission denied (publickey)` = 公钥没加，`Connection timed out` = 网络不通）。

## 流程

1. **判断子命令**：第一个参数是 `status` 走第 6 步；是 `delete` 走「## delete 子命令」一节；是 `mesh` 按「机器表」一节执行后结束；是 `all` 或 `hosts.conf` 里的某个别名，记下目标机器；否则目标是本机。
2. **同步**：本机执行
   ```
   /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh
   ```
   远程机器用「机器表」里的 ssh 命令。`all` 时三条命令在**一个** Bash 调用里并行跑，各自把 stdout 存到 scratchpad 文件再分段打印，例如：
   ```
   S=/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh; D=<scratchpad>
   "$S" > "$D/local.out" 2>&1 & timeout 3600 ssh -o BatchMode=yes dev16 "$S" > "$D/dev16.out" 2>&1 & timeout 3600 ssh -o BatchMode=yes dev13 "$S" > "$D/dev13.out" 2>&1 & wait
   for h in local dev16 dev13; do echo "##### $h"; cat "$D/$h.out"; done
   ```
   脚本内部逐仓 fetch 是 8 路并发（`SYNC_REPOS_JOBS` 可调，`1` = 串行），32 仓全最新时约 6 秒；逐仓行等全部跑完才一次性输出，中途看不到进度是正常的。
   **stdout 里以 `>>> ` 开头的是流式进度行（走 stderr，`2>&1` 时会混进来），汇报时一律忽略**，形如 `>>> [12/30] cloned psa-ahtfms/fms-server（8s）`；跑长任务时可以据此告诉用户进度。
   后台跑（见上）。退出码 0 = 无失败，1 = 有 fetch-failed / clone-failed / files-failed / unreachable，2 = 参数错，255 = ssh 连不上。stdout 是逐仓一行 + 末尾 `----- 摘要`。
   stdout 开头是 `@<机器>` 与 `cloned` 行（多机并集阶段），之后才是逐仓行。若某台的 stdout 是「另一次同步进行中」，那台按「锁冲突」处理；若 ssh 失败，那台按「连接失败」处理，原因取 stderr 末行。
3. **读结果**：本机 `cat /home/portman/users/wuan/workspace/logs/last-sync.txt`；远程机器直接用第 2 步的 stdout（内容与 last-sync.txt 相同，不用再 ssh 一次）。首行 / 摘要行格式 `时间 | updated=N up-to-date=N skipped=N failed=N behind=N | 耗时`（updated = 拉到新提交 / 新克隆 / 拉到仓外文件；up-to-date = 无变化；behind = 工作区落后远端的仓数），其余每行 `<类别> <仓> <分支> <说明>`；仓列是 `@dev16` 这种的行说的是「从那台拉仓外文件」，分支列为空。
4. **汇报结果 = 正文排版 + 一个极简弹窗**（两步都是硬性要求，缺一不可）。
   **4a 先在正文里按下面的结构输出**（弹窗的 `question` 会被面板吞掉换行、挤成一整段，实测过；正文是 markdown，标题 / 列表 / 落款都正常渲染，所以内容一律放正文）：
   ```markdown
   ## 同步完成 · <本机|dev16|3 台> · <MM-DD HH:MM>

   **拉到新提交（N，只 fetch，工作区没动）**
   - psa/fms-display +158（工作区落后 158）
   - np/fms-server +11（工作区领先 1 落后 11）

   **工作区落后远端（N，之前就拉到、还没合并）**
   - hdmap_service 落后 18

   **新克隆（N，来自 dev15）**
   - fabutest/integration_test

   **仓外文件**
   - dev15 +13 新 ~1 改

   **失败（N）**
   - psa/fms-client（fetch-failed）

   **未接入的机器（N）**
   - dev14 的 workspace 还是空的 → 跑 `/sync-repos bootstrap dev14`

   **跳过（N）**
   - np/fms-deploy（远端空仓）

   ---
   N 有更新 / N 无变化 / N 跳过 / N 失败 · N 个仓工作区落后远端（要用新代码请自己 merge / pull）· 耗时 N 秒 · 日志 `logs/sync-<日期>.log`
   ```
   - 空的整块省略（没有失败就不写「失败」块）；一个都没拉到时「拉到新提交」块写 `- 无，远端没有新提交`。
   - 「拉到新提交」= `fetched` 行，按提交数降序**全部列出**（这是用户最关心的变更点，不截断、不并成一句），括号里照抄说明列的工作区位置。「工作区落后远端」= 说明列带「落后」的 `unchanged` 行。仓名去掉长前缀：`psa-ahtfms/` → `psa/`，`np-fms/` → `np/`。
   - 跳过块按原因写在括号里：`no-upstream` → `本地分支无上游，已 fetch`、`detached` → `detached HEAD，已 fetch`、`empty` → `远端空仓`。`files-same` / `no-data` 不进跳过块，忽略即可。
   - `all` 时每台一个 `### <机器>` 小节，各自带上面的块，最后一条落款汇总三台。
   - 锁冲突 / 连接失败时正文只写一句：`## 本次未执行 · <原因>`（锁冲突写「另一次同步正在进行，可能是 cron 或别的会话」；连接失败写 `dev16 连接失败：<ssh stderr 末行>`）。
   **4b 再调用 AskUserQuestion**（不得跳过，不得因为「没有更新」而省略）：
   - `header`：`同步结果`（远程单台 `同步 dev16`，`all` 写 `同步 3 台`）
   - `question`：**一句话**，只做导航，不重复正文明细：`以上是本次结果（1 有更新 / 29 无变化 / 0 失败），要展开 32 仓的逐行明细吗？`；有失败时改成 `…（2 个仓失败），要看失败原因还是逐仓明细？`；锁冲突写 `本次没有执行，要看上次的结果吗？`
   - `options`（第一个是推荐项）：`知道了`（描述 `不展开，直接结束`）、`看逐仓明细`（描述 `32 仓逐行表格、跳过原因、同步到的仓外文件清单`）；有失败时加 `看失败原因`（描述 `失败仓的 git 原话与日志路径`）；锁冲突时第二项换成 `看上次结果`。
5. **按用户选择收尾**：
   - `知道了` → 一句话结束，不再重复摘要。
   - `看逐仓明细` / `看上次结果` → 把 last-sync.txt 除首行外的表格放进代码块，然后解释：所有仓都只 fetch，工作区从不被改；说明列「工作区落后 N」表示要用新代码得自己 merge / pull，「领先 M」表示有本地提交没推；`no-upstream` 是「本地分支无上游」；`detached` 是「detached HEAD」；`empty` 是「远端是空仓」；`no-data @X` 是「那台没有这个 workspace」；`files-same @X` 是「那台的仓外文件本机都有了」。有 `files-synced` 时，再从 `logs/sync-<日期>.log` 里 `--- @<机器>: rsync 仓外文件` 之后以 `>f` 开头的行摘出具体文件列表（`>f+++` 新增，其他为更新）。
   - `看失败原因` → 从 `logs/sync-<日期>.log` 里摘出失败仓的 git 原话（`--- <仓>: git fetch` / `--- <仓>: git clone` / `--- @<机器>: rsync` 之后那几行；`unreachable` 直接用说明列的 ssh 原话），给出日志路径。
6. **`status` 子命令**：本机读 last-sync.txt；`status dev16` 用 `ssh -o BatchMode=yes dev16 cat /home/portman/users/wuan/workspace/logs/last-sync.txt`；`status all` 三台都读。用文字汇报：每台一句总览（时间、N 有更新 / N 无变化 / N 跳过 / N 失败、N 个仓工作区落后），fetched 的仓逐个列，跳过的按原因分组，失败的给 git 原话和日志路径。不弹窗。
7. **不要做的事**：不替用户 merge / pull / stash / rebase（仓只允许 fetch，用户 2026-09-24 定；「工作区落后」只报告不处理）；不手动 rsync / scp 单个文件去「补」并集（让脚本做）；不改脚本；不在真实 workspace 里跑 `--dry-run` 以外的实验；不用 PushNotification（用户就在终端前，会被跳过）；不在远程机器上做部署以外的任何写操作（部署流程见 DESIGN.md「多机」一节）。

## delete 子命令

删的是**仓外文件**（`docs/` 下的文档、散落的脚本、`.claude/` 下的东西）——也就是 rsync 并集在管的那些。仓内文件走 git，脚本会直接拒绝；`logs/` 本来就不同步，也拒绝。

存在的理由：并集同步只拉不推、永不 `--delete`，所以**只在一台删没用**，下次同步会从别的机器把它拉回来。必须三台一起删。

1. **先看欠删**：`ls <ws>/logs/pending-deletes-*.txt`。有的话先说明「dev16 上次离线，欠删 N 条」，把那几条并进这次一起执行（那台仍不在线就继续留着）。
2. **列候选**：`/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh --list-deletable`，每行 `路径 \t 字节 \t 修改时间`。给了路径前缀参数就只留匹配的行。在正文里做成**编号表格**（编号 / 路径 / 大小 / 修改时间），按修改时间升序（老的在前，通常老的才是要删的）。超过 40 条就只列最老的 40 条，并提示可以加路径前缀缩小范围。
3. **等用户回编号**：正文里问，**不弹窗**（弹窗最多 4 项，放不下清单）。接受 `1-3,7,9`、`all`、`取消`。然后停下等用户回复，不要自作主张往下走。
4. **确认**：把最终清单在正文列全（路径 + 条数 + 总大小），再调 AskUserQuestion 确认一次：`确认删除`（描述写明「三台一起删，先进回收站，7 天内可反悔」）、`取消`。用户选取消就结束，什么都不做。
5. **执行**：清单写到 scratchpad 的 `del.txt`，本机与各台在**一个** Bash 调用里并行（`run_in_background: true`）：
   ```
   S=/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh; L=<scratchpad>/del.txt; D=<scratchpad>
   "$S" --delete "$L" > "$D/local.out" 2>&1 &
   timeout 600 ssh -o BatchMode=yes dev16 "$S" --delete - < "$L" > "$D/dev16.out" 2>&1 &
   timeout 600 ssh -o BatchMode=yes dev13 "$S" --delete - < "$L" > "$D/dev13.out" 2>&1 &
   wait; for h in local dev16 dev13; do echo "##### $h"; cat "$D/$h.out"; done
   ```
   每台输出逐条 `deleted` / `not-found` / `refused` / `delete-failed` + 一行摘要。`not-found` 是正常的（那台本来就没有这个文件）。
6. **处理离线**：某台 ssh 失败（255）→ 把清单**追加去重**写进本机 `logs/pending-deletes-<别名>.txt`；某台删成功且有该文件 → 删掉它的 pending 文件。
7. **报告**（「标题 + 列表 + 落款」，同第 4 步的格式）：
   ```markdown
   ## 删除完成 · 3 台 · <MM-DD HH:MM>

   **已删（N 条，共 X MB）**
   - docs/old.md
   - tools/tmp.sh

   **未删干净（1 台）**
   - dev16 离线，已记入待办，下次 /sync-repos delete 会先补删

   ---
   三台一致 / 回收站 `logs/trash/<时间戳>/`，7 天后自动清理
   ```
8. **不要做的事**：不在用户确认前执行；不自己改清单加塞条目；不删仓内文件（想删仓就手工 `rm -rf` 后在三台各跑一次，或者让它留着）；不清空回收站（到期自动清）。

## 类别速查

| 类别 | 含义 |
|---|---|
| `fetched +N` | 本次 fetch 拉到当前分支上游的 N 个新提交；括号里是工作区相对上游的位置（只 fetch，工作区没动） |
| `unchanged` | 远端没有新提交；说明列若有「工作区落后 N / 领先 M」照样报 |
| `no-upstream` / `detached` | 已 fetch，但当前分支没有上游 / 是 detached HEAD，算不出落后几个 |
| `empty` | 远端空仓，跳过 |
| `fetch-failed` | 失败，看日志 |
| `cloned` | 别的机器有、本机没有的仓，已从 origin 克隆，说明 `from <机器>` |
| `clone-failed` | 克隆失败（对方仓没 origin、本机同路径已被占、网络 / 凭据） |
| `files-synced @X` | 从 X 拉到仓外文件，说明 `+N new ~M updated` |
| `files-same @X` | X 的仓外文件本机都已有且不旧 |
| `no-data @X` | X 上没有这个 workspace，跳过 |
| `not-onboarded @X` | X 的 workspace 里一个文件都没有——新机器还没接入，跑 `/sync-repos bootstrap X`。计 skipped |
| `unreachable @X` | ssh 连不上 X，说明是 stderr 末行 |
| `files-failed @X` | 列仓或 rsync 出错，看日志 |
| `would-clone` / `would-sync` | `--dry-run` 下本应克隆 / 拉取 |
