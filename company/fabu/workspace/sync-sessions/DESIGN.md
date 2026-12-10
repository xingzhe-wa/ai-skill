# sync-sessions 设计（2026-09-23）

把三台开发机（dev15、dev16、dev13；2026-09-23 实施时确认当前这台 htygpu16 是 dev16）上**同一个 workspace** 的 Claude Code session 数据取并集，让 `claude --resume` 在任一台都能续上别的机器开的会话，自动记忆（memory/）也三台共享。手动 `/sync-sessions` 触发，另有每天 cron。

## 结论先行

- 方案 A：**每台自治、只拉不推**。每台机器跑同一个脚本，从 `hosts.conf` 里其他每一台 `rsync --update` 把对方的 session 目录拉到本机同路径。三台各跑一轮后每台都是并集。本机永远不写别人的磁盘。
- 同步对象只有一个目录：`~/.claude/projects/-home-portman-users-wuan-workspace/`。里面是 `<uuid>.jsonl`（会话正文）、`<uuid>/`（subagents、tool-results）、`memory/`（自动记忆）。
- `memory/MEMORY.md` 是索引文件，两边各自追加过行，不能覆盖，要逐行合并去重。其余文件「同名取更新的」。
- 复用 sync-repos 的 `hosts.conf`（机器表唯一事实来源）和 `ssh-mesh.sh`（免密），不复制第二份。

## 结构

```
workspace/
├── .claude/skills/sync-repos/
│   ├── hosts.conf                     机器表，本 skill 直接读它
│   └── ssh-mesh.sh                    免密矩阵，本 skill 直接调它
├── .claude/skills/sync-sessions/
│   ├── SKILL.md                       /sync-sessions [dev16|dev13|all|status|mesh]
│   ├── sync-sessions.sh               唯一执行体
│   ├── test-sync-sessions.sh          测试脚本
│   └── DESIGN.md                      本文件
└── logs/
    ├── sync-sessions-YYYY-MM-DD.log   逐机详细日志（含 rsync itemize 输出），按天追加，保留 7 天
    ├── last-sync-sessions.txt         最近一次正式运行的摘要
    └── .lock-sessions                 flock 锁文件（和 sync-repos 的 .lock 分开）
```

## 脚本 `sync-sessions.sh`

### 环境

- `WS` 由脚本自身位置推导（上三级），`HOSTS=$WS/.claude/skills/sync-repos/hosts.conf`。
- `SELF` = 本机别名：用 `hostname -I` 里的 IP 去 `hosts.conf` 匹配；匹配不到就报错退出 2（脚本部署到了不在表里的机器）。
- `SRC=$HOME/.claude/projects/-home-portman-users-wuan-workspace`。目录名由 `WS` 路径把 `/` 换成 `-` 得到，三台路径相同所以结果相同；不写死，换 workspace 也能用。
- `PATH=/usr/local/bin:/usr/bin:/bin`，`TZ=Asia/Shanghai`，`LANG=C.UTF-8`。不需要 git、不需要代理设置。
- `set -u`，不 `set -e`：一台拉失败不影响另一台。
- ssh 参数固定：`-o BatchMode=yes -o ConnectTimeout=10`，别名走 `~/.ssh/config`（由 `ssh-mesh.sh apply` 维护）。

### 并发与超时

- `flock -n logs/.lock-sessions`，拿不到锁打印「另一次 session 同步进行中」退出 0。
- 每台 `timeout 300` 包住 rsync。
- 两台 rsync 串行（数据量 20M 级别，串行几秒钟）。

### 逐机流程（对 `hosts.conf` 里除 SELF 外的每一台）

