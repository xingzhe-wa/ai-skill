# sync-repos 设计（2026-09-20）

每天凌晨 1 点自动把 workspace 下所有 git 仓库同步到远端最新，也能在 Claude Code 里用 `/sync-repos` 手动触发，开会话时看到上次同步结果。

## 结论先行

- Claude Code 的 hook 只响应会话事件，没有定时触发；`/schedule` 是云端 routine，碰不到本机磁盘。定时那一半用系统 cron。
- 「拉取」定义为 **只 fetch**（2026-09-24 起，见「只 fetch」一节；此前是 fetch + 干净仓快进）：已有的仓只 `git fetch --prune origin`，不 merge、不碰工作区与本地分支，只报告「拉到几个新提交、工作区落后远端几个」。缺失的仓照常克隆。
- 只有一个脚本干活，cron / skill / hook 三个入口都调它。
- （2026-09-23 追加）git 同步之前先做**多机并集**：从 `hosts.conf` 里其他每台克隆本机缺的仓、拉仓外独立文件，只拉不推。见文末「多机并集」。

## 结构

```
workspace/
├── .claude/settings.json              SessionStart hook
├── .claude/skills/sync-repos/
│   ├── SKILL.md                       /sync-repos [status]
│   ├── sync-repos.sh                  唯一执行体
│   └── DESIGN.md                      本文件
└── logs/
    ├── sync-YYYY-MM-DD.log            逐仓详细日志（含 git 输出），按天追加，保留 7 天
    ├── cron-YYYY-MM-DD.log            --cron 模式的 stdout/stderr 兜底，保留 7 天
    ├── backup/<日期>/<机器>/           rsync 覆盖掉的仓外文件旧版本，保留 7 天
    ├── trash/<时间戳>/                 --delete 的回收站，保留 7 天
    ├── last-sync.txt                  最近一次正式运行的摘要，hook 和 skill 只读它
    └── .lock                          flock 锁文件

整个 `logs/` 删掉也无妨（用户 2026-09-24：「logs 没有用，还占空间」）：下次运行自己重建，只是丢掉 last-sync.txt 和欠删清单。
```

## 脚本 `sync-repos.sh`

### 环境（不继承登录 shell，全部显式）

- `WS` 由脚本自身位置推导（`.claude/skills/sync-repos` 上三级），不写死。
- `PATH=/home/portman/.local/git/current/bin:/home/portman/.local/git-lfs/current/bin:/usr/local/bin:/usr/bin:/bin`。交互用的 git 2.55 和 git-lfs 都在 `~/.local` 下，系统 `/usr/bin/git` 是老版本，必须把新 git 放最前面。
- `unset` 所有 `HTTP(S)_PROXY / http(s)_proxy / ALL_PROXY`。只访问内网 git.fabu.ai（192.168.3.100），普通对象走不走代理都通，LFS 经代理会 502，去掉代理最干净。
- `GIT_TERMINAL_PROMPT=0`（凭据在 store 里，缺凭据直接失败而不是挂住）、`TZ=Asia/Shanghai`、`LANG=C.UTF-8`、`HOME=/home/portman`。
- `set -u`，不 `set -e`：单仓失败不影响其他仓。

### 发现仓库

脚本里的 `LIST_REPOS`（一段 bash，本机直接跑、peer 上经 `ssh bash -s` 跑、`--delete` 的作用域判断也用它，三处同一口径）从 workspace 根递归：目录里有 `.git`（目录或文件）就记为仓并**停止下探**，否则继续往下；不进 `logs/`、`node_modules`、`.git`、`.sync-clone-tmp`、符号链接目录。**不限层数**。