1. **探活**：`ssh <host> test -d <SRC>`。ssh 退出 255 → `unreachable`，原因取 stderr 末行；退出 1 → `no-data`（那台没开过这个 workspace 的会话），跳过不算失败。
2. **拉 session 与 memory 正文**：
   ```
   rsync -a --update --itemize-changes --timeout=120 \
         --exclude 'memory/MEMORY.md' \
         <host>:<SRC>/ <SRC>/
   ```
   - `-a` 保留 mtime，`--update` 只在对方更新时覆盖，永不 `--delete`。
   - `--itemize-changes` 输出里以 `>f+++++++++` 开头的是新增文件、`>f` 其他是更新，统计成 `新增=N 更新=N`。
   - rsync 非 0 → `rsync-failed`，stderr 进日志。
3. **合并 MEMORY.md**（2026-09-23 两次修订，现行规则如下）：
   ```
   rsync -t <host>:<SRC>/memory/MEMORY.md <tmp>   # 对方没有则跳过
   # 键 = 链接目标「](xxx.md)」，没有链接就整行为键；本机行保序
   #   本机已有的键：只有当这次 rsync 真把 memory/xxx.md 拉了过来（对方正文更新）才换成对方那行
   #   本机没有的键：按对方顺序追加到末尾
   awk ... <本次拉到的 memory 文件清单> <本机 MEMORY.md> <对方 MEMORY.md> > <tmp2>
   mv <tmp2> <SRC>/memory/MEMORY.md               # 只有内容变化才写
   ```
   **索引行跟着正文走**：正文 `.md` 由 `rsync --update` 按 mtime 收敛，索引行只在正文被替换时才换，于是索引也收敛。
   - 第一版（整行去重）不行：同一条记忆两台文字不同时会留下两条指向同一文件的索引。
   - 第二版（按 MEMORY.md 整体 mtime 定新旧）也不行：合并本身会刷新本机文件的 mtime，谁先合并谁就"更新"，三台各自停在不同文字上，**永不收敛**。实测 09-23 三台跑完后 dev13 的索引仍写着已废弃的 temp/temp_doc 约定，而它自己的正文早已是 docs/ 新约定。已按新规则重写，并一次性把分叉的 2 行修正。
   - 遗留（不修）：行的**顺序**可能各机不同（取决于各自何时学到某条记忆），内容一致即可，`md5sum` 不能用来比对，要用 `diff <(sort a) <(sort b)`。
   记 `memory+N`（追加的行数；换文字不计入，因为它必然伴随一次正文传输，已计入 `~M updated`）。

4. 每台一行结果：`<类别> <机器> <说明>`。

### 类别

| 类别 | 含义 |
|---|---|
| `synced` | 拉成功，说明 `+N new ~M updated memory+K` |
| `up-to-date` | 拉成功但 0 新增 0 更新 |
| `no-data` | 那台没有这个 workspace 的 session 目录，跳过 |
| `unreachable` | ssh 连不上，说明是 stderr 末行 |
| `rsync-failed` | rsync 非 0，看日志 |

失败类：`unreachable`、`rsync-failed`。跳过类：`no-data`。

### 正在进行的会话

- jsonl 是追加写；rsync 先写临时文件再原子 rename，本机不会读到半个文件。
- 本机活跃会话的 jsonl 一直在变新，`--update` 不会用对方旧副本覆盖它。同一 uuid 不会同时在两台活跃，没有真正的冲突。
- 对方正在活跃的会话拉过来的是快照，下次同步再补齐。

### 输出

- stdout：每台一行 + 末尾 `----- 时间 | synced=N up-to-date=N skipped=N failed=N | 耗时 (hosts M)`。
- `logs/last-sync-sessions.txt`（仅正式运行写）：首行摘要同上，其后每台一行。
- 日志文件含 rsync itemize 全文和 stderr。
- 结束时清理 7 天前的 `sync-sessions-*.log`、`cron*.log`、`trash/*`（用户 2026-09-24 定：logs 没用、占空间，只留 7 天；整个 `logs/` 被删也无妨，下次运行自己重建）。

### 参数

| 调用 | 行为 | 退出码 |
|---|---|---|
| 无参 | 从其他每台拉一轮，写 last-sync-sessions.txt | failed=0 → 0，否则 1 |
| `--dry-run` | rsync 加 `-n`，MEMORY.md 只算行数不写，不写 last-sync-sessions.txt | 同上 |
| `--status` | 读 last-sync-sessions.txt 首行打印一行；超过 24h 附「已 Nh 未同步」；不存在打「尚未运行过」 | 恒 0 |
| 其他 | 打印用法 | 2 |

## 入口一：cron

每台各自 crontab 追加，错开 sync-repos 的 01:00：

```
10 1 * * * /home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh --cron # wuan sync-sessions
```

`--cron`（2026-09-24 改）：cron 行不再做 `>> logs/cron.log` 重定向——`logs/` 被整个删掉时 shell 打开重定向失败，脚本根本不启动也不报错；现在脚本自己 `mkdir -p logs` 后把输出追加进 `logs/cron-<日期>.log`。

加之前 `grep 'wuan sync-sessions'` 防重复；不改别人的行。

## 入口二：skill `/sync-sessions`

与 sync-repos 的 SKILL.md 同构：

| 调用 | 做什么 | 弹窗 |
|---|---|---|
| `/sync-sessions` | 本机拉一轮，AskUserQuestion 弹结果 | 弹，无更新也弹 |
| `/sync-sessions dev16` / `dev13` | ssh 让那台跑同一脚本（那台从其他机器拉） | 弹 |
| `/sync-sessions all` | 三台各拉一轮（一个 Bash 里并行），弹合并对话框。跑完三台都是并集 | 弹 |
| `/sync-sessions status [dev16\|dev13\|all]` | 只读 last-sync-sessions.txt 汇报 | 不弹 |
| `/sync-sessions mesh [apply]` | 直接转到 sync-repos 目录的 `ssh-mesh.sh` | 不弹 |

对话框正文示例：`session 同步完成（09-23 17:00，4 秒）：dev13 +2 new ~0 updated memory+1；dev16 连接失败（Permission denied (publickey)）。要看明细吗？`。选项 `知道了` / `看明细` / 有失败加 `看失败原因`。

不做 SessionStart hook（拉远程会拖慢会话启动）。

## 部署

1. 先 `ssh-mesh.sh check` 确认矩阵全 yes（实施时从 dev16 看 dev15 / dev13 都已可达；早先「dev16 够不着」其实是本机 ssh 自己）。
2. `scp -r .claude/skills/sync-sessions/ <host>:` 同路径。
3. 在每台 `sync-sessions.sh --dry-run` 核对分类，再正式跑一次，再加 crontab。

## 跨机删除（2026-09-28）

用户要求：「务必提供一系列删除命令，支持删除所有互通机器上 n 天 / n 月之前的会话记录，也支持删除指定列表的会话记录（只针对当前使用的用户）」。

### 命令

| 命令 | 作用 | 写不写 |
|---|---|---|
| `--sessions` | 本机协调：并行 ssh 各台 `--list-sessions`，取并集，每个会话一行（最后改动 / 大小 / 目录 / UUID / 在哪几台 / 首条消息） | 只读 |
| `--purge older <N>d\|<N>w\|<N>m [--yes]` | 选出**各台里最新一次改动**都早于 N 天 / 周 / 月的会话 | 不带 `--yes` 只预览 |
| `--purge range <起> <止> [--yes]` | 选出最新改动落在时间段里的会话（批量勾选，2026-09-28 用户追加）；起止写 `2026-09-02` / `09-02`（今年）/ `2026-09-02T14:00` / `30d` `2w` `3m`（N 天/周/月前）/ `now`；只写到天的起取 00:00、止取 23:59:59；写反了自动对调 | 同上 |
| `--purge list <清单\|-> [--yes]` | 清单一行一个：完整 UUID / ≥8 位前缀 / 文件名 / `<目录名>/<文件>`；`#` 后是注释 | 同上 |
| `--list-sessions` | 单机、机器可读：`<目录名>/<文件>\t字节\t修改时间戳\t摘要` | 只读 |
| `--delete <清单\|->` | 单机执行：移进本机 `logs/trash/<时间戳>/<目录名>/`，同名子目录跟着走，写删除记录 | 写 |