2026-09-24 前是 `find -mindepth 2 -maxdepth 3`：第 4 层以下的仓会漏掉，而 rsync 排除表也是按它生成的，漏掉的仓会被当仓外文件把代码拷走，违反「仓只走 git」。仓里的嵌套仓 / 子模块（如 dev16 上 simulation_v2/simulation_world/* 这 4 个第 5 层的）归父仓管，不单独处理，与以前一致。

### 并发与超时

- `flock -n` 占 `logs/.lock`，拿不到锁就打印「另一次同步进行中」退出 0。
- 每仓 `timeout 300` 包住 fetch。

### 逐仓判定（2026-09-24 起只 fetch）

| 顺序 | 条件 | 类别 | 计入 |
|---|---|---|---|
| 1 | `git rev-parse --verify -q HEAD` 失败（HEAD 未出生） | `empty` | skipped。当前命中 np-fms/fms-deploy、psa-ahtfms/esbsdk（远端也是空的） |
| 2 | `git -c gc.auto=0 -c maintenance.auto=false fetch --prune origin` 非 0 | `fetch-failed` | failed |
| 3 | detached HEAD | `detached` | skipped（已 fetch） |
| 4 | 当前分支没有上游 | `no-upstream` | skipped（已 fetch） |
| 5 | 上游在 fetch 前后变了 | `fetched +N（工作区落后 B / 领先 A）` | updated |
| 6 | 上游没变 | `unchanged`，说明列照样写「工作区落后 B / 领先 A」 | up-to-date |

N = fetch 前后上游 ref 之间的提交数；B / A = `rev-list --count HEAD..@{u}` / `@{u}..HEAD`。说明列带「落后」的仓数记进摘要行 `behind=N`，`--status` 与弹窗据此提示「N 个仓工作区落后远端」。

### 输出

- 日志文件 `logs/sync-YYYY-MM-DD.log`：运行头（时间、模式）、每仓一行分类 + git 原始输出、结尾汇总。
- stdout：每仓一行分类 + 结尾汇总（skill 看这个；`--cron` 时进 `cron-<日期>.log`）。
- `logs/last-sync.txt`（仅正式运行写，dry-run 不写）：
  ```
  2026-09-24 01:00:12 | updated=2 up-to-date=27 skipped=3 failed=0 behind=3 | 6s
  fetched        np-fms/fms-server                master           +4（工作区落后 4）
  unchanged      hdmap_service                    master           工作区落后 18
  unchanged      np-fms/fms-protocol              master
  no-upstream    psa-ahtfms/fms-server            feat/x
  empty          np-fms/fms-deploy
  ```
  第一行是摘要，`--status` 只读它。
- 每次正式运行结束清理 7 天前的 `sync-*.log`、`cron*.log`、`trash/*`、`backup/*`（`-mtime +6`）。`last-sync.txt`、锁、`pending-deletes-*.txt` 不是日志，不删。

### 参数

| 调用 | 行为 | 退出码 |
|---|---|---|
| 无参 | 完整同步，写 last-sync.txt | failed=0 → 0，否则 1 |
| `--cron` | 同无参，但 stdout/stderr 自己追加进 `logs/cron-<日期>.log`（先 `mkdir -p logs`） | 同上 |
| `--dry-run` | 仓照常 fetch（fetch 本就是唯一允许的操作）；克隆只报 `would-clone`，仓外文件 `rsync -n`；不写 last-sync.txt | 同上 |
| `--status` | 读 last-sync.txt 首行，打印一行摘要；超过 24h 附「已 Nh 未同步」；文件不存在打印「尚未运行过」 | 恒 0，不能让会话启动失败 |

`--status` 输出示例：
```
repo 同步：09-24 01:00 完成，2 有更新 / 27 无变化 / 3 跳过 / 0 失败，3 个仓工作区落后远端（只 fetch 不合并）。详情 /sync-repos status
```

## 入口一：cron

共用 crontab（本机 portman 账号多人共用）追加一行，行尾带标识便于认领和删除：

```
0 1 * * * /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh --cron # wuan sync-repos
```

cron 行**不做重定向**（2026-09-24 改）：原来是 `>> logs/cron.log 2>&1`，用户把整个 `logs/` 删掉后，shell 打开重定向失败，脚本根本不启动，也没有任何报错。现在由 `--cron` 在脚本里先建目录再重定向。三台都已换成这一行（sync-sessions 同理，`10 1 * * * … sync-sessions.sh --cron # wuan sync-sessions`）。

系统时区已是 Asia/Shanghai。写入方式 `crontab -l` 拼接新行后回灌，不改别人的行；加之前 grep 标识防重复。

## 入口二：skill `/sync-repos`

`.claude/skills/sync-repos/SKILL.md`，workspace 级，与 temp-doc 同级。

- `/sync-repos`：跑脚本（无参），再读 `logs/last-sync.txt`，然后**必须用 AskUserQuestion 弹一个结果对话框**（2026-09-20 追加：用户要求手动触发时有弹窗，没有更新也要弹）。正文是摘要 + 更新列表 + 失败列表，选项「知道了 / 看逐仓明细 / 看失败原因」，用户选了再展开。锁冲突也弹。VS Code 里 Claude Code 没有原生 toast 可用，hook 的 systemMessage 只是行内消息，AskUserQuestion 是唯一真正的模态。
- `/sync-repos status`：不跑，只读 last-sync.txt 文字汇报，不弹窗。
- cron 运行不经过 Claude，天然无弹窗。
- 触发词：「同步代码」「拉一下所有仓」「更新 workspace」「/sync-repos」。

## 入口三：SessionStart hook

`workspace/.claude/settings.json`：

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "startup|resume",
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/skills/sync-repos/sync-repos.sh --status",
            "timeout": 15
          }
        ]
      }
    ]
  }
}
```

stdout 一行直接进上下文。只读文件，不做网络操作，所以对启动速度无影响。

## 错误处理

- 凭据失效表现为所有仓集中 `fetch-failed`：汇总里当 failed ≥ 仓数一半时加一句「疑似凭据或网络问题，检查 /home/portman/users/wuan/.git-credentials 与 git.fabu.ai 连通」。
- 脚本任何地方不打印凭据；LFS batch 响应会回显 Basic 头，日志只记 git 的 stderr 摘要不记响应体。
- `--status` 任何异常都吞掉退出 0。

## 测试

自动化：`test-sync-repos.sh`（97 断言，临时目录 fixture，不碰真实 workspace；`SYNC_REPOS_JOBS=1` 再跑一遍覆盖串行路径）。手工：
1. `--dry-run` 跑一遍，核对分类：2 `empty`，其余 `fetched` / `unchanged` / `no-upstream`。
2. 正式跑一遍，抽一个 `fetched` 仓确认 `HEAD` 没动、`origin/<branch>` 已更新；`last-sync.txt` 首行格式正确。
3. 手动执行 `--status` 得到一行；把 last-sync.txt 首行时间改成 2 天前再跑一次，出现「已 Nh 未同步」；删掉文件再跑，出现「尚未运行过」。
4. 第二个终端同时跑脚本，得到「另一次同步进行中」。
5. `crontab -l | grep 'wuan sync-repos'` 恰好一行。
6. 新开一个 workspace 会话，上下文里出现摘要行。

## 多机（2026-09-20 追加：dev16、dev13）

三台开发机（htycpu15 本机、dev16 = 192.168.50.16、dev13 = 192.168.50.13）用户、路径完全一致（portman，`~/users/wuan/workspace`）。方案是**每台自治、本机远程触发**：

- 脚本已可移植：`HOME` 缺省从 passwd 取；`~/.local` 下有新版 git / git-lfs 就放 PATH 最前，没有就用系统的。换机器不用改一行。
- **凭据与 LFS 不依赖机器上的 gitconfig**：脚本用 `GIT_CONFIG_COUNT/KEY_n/VALUE_n`（git ≥ 2.31 的命令行级配置）在运行时注入 `credential.helper = store --file <workspace 上一级>/.git-credentials`（三台都是 `~/users/wuan/.git-credentials`，文件本来就在）和 `filter.lfs.*` 四项，只对本次同步生效。原因：dev16 / dev13 没有 `~/.gitconfig`，24 个仓里只有 3–4 个在仓内单独配了 credential.helper，其余 fetch 会「could not read Username」；而 portman 是多人共用账号，往那两台的全局 gitconfig 写东西会影响别人（auto mode 的安全分类器也拦了这一步）。用户自己交互用 git 若想免输密码，可自行在那两台加 `includeIf "gitdir:/home/portman/users/wuan/"` 指向一个只含 credential.helper 的文件，范围限定在自己目录。
- 部署 = 把 `.claude/skills/sync-repos/` 整个目录 scp 到那台的同一路径，先跑 `--dry-run` 核对分类，再各自 crontab 追加带 `# wuan sync-repos` 标识的 `0 1 * * *` 一行。那边不需要装 Claude Code，cron 和脚本就够。
- **SSH 两两免密由 `ssh-mesh.sh` + `hosts.conf` 维护**（2026-09-20 追加）。`hosts.conf` 是机器表的唯一事实来源；`ssh-mesh.sh check` 只读，打印 N×N 免密矩阵；`apply` 幂等地补齐每台的 `~/.ssh/id_ed25519`（缺就生成）、`authorized_keys`（互加）、`~/.ssh/config` 别名，再 check。在表里任一台上跑都行；它够不着的机器不会中断流程，而是打印需要人工在那台执行的一条授权命令（把当前这台的公钥加进去），加完重跑即可。取舍：不塞进 sync-repos.sh（cron 每晚跑的脚本不该带管理逻辑），也不单独成 skill（机器表会存两份）。
- **执行者不必在机器表里（2026-09-28 追加）**：本机 IP 不在 `hosts.conf` 时不再退出，而是进入**外部操作机模式**——`ME` 为空，所有机器一律走 ssh，`rx()` 逻辑不变。这样可以在用户的 Mac 上跑，而全新机器往往只有 Mac 的公钥（装机时带的），成员机反而够不着它。配套的可移植性：成员机之间仍锁定 `~/.ssh/id_ed25519`，操作机用 ssh 默认身份/agent（`SSH_MESH_KEY` 可显式指定）；去掉了 `declare -A`（macOS 自带 bash 3.2 没有关联数组，改用位置数组 + `idx_of`/`ip_of`）和 `base64 -w0`（BSD base64 没有 `-w`，改 `base64 | tr -d '\n'`）；`hostname -I` 在 macOS 上不存在，取不到 IP 就静默进操作机模式。离线冒烟测试见同目录 `test-ssh-mesh.sh`（假机器表 + 桩 `hostname`，只有成员机回归那条真连机器）。
- **加一台新机器 = 跑 `add-host.sh <别名> <IP>`（2026-09-28 加）**。脚本常驻用户 Mac（一次性安装：`ssh portman@192.168.50.13 'cat ~/users/wuan/workspace/.claude/skills/sync-repos/add-host.sh' > ~/bin/add-host.sh && chmod +x ~/bin/add-host.sh`），本体同时留在 skill 目录里随并集同步，改了随时重装。它把下面这段固化成五步：探测新机 → 从种子机取**最新**的 `ssh-mesh.sh` + `hosts.conf` → 在临时副本上登记 → 跑 `apply` → **矩阵全通才**写回权威 `hosts.conf`。任何一步失败都不碰权威表，幂等可反复跑；种子机默认 `192.168.50.13`，第三个参数可换。
  下面是它内部等价的手工命令，排查时用得上（在能 ssh 到全部机器的地方跑；通常是用户的 Mac，因为全新机器往往只有 Mac 的公钥，成员机反而够不着它）：
  ```bash
  SEED=192.168.50.13    # 任一台现有成员机
  NEW="dev14  192.168.50.14"

  # 1. 取最新脚本 + 机器表（脚本不在 Mac 上留常驻副本，永远取最新的）
  mkdir -p /tmp/mesh && ssh portman@$SEED 'cd ~/users/wuan/workspace/.claude/skills/sync-repos && tar cf - ssh-mesh.sh hosts.conf' | tar xf - -C /tmp/mesh

  # 2. 先在【临时副本】上加新机，跑 apply 验证互通
  echo "$NEW" >> /tmp/mesh/hosts.conf
  SSH_MESH_CONF=/tmp/mesh/hosts.conf bash /tmp/mesh/ssh-mesh.sh apply

  # 3. 矩阵全 ok 之后，再把这行写进权威机器表（幂等，重复跑不会写两遍）
  ssh portman@$SEED "grep -q '^dev14 ' ~/users/wuan/workspace/.claude/skills/sync-repos/hosts.conf || \
    echo '$NEW' >> ~/users/wuan/workspace/.claude/skills/sync-repos/hosts.conf"
  ```
  `apply` 干的正是「新机加上所有现有机器的公钥、每台现有机器加上新机的公钥」，外带补 `~/.ssh/config` 别名，最后打 N×N 矩阵验收。幂等，可反复跑。在成员机上跑就省掉 `SSH_MESH_CONF`，前提是那台能 ssh 到新机。
  **为什么先改临时副本、成功了再写权威表**：`apply` 必须能读到新机那一行才会去连它，所以行一定在前；但权威 `hosts.conf` 一改，各成员机的每次同步就会开始连新机，没打通就会一路记 `unreachable`（计 failed、退出码 1）。分成「临时副本验证 → 成功后落权威表」就没有这个窗口；万一第 2 步没通，临时副本一删，什么都没发生。
- **加进机器表 ≠ 参与同步**：新机只是进了表、还没有 workspace，各成员机对它记 `no-data`（算 skipped，无副作用）。让它真正参与同步是另一件事——装 `~/.local/git` + `git-lfs`（系统 git 2.17 不支持 `GIT_CONFIG_COUNT`，要 ≥2.31）、拷 `~/users/wuan/.git-credentials`（在 workspace 外，永远不会被并集同步）、搬 `sync-repos/` 目录、首跑、加 cron。按需做，不在本流程里。
- 手动触发：`/sync-repos dev16|dev13|all`，skill 通过 `ssh -o BatchMode=yes <host> <脚本路径>` 远程执行，stdout 与本地同格式，弹窗按机器分段。
- SessionStart hook 只报本机，不去 ssh（会拖慢会话启动，且远程不可达时没意义）。
- 不做：本机集中式逐仓远程 git（凭据、LFS 环境都在各机上，且本机不在线时其他机器就不同步）。

## 多机并集（2026-09-23 追加）

起因：dev16 上 temp-doc 约定改成「文档落 workspace 根的 `docs/`，不进任何仓」，加上新 skill、`.specstory/`、两个只在 dev16 克隆过的仓，这些都不在 git 里，逐仓 fetch 同步不到别的机器。

方案与 sync-sessions 同构：**每台自治、只拉不推**，三台各跑一轮后都是并集。放在 sync-repos.sh 里、git 循环之前，不单独成脚本（仓列表、机器表、cron 都共用）。

### 流程（对 `hosts.conf` 里除本机外的每一台；第 1 步各台并行，2、3 步串行）

1. **列对方的仓**（各台并行预取，见「并发」）：`ssh <机器> bash -s -- $WS`，stdin 喂与本机同一段 `LIST_REPOS`（见「发现仓库」），每仓输出 `<相对路径>\t<remote.origin.url>`。ssh 255 → `unreachable`；对方没有 workspace（退出 3）→ `no-data`，跳过不算失败。
2. **克隆本机缺的仓**（用户 2026-09-23 选定：自动从 origin 克隆，不从 peer 拷目录——拷目录会带上对方的本地分支、未提交改动和仓内配置）：本机 `$WS/<rel>/.git` 不存在就 `git clone <url>` 到 `$WS/.sync-clone-tmp/` 下，成功再 `mv` 到位；失败或被 `timeout 3600` 杀掉就删临时目录，不留半截仓。凭据、LFS 过滤器与 fetch 一样由 `GIT_CONFIG_*` 注入。本机同路径已被非仓目录占用 → `clone-failed`，不覆盖。本次克隆的仓不再进后面的 fetch 循环，也不会因为第二台也有而重复克隆。
3. **拉仓外独立文件**：
   ```
   rsync -a -c --update --itemize-changes --exclude-from=<排除表> <机器>:$WS/ $WS/
   ```
   - **范围（用户 2026-09-23 定）**：项目相关的产出全同步——文档 / 分析、脚本、skill、hook（`.claude/settings.json`）、agent 相关（`.specstory/`）、编辑器项目配置；日志不同步；**Linux 系统级 / 服务器相关的配置不同步**，因为换一台机器可能不适配。系统级配置（`~/.bashrc`、`~/.ssh`、`~/.gitconfig`、`/etc`、crontab）本来就不在 workspace 里，脚本不碰；workspace 里跟机器绑定的只有下面排除表里那几样。（当天曾误解成「`.` 开头的一律不同步」，收紧过一版，随即按用户澄清改回。）
   - 排除表 = `/logs/`（每台自己的日志、锁）+ `/.claude/settings.local.json`（权限条目里写死了本机 `/tmp/claude-<uid>/…` 路径，三台 uid 不同）+ `node_modules/`、`__pycache__/`、`venv/`、`.venv/`（按机器安装的依赖 / 运行环境）+ 任何 `.git`（仓内部走 git）+ `/.sync-clone-tmp/` + 两边所有仓目录（锚定 `/<rel>/`）。
   - 三台都是 x86_64 Linux，`.specstory/bin/specstory` 这类二进制可以通用；加入异构机器时要重新审视。
   - `--update`：同名文件只在对方更新时覆盖；永不 `--delete`。被覆盖的旧版本经 `--backup --backup-dir=logs/backup/<日期>/<机器>/` 留底（2026-09-24 加：skill / hook 会自动执行，一台改坏会一夜扩散到三台；两台同时改同一文件时旧的一方也不再静默丢失），保留 7 天。`-c` 按内容比：三台上 skill 文件常有「内容相同、mtime 不同」（scp 不带 -p），只比 mtime 会每次都报更新。
   - 仓内未跟踪文件不同步（实施时三台都是 0；仓内的东西该走 git）。
4. 每台一行结果，仓列写 `@<机器>`：`files-synced`（`+N new ~M updated`）/ `files-same` / `files-failed`。

### 类别补充

| 类别 | 计入 | 含义 |
|---|---|---|
| `cloned` / `would-clone` | updated | 已克隆 / dry-run 下本应克隆 |
| `files-synced` / `would-sync` | updated | 拉到仓外文件 / dry-run 下本应拉 |
| `files-same` | up-to-date | 没有需要拉的仓外文件 |
| `no-data` | skipped | 对方没有这个 workspace |
| `clone-failed` / `files-failed` / `unreachable` | failed | 看日志；`unreachable` 说明是 ssh stderr 末行 |

摘要行格式不变（`updated=N up-to-date=N skipped=N failed=N`），`--status` 与 SessionStart hook 不用改。

### 副作用与约束

- **skill 自身也在并集里**：`.claude/skills/` 是仓外文件，在任一台改了 sync-repos / temp-doc 等 skill，其他机器下一次同步就会拉到（rsync 先写临时文件再 rename，正在运行的 bash 读的是旧 inode，不受影响）。所以「部署」只在第一次需要手动 scp（旧脚本不会拉新脚本），之后改一台即可。反过来，改坏了也会传播，改脚本后先跑 `test-sync-repos.sh`。
- 仓内的未提交改动 / 未跟踪文件不同步：会弄脏别的机器的工作区，也可能覆盖那边正在进行的工作；仓里的代码走 git（提交 + 推送）。
- 同一文件两台都改了，mtime 新的赢；输的那份在 `logs/backup/` 留 7 天。需要多端并发编辑的东西应该进 git。三台时钟实测偏差 < 10ms 且都开了 NTP（2026-09-24），mtime 判新旧可靠。
- 删除不传播：一台删掉的文件会被别的机器再拉回来，想删要三台都删。
- 本机 IP 不在 `hosts.conf` 里时只打印「跳过多机并集」，git 同步照常。`SYNC_REPOS_HOSTS` 指向空文件即完全不做多机（测试脚本默认如此，防止测试真的 ssh 和克隆）。
- 首次克隆大仓耗时长：cron 无超时问题；skill 远程执行的 ssh 超时放到 1 小时，Bash 调用改为后台跑。
- 测试钩子 `SYNC_REPOS_FAKE_REMOTE=<目录>`：`<目录>/<别名>` 当作那台的 workspace，不走 ssh；`SYNC_REPOS_SELF` 指定本机别名。

## 接入一台新机器（2026-09-28 追加）

起因：dev14 用 `add-host.sh` 进了互通网和机器表之后，例行同步对它只报一句 `files-same`——因为并集是「只拉不推」，dev13 从空的 dev14 拉到 0 个文件，逻辑没错但毫无意义；而 dev14 自己没有 skill 目录也没有 cron，永远不会去拉别人。这台机器会一直空着。

- **例行同步要能区分「未接入」**：列仓脚本加退出码 4——workspace 在、但里面**一个文件都没有**（空目录不算，刚装好的机器常带几个），记 `not-onboarded`（计入 skipped），说明里直接给出接入命令。判据故意只认「没有任何文件」：有文档没仓的机器仍是正常 peer，它的仓外文件该照拉。
- **`--bootstrap <别名>`**（显式命令，不进 cron；用户 2026-09-28 选定）：体检对端（可达、x86_64、rsync/flock、git ≥ 2.31、剩余空间 >10G）→ 安全闸（对端 workspace 里有文件就拒绝，`SYNC_REPOS_BOOTSTRAP_FORCE=1` 可越过）→ **只推两样**：`.claude/skills/`（含 sync-sessions）与 `.git-credentials`（凭据在 workspace 之外，并集同步永远碰不到它；用户选定自动拷）→ 远程跑一次完整同步 → 打印 cron 两行（共用账号，不自动加）。
  仓一律让对方自己从 origin 克隆，不从别人那儿拷目录——拷目录会带上对方的本地分支、未提交改动和仓内配置。
  不放进 cron 的理由同 delete：每晚自动往别的机器写东西太惊悚，而且首次要克隆 1.7G，不该混进例行同步。
- **git ≥ 2.31 是硬门槛**：低于它不认 `GIT_CONFIG_COUNT`，凭据注入会无声失效，30 个仓全部报 could not read Username。dev14 的系统 git 是 2.17，但 `~/.local/git/current` 是 2.55，体检优先取后者。

## 克隆并行化（2026-09-28 追加）

起因：接入新机器时克隆是绝对大头。实测 30 个仓 `.git` 合计 1.7G、检出后 4.4G，单仓吞吐约 11 MB/s（49M 的 fms-protocol 4.4 秒），串行约 3~4 分钟。

多机并集从「逐台：克隆→rsync」改成三段：

1. **各台并行列仓**（`probe_peers`，原有）
2. **`collect_peers`**：主 shell 里汇总「本机缺哪些仓」并用 `CLONED` 去重，同时把 unreachable / no-data / not-onboarded / 列仓失败各记一行。去重仍然只在主 shell 做，所以并行克隆不会重复克隆同一个仓——这正是原先「克隆不并行」那条理由的解法
3. **`clone_missing`**：并行克隆，并发度沿用 `SYNC_REPOS_JOBS`（默认 8）。复用逐仓 fetch 那套（子 shell 里把 `log`/`record` 改写成落文件，跑完按队列原顺序回放），所以 stdout、`last-sync.txt`、日志顺序与串行时逐字一致（测试里直接 `diff` 串行与并行的结果）
4. **`rsync_peer`**：逐台串行，保持不变——它和克隆都往同一个 workspace 写

下限是最大那个仓自己（fabutest/integration_test，747M 下载 + 1.75G 检出），并行救不了它，所以 8 路并行约 1.5~2 分钟。

**dev14 实测（2026-09-28 首次接入）**：`--bootstrap dev14` 全程 2 分 48 秒，其中远程首同步 166 秒——30 个仓里 25 个克隆成功，三台的仓外文件（dev15 +23、dev16 +125、dev13 ~2）全部拉齐。

**并行克隆失败要串行重试一次**（2026-09-28 dev14 实测后加）：8 路并行克隆 30 个仓时，git 会偶发内部断言
`BUG: refs/files-backend.c:3174: initial ref transaction called with existing refs`——首次接入 30 个仓挂了 5 个，重跑（5 路并发）又挂 2 个，
而**同一个仓串行克隆到同一路径必定成功**（对照实验做过：/tmp 与 `$WS/.sync-clone-tmp` 都试过，注入与不注入 LFS 过滤器都试过）。
与仓、凭据、文件系统都无关，只跟并发时序有关。所以并行跑完后把失败的仓串行重试一次，让这类瞬时失败在同一次运行里自愈；
「没有 origin」「同名路径被占」是确定性失败，不重试。重试结果直接覆盖那一行的 row 文件，所以输出里每个仓仍然只有一行，是最终结果。

**踩过的坑**：并行回放原先用 `IFS=$'\t' read` 取四个字段，而 tab 属于 IFS 空白字符，**连续 tab 会被折叠成一个**——克隆行的 branch 是空的，`from dev16` 就串到了分支列。改用 `\x1f` 分隔符。逐仓 fetch 的回放一直是同样的写法，只是它的行恰好没有「空 branch + 非空 detail」的组合，一直没暴露。

## 流式进度（2026-09-28 追加）

长任务（首次克隆、32 仓 fetch）原先要等全部跑完才一次性输出，中途看不到任何进度。

- 进度只走 **stderr**，统一 `>>> ` 前缀：stdout 是给 skill 解析的「逐仓一行 + 摘要」格式，不能掺东西；调用方过滤 `^>>>` 即可。
- 形式：`>>> [12/30] cloned psa-ahtfms/fms-server（8s）`。并行时完成顺序不定，计数用「往计数文件追加一个字节再 `wc -c`」保证原子。
- `--cron` 下关闭（cron.log 不需要逐条）。

## 并发（2026-09-23 追加）

起因：32 仓一轮 15s，其中逐仓 fetch 11s、多机并集 4s，几乎全是网络等待（每仓一次握手），CPU 和磁盘都闲着。

- **逐仓 fetch 并发跑**：并发度 `JOBS`（默认 8，`SYNC_REPOS_JOBS` 可调，`0`/`1` 退回串行）。每个仓一个子 shell，子 shell 里把 `log` / `record` 改写成往 `logs/.par.<pid>/<序号>.{log,row}` 落文件——`process_repo` 一行没改，也就不会漏掉哪条分支；主循环用 `jobs -rp` + `wait -n` 控制在 `JOBS` 个在跑。**全部跑完后按原顺序回放**：计数器 `n_updated` 等只在主 shell 里加（子 shell 改不了父进程变量），stdout 逐仓行、`last-sync.txt`、日志顺序都与串行时逐字一致。子进程被杀 / OOM 时那仓没有 `.row`，记 `fetch-failed 子进程无结果`，不会静默少一行。
- **各台「列仓」并行预取**：`probe_peers` 把每台的 ssh 列仓放进子 shell 同时跑，结果落 `logs/.peers.<pid>/<机器>.{list,rc}`，`sync_peer` 直接读。串行时每台关机都要单独等满 `ConnectTimeout=10`，两台就是 20s；并行后只等一次。缓存不在（单机、测试）时 `sync_peer` 仍会自己去列，行为不变。
- **克隆与 rsync 不并行**：两者都往同一个 workspace 写，且「本机缺哪些仓」的去重表 `CLONED` 必须在一个 shell 里维护；并行后第二台可能把同一个仓再克隆一遍。

实测（htycpu15，32 仓，全部已最新）：串行 15s → 并行 5.7s；其中 git 阶段 11s → 2.1s。有更新时收益更大。逐仓结果与串行完全一致（`diff` 过）。并发度 8 是网络等待型任务的经验值，git.fabu.ai 单机 8 连接无压力；真要压到更低可 `SYNC_REPOS_JOBS=4`。

## delete（2026-09-23 追加）

起因：并集同步只拉不推、永不 `--delete`，所以在一台上删文件没有意义——下次同步会从别的机器把它当「本机缺的新文件」拉回来。要真删就得三台一起删。

- **作用域只有仓外文件**（用户选定）：仓内走 git，`logs/` 本来就不同步，都由脚本直接拒绝（`refused`），不指望调用方自觉。清单里出现 `/开头`、`..`、仓内路径、`logs/` 一律拒绝并计数。
- **回收站放 `logs/trash/<时间戳>/`**，保留原相对路径，7 天后随日志清理一起删（用户手动删掉整个 `logs/` 时回收站和欠删清单也会一起没，属预期）。位置是关键：`logs/` 在 rsync 排除表里，回收站因此不会被别的机器当成新文件拉回来——放在同步范围内就等于没删。
- **脚本只做两件事**：`--list-deletable`（列候选，只读）与 `--delete <清单|->`（移进回收站）。选哪些、确认、跨机执行都在 skill 层，脚本不做交互——这样 cron、测试、远程 ssh 都能用同一套。`-` 表示从 stdin 读清单，远程执行时不用先传文件。
- **离线机器记待办**（用户选定）：ssh 不通的那台不删，清单追加去重写进本机 `logs/pending-deletes-<别名>.txt`，下次跑 delete 时先补删。不在同步时自动删——cron 静默删文件太惊悚。
- **`memory/` 不进 sync-sessions 的候选**（用户选定）：条目少、误删代价大，手工处理。
- 会话删除连同**同名子目录**一起走（sidechain 等），否则留下孤儿目录。

## 只 fetch（2026-09-24）

用户要求：「git 仓之外的东西全部同步；所有 git 仓只能 fetch，不能进行其他任何操作」「只要是被 git 管理的，是需要自动克隆的，只不过每个 git 仓内置行为是只能 fetch，这样才能避免 git 冲突」。

- **安全评估结论（当天做的）**：只 fetch 比快进更安全——fetch 只写 `.git/objects`、`refs/remotes/origin/*`、`FETCH_HEAD`，永远不碰工作区、暂存区、本地分支、stash。仓外文件并集不扩大信任边界：三台同一个 portman 账号、ssh 两两免密，能借同步塞坏文件的人本来就能直接 ssh 写；rsync 接收端不跟随符号链接（没开 `-K`），写不出 workspace；没有 `--delete`。三台都是 Ubuntu 18.04 / glibc 2.27 / x86_64。
- **做到「只 fetch」的细节**：去掉 `merge --ff-only`；去掉 `git status`（它会顺手回写 `.git/index` 的 stat 缓存），全局 `GIT_OPTIONAL_LOCKS=0`；fetch 加 `-c gc.auto=0 -c maintenance.auto=false`，不让它顺带 `gc --auto` / maintenance（重打包、清对象）；`-c` 经 `GIT_CONFIG_PARAMETERS` 传到子模块的 fetch。`--prune` 保留：它只删已消失的 `refs/remotes/origin/*`，属于 fetch 本身。剩下的 `rev-parse` / `rev-list` / `symbolic-ref` 都是只读。
- **克隆是例外但不冲突**：缺的仓仍自动克隆（用户明确要）；克隆出来的仓从下一轮起同样只 fetch。
- **后果**：工作区不会自动前进，要用新代码得自己 `git merge` / `pull`。所以结果里报「工作区落后 N」、摘要行带 `behind=N`，SessionStart 那行也会提示。
- 测试：`test-sync-repos.sh` 断言 fetch 后 HEAD、工作区文件、本地改动、`.git/index` 的 mtime、本地提交都不变，日志里没有 merge。

## 不做的事（YAGNI）

- 不做 merge / pull / rebase / stash，不自动处理任何落后或分叉（只 fetch）。
- 不做 fetch 之外的并行化：rsync 与克隆都写同一个 workspace，串行更安全（见「并发（2026-09-23 追加）」）。
- 不做通知（邮件 / IM），日志和会话摘要足够。
- 不维护仓库白名单 / 黑名单。