`--purge` 执行 = 把同一份清单发给每台连上的机器（本机直接调，其他 `ssh … --delete -`），各台自己占锁、自己进回收站。协调端本身不占锁（否则本机那份 `--delete` 抢不到锁）；某台正在同步时它的 `--delete` 会报「另一次同步进行中」，协调端记为 `busy`，靠删除记录补。

### 「当前用户」怎么认

portman 是多人共用账号，`~/.claude/projects/` 里有 cuijianshun、pengminghui、yangchaohuan 等人的几十个目录。当前用户 = workspace 的上一级（`USER_ROOT=/home/portman/users/wuan`）。一个会话算当前用户的，要同时满足：

1. 所在目录名是 `mangle(USER_ROOT)` 或 `mangle(USER_ROOT)-*`（即在 `~/users/wuan` 或其下任意目录启动的会话；实测本机有 4 个：`~/users/wuan`、workspace、workspace/fms-server、workspace/psa-ahtfms）；
2. 会话里记的第一个 `"cwd"` 在 `USER_ROOT` 之下。目录名编码有歧义（`/users/wuan-x` 与 `/users/wuan/x` 编码后同名），以 cwd 为准；没记 cwd 的会话只认 workspace 自己的目录。

实施时查过：`/home/portman/users/` 下没有别的以 wuan 开头的用户；当前用户的 62 个会话全都记了 cwd。`memory/` 只在各目录顶层 `*.jsonl` 之外，永远不进候选。

### 选择规则

- **older 按并集里的最新改动算**：同一个会话在 A 上是 100 天前、在 B 上刚续过，就不算旧，不删。否则删了 A 上的旧副本，B 上的新副本又会同步回来。
- **正在使用保护**：最后改动在 30 分钟内（`SYNC_SESSIONS_PROTECT_MIN`）的拒删（`in-use`）——列表里最新的那条通常就是当前会话。`--delete` 在每台还会再查一遍；`SYNC_SESSIONS_FORCE=1` 可跳过，skill 禁止用。
- **list 的解析**：先按完整 UUID / 文件名精确匹配，没有再按 ≥8 位前缀匹配；匹配多个记 `ambiguous`；别人的会话在并集里本来就没有，记 `not-found`（不暴露它存在）。

### 空删除（2026-09-28 用户追加要求）

同一个会话常常只在部分机器上有：workspace 以外的目录不参与同步（实测「~」「fms-server」「psa-ahtfms」目录的会话只在 dev15 / dev16 上）、新开的会话还没同步过去、某台刚接入（dev14 只有 1 个会话）。所以执行时**每台连上的机器都收到同一份清单**，那台没有的记 `not-found`——这叫空删除，是正常结果，不计入「出错」、不影响退出码；workspace 目录的条目仍会写删除记录，保证以后也不会从别处拉回来。协调端用并集里的「在哪几台」算出每台本来有几个，`exec` 行写成「这台有 N 个，另 M 个它本来就没有（空删除，正常）」，汇报时照这个口径。

### 删除记录（tombstone）

问题：并集同步只拉不推，删除时没连上的机器 X 还留着会话 S；X 一回来，别的机器下一次同步会从 X 把 S 拉回来——等于没删。旧做法是 skill 层记 `pending-deletes-*.txt` 靠人工重跑，容易忘，而且 cron 同步不看它。

做法：`--delete` 对 workspace 目录（唯一参与同步的目录）里的条目——删掉的和本机本来就没有的都算——往 `<SRC>/.tombstones/<时间戳>-<机器>.txt` 追加文件名。`.tombstones/` 在同步目录里，随 rsync 传到每台。同步时：

1. 拉之前把删除记录里的会话（`/<uuid>.jsonl` 与 `/<uuid>/`）加进 rsync 的 `--exclude-from`：别的机器还没补删时，不会被拉回来；
2. 拉完后「补删」：删除记录里的会话本机还有的（30 分钟内在写的除外），移进 `logs/trash/<时间戳>-tombstone/`，结果多一行 `purged local`（不计入按机器的计数）。

所以 X 回来后，它自己的下一次同步会先拉到删除记录、再补删 S；在它补删之前，别的机器也不会从它那拉 S。workspace 以外的目录不参与同步，没有「被拉回来」的问题；没连上的机器上的那部分，等它在线后再跑一次同样的 `--purge` 即可（输出的 `pending` 行会这样提示）。

删除记录永不过期（每条一行文件名，量很小）。代价：删掉后又想恢复，要把会话拷回去**并**从每台的 `.tombstones/*.txt` 删掉那一行，否则下次同步会再次补删（SKILL.md 写了恢复步骤）。

### 测试（`test-sync-sessions.sh`，124 断言，四台已部署并通过）

假机器钩子 `SYNC_SESSIONS_FAKE_HOSTS=<目录>`：`<目录>/<别名>/{projects,logs}` 当作那台，目录不存在 = 连不上。覆盖：并集与「在哪几台」；older 按各台最新改动（别处刚续过的不删）；workspace 以外的当前用户目录也删；别人的目录、目录名撞前缀但 cwd 不对的、`memory/` 都不列不删；各台各进自己的回收站、各写删除记录；只有 workspace 目录写删除记录；没连上的记 `pending`、退出码 1；list 的前缀命中 / `in-use` / `not-found` / `bad-name`；离线机器回来后已删的不被拉回、本机残留被补删；空删除（只在 dev13 上的会话：dev15 / dev16 报空删除、不算出错、exit 0、本机也记删除记录）；range 的相对时间、绝对日期、写反对调、到 now 时正在用的拒删、缺止点报用法、`--yes` 只删段内的。

踩过的两个坑（都已有用例盯住）：① mawk（dev15 / dev13 的默认 awk）里 `hs[r] = (r in hs) ? … : …` 会先建出左边的元素，`in` 永远为真，「在哪几台」多出前导逗号——改成显式 if/else；② 并行 ssh 列会话时 ssh 会吃掉本机 stdin，`--purge list -` 的清单被吞，结果「0 个会话 0 个拒绝」——改为先把清单读进临时文件、ssh 接 `/dev/null`；假机器也模拟吃 stdin，测试脚本开头 `exec </dev/null` 防挂住。

## 不做的事（YAGNI）

- 同步不 `--delete`：删除走专门的 `--purge`（见「跨机删除」），不靠 rsync 传播。
- 不同步 `~/.claude/history.jsonl`（全局文件，含其他人的项目）、不同步 `~/.claude` 其他目录（plans、tasks、file-history 等）。
- 不推：本机不写远程磁盘。
- 不做多 workspace：只管脚本所在的这个 workspace。
- 不并行 rsync、不做通知。

## 测试（test-sync-sessions.sh 覆盖 1–4，5–7 手工）

1. `--dry-run` 输出每台一行，类别在表内，不写 last-sync-sessions.txt。
2. 在临时目录构造两份「session 目录」模拟本机与对方（用 `rsync` 本地路径而不是 ssh）：对方独有 uuid → 新增；同名文件对方 mtime 更新 → 覆盖；本机更新 → 不覆盖；本机独有 → 保留。
3. MEMORY.md：本机 `A(a) B(b-old)`，对方 `A(a 旧正文) B(b-new) C(c)` 且只有 `b.md`/`c.md` 比本机新 → 结果 `A(a) B(b-new) C(c)`：正文更新的换文字、没更新的保留本机、独有的追加；再同步一次 → 文件不重写（mtime 不变）。
4. 第二个进程同时跑 → 「另一次 session 同步进行中」退出 0。
5. 正式跑一遍，本机 `ls` 出现 dev13 的 2 个 uuid，`claude --resume` 列表里能看到。
6. 活跃会话 jsonl 同步前后 `wc -l` 不减少。
7. 三台 crontab 各恰好一行 `wuan sync-sessions`。
