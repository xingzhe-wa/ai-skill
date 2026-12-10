#!/usr/bin/env bash
# sync-repos.sh — 同步 workspace：先从 hosts.conf 里其他机器取并集（克隆本机缺的仓、拉仓外文件），再对所有已有的仓只 git fetch（不合并、不动工作区）。设计见同目录 DESIGN.md。
# 用法: sync-repos.sh            完整同步，写 logs/last-sync.txt
#       sync-repos.sh --cron     同上，stdout/stderr 自己写进 logs/cron-<日期>.log（cron 用，不依赖 logs/ 事先存在）
#       sync-repos.sh --dry-run  仓照常 fetch；克隆与仓外文件只预演（rsync -n），不写 last-sync.txt
#       sync-repos.sh --status   打印上次同步的一行摘要（SessionStart hook 用），恒退出 0
#       sync-repos.sh --list-deletable        列可删的仓外文件（路径\t字节\t修改时间），只读
#       sync-repos.sh --delete <清单文件>     把清单里的仓外文件移进 logs/trash/<时间戳>/，7 天后随日志清理
#       sync-repos.sh --bootstrap <别名>      把一台 workspace 为空的新机器接入：推 skill 目录 + 凭据，再远程跑一次首同步
set -u

# ---------- 环境：cron 里什么都没有，全部显式 ----------
SKILL_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WS=${SYNC_REPOS_WS:-$(cd "$SKILL_DIR/../../.." && pwd)}
LOGDIR="$WS/logs"
HOSTS=${SYNC_REPOS_HOSTS:-$SKILL_DIR/hosts.conf}
# 测试钩子：设了就不走 ssh，把 $FAKE_REMOTE/<别名> 当作那台机器的 workspace
FAKE_REMOTE=${SYNC_REPOS_FAKE_REMOTE:-}
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10)
# 逐仓 fetch 几乎全是网络等待，并发跑；0 或 1 = 退回串行
JOBS=${SYNC_REPOS_JOBS:-8}
export HOME=${HOME:-$(getent passwd "$(id -un)" | cut -d: -f6)}
# ~/.local 下若装了新版 git / git-lfs 就放最前（htycpu15 系统 git 是 2.17），没有就用系统的；换机器不用改
PATH=/usr/local/bin:/usr/bin:/bin
for d in "$HOME/.local/git-lfs/current/bin" "$HOME/.local/git/current/bin"; do [ -d "$d" ] && PATH="$d:$PATH"; done
export PATH
export TZ=Asia/Shanghai LANG=C.UTF-8 LC_ALL=C.UTF-8
export GIT_TERMINAL_PROMPT=0
# 已有的仓只允许 fetch（用户 2026-09-24 定）：只读查询不顺手回写 .git/index 等可选锁文件；
# fetch 不顺带触发 gc --auto / maintenance（-c 会随 GIT_CONFIG_PARAMETERS 传给子模块的 fetch）
export GIT_OPTIONAL_LOCKS=0
FETCH_CFG=(-c gc.auto=0 -c maintenance.auto=false)
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy
# 凭据：workspace 上一级的 .git-credentials（三台开发机都是 ~/users/wuan/.git-credentials）。
# 有就以「命令行配置」方式注入 credential.helper，只对本次同步生效，不改任何机器的 gitconfig。
# 同样方式注入 LFS 过滤器（等价于 git lfs install，但不落盘）：dev16 / dev13 没跑过 git lfs install，
# 没有过滤器时克隆会把 LFS 文件检出成指针。
CRED="$(dirname "$WS")/.git-credentials"
cfg_n=0
cfg_add() { export "GIT_CONFIG_KEY_${cfg_n}=$1" "GIT_CONFIG_VALUE_${cfg_n}=$2"; cfg_n=$((cfg_n + 1)); }
[ -r "$CRED" ] && cfg_add credential.helper "store --file $CRED"
if command -v git-lfs >/dev/null 2>&1; then
  cfg_add filter.lfs.clean   "git-lfs clean -- %f"
  cfg_add filter.lfs.smudge  "git-lfs smudge -- %f"
  cfg_add filter.lfs.process "git-lfs filter-process"
  cfg_add filter.lfs.required true
fi
export GIT_CONFIG_COUNT=$cfg_n

MODE=sync
case "${1:-}" in
  "")            ;;
  --cron)        CRON=1 ;;
  --dry-run)     MODE=dry-run ;;
  --bootstrap)   MODE=bootstrap; BHOST=${2:-}
                 [ -n "$BHOST" ] || { echo "用法: $0 --bootstrap <别名>（把一台 workspace 为空的新机器接入）" >&2; exit 2; } ;;
  --status)      MODE=status ;;
  --list-deletable) MODE=list-deletable ;;
  --delete)      MODE=delete; DLIST=${2:-}
                 [ "$DLIST" = - ] || [ -n "$DLIST" ] && [ "$DLIST" = - -o -r "$DLIST" ] \
                   || { echo "用法: $0 --delete <清单文件|->（- 表示从 stdin 读）" >&2; exit 2; } ;;
  -h|--help)     sed -n '2,9p' "$0"; exit 0 ;;
  *)             echo "unknown arg: $1" >&2; exit 2 ;;
esac
# cron 行不做重定向：logs/ 被整个删掉时 `>> logs/cron.log` 会让 shell 连脚本都不启动，且没有任何报错
if [ -n "${CRON:-}" ]; then mkdir -p "$LOGDIR" && exec >>"$LOGDIR/cron-$(date +%F).log" 2>&1; fi

# ---------- --status：只读 last-sync.txt 首行，任何异常都吞掉 ----------
status_line() {
  local f="$LOGDIR/last-sync.txt" first ts counts u a s fl b age_h msg
  if [ ! -r "$f" ]; then echo "repo 同步：尚未运行过，可跑 /sync-repos"; return 0; fi
  first=$(head -n1 "$f")
  ts=${first%% | *}
  counts=${first#* | }; counts=${counts%% | *}
  u=$(sed -n 's/.*updated=\([0-9]*\).*/\1/p' <<<"$counts")
  a=$(sed -n 's/.*up-to-date=\([0-9]*\).*/\1/p' <<<"$counts")
  s=$(sed -n 's/.*skipped=\([0-9]*\).*/\1/p' <<<"$counts")
  fl=$(sed -n 's/.*failed=\([0-9]*\).*/\1/p' <<<"$counts")
  b=$(sed -n 's/.*behind=\([0-9]*\).*/\1/p' <<<"$counts")
  age_h=$(( ( $(date +%s) - $(date -d "$ts" +%s 2>/dev/null || date +%s) ) / 3600 ))
  msg="repo 同步：${ts:5:11} 完成，${u:-?} 有更新 / ${a:-?} 无变化 / ${s:-?} 跳过 / ${fl:-?} 失败"
  [ "${b:-0}" -gt 0 ] && msg="$msg，${b} 个仓工作区落后远端（只 fetch 不合并）"
  msg="$msg。详情 /sync-repos status"
  [ "$age_h" -ge 24 ] && msg="$msg（已 ${age_h}h 未同步，可跑 /sync-repos）"
  echo "$msg"
}
if [ "$MODE" = status ]; then
  status_line 2>/dev/null || echo "repo 同步：状态读取失败，可跑 /sync-repos status"
  exit 0
fi

# ---------- 仓外文件：delete 的作用域 ----------
# 找仓：本机、peer、delete 共用这一段（peer 上经 ssh bash -s 执行）。输出「<相对路径>\t<origin URL>」，workspace 不存在退出 3。
# 不限层数，遇到含 .git 的目录就记下并停止下探（仓里的嵌套仓 / 子模块归父仓管）；不进 logs/、node_modules、符号链接目录。
# 原先是 find -mindepth 2 -maxdepth 3：更深的仓会漏掉，它的代码会被 rsync 当仓外文件拷走。
LIST_REPOS='cd "$1" 2>/dev/null || exit 3
walk() {
  local d
  for d in "$1"/* "$1"/.[!.]* "$1"/..?*; do
    [ -d "$d" ] && [ ! -L "$d" ] || continue
    case "${d##*/}" in .git|node_modules|.sync-clone-tmp) continue ;; esac
    [ "$d" = ./logs ] && continue
    if [ -e "$d/.git" ]; then printf "%s\t%s\n" "${d#./}" "$(git -C "$d" config --get remote.origin.url)"
    else walk "$d"; fi
  done
}
# workspace 在、但里面一个文件都没有（空目录不算）= 全新机器还没接入（与「连 workspace 都没有」的 3 区分开）。
# 判据只认「没有任何文件」：有文档没仓的机器仍然是正常 peer，它的仓外文件该照拉；
# 而刚装好的机器常带几个空目录（dev14 就有个空的 ai/），那不该算「已在使用」。
[ -z "$(find . -mindepth 1 -not -type d -print -quit 2>/dev/null)" ] && exit 4
walk . | LC_ALL=C sort'
# 仓目录（相对 WS）。仓内的东西只走 git，永远不在 delete 的候选里。
repo_rels() { bash -c "$LIST_REPOS" _ "$WS" | cut -f1; }
# 与 sync_peer 的 rsync 排除表同口径：仓目录、logs/、克隆临时目录、按机器装的依赖目录都不算仓外文件
list_deletable() {
  local prune=() r
  while read -r r; do [ -n "$r" ] && prune+=(-path "$WS/$r" -prune -o); done < <(repo_rels)
  find "$WS" "${prune[@]+"${prune[@]}"}" \
       -path "$WS/logs" -prune -o -path "$WS/.sync-clone-tmp" -prune -o \
       -path "$WS/.claude/settings.local.json" -prune -o \
       -name .git -prune -o -name node_modules -prune -o -name __pycache__ -prune -o \
       -name venv -prune -o -name .venv -prune -o \
       -type f -printf '%P\t%s\t%TY-%Tm-%Td %TH:%TM\n' | sort
}
if [ "$MODE" = list-deletable ]; then list_deletable; exit 0; fi

# ---------- sync / dry-run 主体：Task 2 追加在这里 ----------
mkdir -p "$LOGDIR"
exec 9>"$LOGDIR/.lock"
if ! flock -n 9; then
  echo "另一次同步进行中（$LOGDIR/.lock 被占用），本次退出"
  exit 0
fi

START=$(date +%s)
NOW=$(date '+%F %T')
LOG="$LOGDIR/sync-$(date +%F).log"
log() { printf '%s\n' "$*" >> "$LOG"; }        # 只进日志文件
say() { printf '%s\n' "$*"; log "$*"; }         # stdout + 日志文件
# 流式进度：只走 stderr、统一 '>>> ' 前缀，方便调用方过滤；cron 下关掉（cron.log 不需要逐条）。
# 走 stderr 是因为 stdout 是给 skill 解析的「逐仓一行 + 摘要」格式，不能掺东西。
PROGRESS=1; [ -n "${CRON:-}" ] && PROGRESS=0
PCNT="$LOGDIR/.prog.$$"
pnote() { [ "$PROGRESS" = 1 ] && printf '>>> %s\n' "$*" >&2; return 0; }
prog_reset() { : > "$PCNT"; }
prog()   {   # prog <总数> <文字>：完成一件就报一条（并行时顺序不定，计数用追加单字节保证原子）
  [ "$PROGRESS" = 1 ] || return 0
  printf '.' >> "$PCNT"
  printf '>>> [%s/%s] %s\n' "$(wc -c < "$PCNT" | tr -d ' ')" "$1" "$2" >&2
}

# ---------- --delete：清单里的仓外文件移进回收站 ----------
# 回收站放 logs/ 下，而 logs/ 在 rsync 排除表里——不然三台互相把回收站当新文件拉回来，等于没删。
if [ "$MODE" = delete ]; then
  say "===== $NOW sync-repos mode=delete ws=$WS ====="
  TRASH="$LOGDIR/trash/$(date '+%F-%H%M%S')"
  mapfile -t DEL_REPOS < <(repo_rels)
  in_repo() { local rel="$1" r; for r in ${DEL_REPOS[@]+"${DEL_REPOS[@]}"}; do case "$rel" in "$r"|"$r"/*) return 0 ;; esac; done; return 1; }
  d_ok=0 d_nf=0 d_ref=0 d_err=0
  dsay() { printf '%-14s %s\n' "$1" "$2"; log "$(printf '%-14s %s' "$1" "$2")"; }
  while IFS= read -r rel || [ -n "$rel" ]; do
    [ -n "$rel" ] || continue
    case "$rel" in
      /*|*..*|'~'*)      dsay refused "$rel  越界路径"; d_ref=$((d_ref+1)); continue ;;
      logs|logs/*)       dsay refused "$rel  logs/ 不参与同步，不用跨机删"; d_ref=$((d_ref+1)); continue ;;
      .claude/settings.local.json) dsay refused "$rel  机器专用配置，不参与同步"; d_ref=$((d_ref+1)); continue ;;
      .sync-clone-tmp/*) dsay refused "$rel  克隆临时目录"; d_ref=$((d_ref+1)); continue ;;
    esac
    if in_repo "$rel"; then dsay refused "$rel  仓内文件走 git，不跨机删"; d_ref=$((d_ref+1)); continue; fi
    if [ ! -e "$WS/$rel" ]; then dsay not-found "$rel"; d_nf=$((d_nf+1)); continue; fi
    if mkdir -p "$TRASH/$(dirname "$rel")" && mv "$WS/$rel" "$TRASH/$rel"; then
      dsay deleted "$rel"; d_ok=$((d_ok+1))
    else
      dsay delete-failed "$rel"; d_err=$((d_err+1))
    fi
  done < <(if [ "$DLIST" = - ]; then cat; else cat "$DLIST"; fi)
  say "----- $NOW | deleted=$d_ok not-found=$d_nf refused=$d_ref failed=$d_err | 回收站 $TRASH"
  [ "$d_err" -eq 0 ] && exit 0 || exit 1
fi

# ---------- --bootstrap：把一台 workspace 为空的新机器接入同步 ----------
# 只推两样：.claude/skills/（含 sync-sessions）与 .git-credentials（凭据在 workspace 之外，并集同步永远碰不到它）。
# 仓一律让对方自己从 origin 克隆——从别人那儿拷目录会带上对方的本地分支、未提交改动和仓内配置。
BOOT_PROBE='ws="$1"
echo "home=$HOME"
echo "arch=$(uname -m)"
for t in rsync flock; do command -v "$t" >/dev/null 2>&1 || echo "missing=$t"; done
g="$HOME/.local/git/current/bin/git"; [ -x "$g" ] || g=$(command -v git)
if [ -n "$g" ]; then echo "git=$("$g" --version 2>&1 | cut -d" " -f3)"; else echo "missing=git"; fi
echo "wsfiles=$(find "$ws" -mindepth 1 -not -type d -print -quit 2>/dev/null | wc -l)"
echo "dfline=$(df -Pk "$(dirname "$ws")" 2>/dev/null | tail -1)"'

if [ "$MODE" = bootstrap ]; then
  say "===== $NOW sync-repos mode=bootstrap target=$BHOST ws=$WS ====="
  [ -r "$HOSTS" ] || { say "✗ 找不到机器表 $HOSTS"; exit 2; }
  grep -qE "^${BHOST}[[:space:]]" "$HOSTS" \
    || { say "✗ $BHOST 不在机器表里。先在能 ssh 到它的机器上跑 $SKILL_DIR/add-host.sh $BHOST <IP>"; exit 2; }
  pnote "体检 $BHOST"
  if ! b_pr=$(ssh "${SSH_OPTS[@]}" "$BHOST" bash -s -- "$WS" <<<"$BOOT_PROBE" 2>&1); then
    say "✗ 连不上 $BHOST：$(printf '%s\n' "$b_pr" | tail -n1)"; exit 1
  fi
  b_miss=$(printf '%s\n' "$b_pr" | sed -n 's/^missing=//p' | tr '\n' ' ')
  [ -z "$b_miss" ] || { say "✗ $BHOST 缺必需工具：$b_miss"; exit 1; }
  b_arch=$(printf '%s\n' "$b_pr" | sed -n 's/^arch=//p')
  b_git=$(printf  '%s\n' "$b_pr" | sed -n 's/^git=//p')
  b_files=$(printf '%s\n' "$b_pr" | sed -n 's/^wsfiles=//p')
  b_free=$(printf '%s\n' "$b_pr" | sed -n 's/^dfline=//p' | awk '{print $4}')
  say "  $BHOST: arch=$b_arch git=$b_git workspace 内$( [ "${b_files:-0}" -eq 0 ] && echo 无文件 || echo 已有文件 ) 剩余 $(( ${b_free:-0} / 1048576 ))G"
  [ "$b_arch" = x86_64 ] || { say "✗ 架构是 $b_arch，本套脚本只在 x86_64 上验证过"; exit 1; }
  # git ≥ 2.31 才认 GIT_CONFIG_COUNT；低于它凭据注入会无声失效，所有克隆报 could not read Username
  [ "$(printf '%s\n2.31.0\n' "$b_git" | sort -V | head -n1)" = 2.31.0 ] \
    || { say "✗ $BHOST 的 git 是 $b_git，低于 2.31。把 ~/.local/git 整目录 rsync 过去再重跑"; exit 1; }
  [ "${b_free:-0}" -gt 10485760 ] || { say "✗ $BHOST 剩余空间不足 10G"; exit 1; }
  if [ "${b_files:-0}" -ne 0 ] && [ -z "${SYNC_REPOS_BOOTSTRAP_FORCE:-}" ]; then
    say "✗ $BHOST 的 $WS 里已经有文件。bootstrap 只给全新机器用；确认要继续就设 SYNC_REPOS_BOOTSTRAP_FORCE=1"
    exit 1
  fi
  [ -r "$CRED" ] || { say "✗ 本机没有 $CRED，推过去也克隆不了"; exit 1; }
  pnote "推 .claude/skills/ 与 .git-credentials 到 $BHOST"
  ssh "${SSH_OPTS[@]}" "$BHOST" "mkdir -p '$WS/.claude/skills' '$(dirname "$WS")'" \
    || { say "✗ 在 $BHOST 上建目录失败"; exit 1; }
  if ! b_out=$(rsync -a --timeout=120 "$WS/.claude/skills/" "$BHOST:$WS/.claude/skills/" 2>&1); then
    say "✗ 推 skill 目录失败：$(printf '%s\n' "$b_out" | tail -n1)"; exit 1
  fi
  if ! b_out=$(rsync -a --timeout=120 "$CRED" "$BHOST:$(dirname "$WS")/" 2>&1); then
    say "✗ 推凭据失败：$(printf '%s\n' "$b_out" | tail -n1)"; exit 1
  fi
  say "  已推送 .claude/skills/（含 sync-sessions）+ .git-credentials（凭据文件）"
  pnote "远程触发 $BHOST 的首次同步：克隆全部仓，并发 $JOBS"
  say "----- 以下是 $BHOST 首次同步的实时输出 -----"
  ssh "${SSH_OPTS[@]}" "$BHOST" "SYNC_REPOS_JOBS=$JOBS '$WS/.claude/skills/sync-repos/sync-repos.sh'"; b_rc=$?
  say "----- $BHOST 首次同步结束，退出码 $b_rc -----"
  say "还差 cron（共用账号，脚本不替你写）："
  say "  ssh $BHOST \"(crontab -l 2>/dev/null; echo '0 1 * * * $WS/.claude/skills/sync-repos/sync-repos.sh --cron # wuan sync-repos'; echo '10 1 * * * $WS/.claude/skills/sync-sessions/sync-sessions.sh --cron # wuan sync-sessions') | crontab -\""
  exit $b_rc
fi

ROWS=()
n_total=0 n_updated=0 n_uptodate=0 n_skipped=0 n_failed=0 n_behind=0

# record <rel> <cat> <branch> <detail>：计数 + 输出一行
record() {
  local rel="$1" cat="$2" branch="$3" detail="$4" row
  n_total=$((n_total + 1))
  case "$cat" in
    fetched|cloned|would-clone|files-synced|would-sync) n_updated=$((n_updated + 1)) ;;
    unchanged|files-same)   n_uptodate=$((n_uptodate + 1)) ;;
    fetch-failed|clone-failed|files-failed|unreachable) n_failed=$((n_failed + 1)) ;;
    *)                      n_skipped=$((n_skipped + 1)) ;;
  esac
  case "$detail" in *落后*) n_behind=$((n_behind + 1)) ;; esac
  row=$(printf '%-14s %-32s %-16s %s' "$cat" "$rel" "$branch" "$detail")
  ROWS+=("$row")
  say "$row"
}

# process_repo <绝对路径>：唯一的写操作是 git fetch；其余全是只读查询。永不 merge / checkout / reset，不碰工作区与本地分支
process_repo() {
  local dir="$1" rel="${1#"$WS"/}" branch up old new out got behind ahead pos
  # 1 空仓（HEAD 未出生）：远端也是空的，没有可 fetch 的
  if ! git -C "$dir" rev-parse --verify -q HEAD >/dev/null 2>&1; then
    record "$rel" empty "" ""; return
  fi
  branch=$(git -C "$dir" symbolic-ref -q --short HEAD 2>/dev/null || echo "(detached)")
  old=$(git -C "$dir" rev-parse -q --verify '@{u}' 2>/dev/null)
  # 2 fetch
  log "--- $rel: git fetch --prune origin"
  if ! out=$(timeout 300 git -C "$dir" "${FETCH_CFG[@]}" fetch --prune origin 2>&1); then
    log "$out"; record "$rel" fetch-failed "$branch" "$(printf '%s\n' "$out" | tail -n1)"; return
  fi
  [ -n "$out" ] && log "$out"
  # 3 没有可比的上游：只报已 fetch
  if [ "$branch" = "(detached)" ]; then record "$rel" detached "$branch" ""; return; fi
  if ! up=$(git -C "$dir" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null); then
    record "$rel" no-upstream "$branch" ""; return
  fi
  # 4 本次拉到的新提交数（当前分支的上游）+ 工作区相对上游的位置
  new=$(git -C "$dir" rev-parse -q --verify "$up" 2>/dev/null)
  got=0
  [ -n "$old" ] && [ -n "$new" ] && [ "$old" != "$new" ] && got=$(git -C "$dir" rev-list --count "$old..$new" 2>/dev/null || echo 0)
  behind=$(git -C "$dir" rev-list --count "HEAD..$up" 2>/dev/null || echo 0)
  ahead=$(git -C "$dir" rev-list --count "$up..HEAD" 2>/dev/null || echo 0)
  pos=""
  if [ "$behind" -gt 0 ] && [ "$ahead" -gt 0 ]; then pos="工作区领先 $ahead 落后 $behind"
  elif [ "$behind" -gt 0 ]; then pos="工作区落后 $behind"
  elif [ "$ahead" -gt 0 ]; then pos="工作区领先 $ahead"; fi
  if [ "$got" -gt 0 ]; then record "$rel" fetched "$branch" "+$got${pos:+（$pos）}"
  else record "$rel" unchanged "$branch" "$pos"; fi
}

# ---------- 多机并集：从其他每台只拉不推 ----------
CLONE_TMP="$WS/.sync-clone-tmp"
declare -A CLONED=()     # 本次克隆（或 dry-run 下本应克隆）的仓，不再进后面的 fetch 循环，也不重复克隆

# clone_repo <机器> <相对路径> <URL>：先克隆到 $CLONE_TMP，成功再 mv 到位，被杀也不会留下半截仓
clone_repo() {
  local h="$1" rel="$2" url="$3" dest="$WS/$2" tmp out branch
  # CLONED 的登记在 collect_peers（主 shell）里做：本函数会在并行子 shell 里跑，改不了父进程的变量
  if [ -z "$url" ]; then record "$rel" clone-failed "" "$h 上该仓没有 origin"; return; fi
  if [ -e "$dest" ]; then record "$rel" clone-failed "" "本机已有同名路径但不是仓"; return; fi
  if [ "$MODE" = dry-run ]; then record "$rel" would-clone "" "from $h"; return; fi
  tmp="$CLONE_TMP/${rel//\//__}.$$"
  mkdir -p "$CLONE_TMP" "$(dirname "$dest")"
  log "--- $rel: git clone $url（$h 有、本机没有）"
  if out=$(timeout 3600 git clone --no-progress "$url" "$tmp" 2>&1) && mv -T "$tmp" "$dest"; then
    [ -n "$out" ] && log "$out"
    branch=$(git -C "$dest" symbolic-ref -q --short HEAD 2>/dev/null)
    record "$rel" cloned "$branch" "from $h"
  else
    log "$out"; rm -rf "$tmp"
    record "$rel" clone-failed "" "$(printf '%s\n' "$out" | tail -n1)"
  fi
}

# 列仓（ssh 握手 + 最长 10s 连接超时）各台并行预取：串行时关机的机器要一台一台等超时。
PROBED="$LOGDIR/.peers.$$"
probe_peers() {
  local h
  rm -rf "$PROBED"; mkdir -p "$PROBED" || return 0
  for h in ${PEERS[@]+"${PEERS[@]}"}; do
    (
      if [ -n "$FAKE_REMOTE" ]; then
        p_out=$(bash -c "$LIST_REPOS" _ "$FAKE_REMOTE/$h" 2>&1); p_rc=$?
      else
        p_out=$(ssh "${SSH_OPTS[@]}" "$h" bash -s -- "$WS" <<<"$LIST_REPOS" 2>&1); p_rc=$?
      fi
      printf '%s' "$p_out" > "$PROBED/$h.list"
      printf '%s' "$p_rc"  > "$PROBED/$h.rc"
    ) &
  done
  wait
}

# 多机并集分三段跑：collect_peers（主 shell 汇总，去重）→ clone_missing（并行克隆）→ rsync_peer（逐台串行）。
# 拆开的理由：克隆是新机器接入时的大头（1.7G / 30 个仓），串行要 3~4 分钟；去重表 CLONED 仍然只在主 shell 里维护，
# 所以并行克隆不会重复克隆同一个仓。rsync 保持串行——它和克隆都往同一个 workspace 写。
PEER_OK=()                                  # 列仓成功、可以继续 rsync 的机器
CLONE_REL=(); CLONE_URL=(); CLONE_SRC=()    # 待克隆队列（已去重）

collect_peers() {
  local h list rc rel url
  for h in ${PEERS[@]+"${PEERS[@]}"}; do
    list=$(cat "$PROBED/$h.list" 2>/dev/null || true)
    rc=$(cat "$PROBED/$h.rc" 2>/dev/null || echo 1)
    case "$rc" in
      255) record "@$h" unreachable   "" "$(printf '%s\n' "$list" | tail -n1)"; continue ;;
      3)   record "@$h" no-data       "" "对方没有这个 workspace"; continue ;;
      4)   record "@$h" not-onboarded "" "workspace 是空的，还没接入：跑 sync-repos.sh --bootstrap $h"; continue ;;
      0)   ;;
      *)   record "@$h" files-failed  "" "列仓失败: $(printf '%s\n' "$list" | tail -n1)"; continue ;;
    esac
    PEER_OK+=("$h")
    while IFS=$'\t' read -r rel url; do
      [ -n "$rel" ] || continue
      [ -e "$WS/$rel/.git" ] && continue
      [ -n "${CLONED[$rel]:-}" ] && continue
      CLONED[$rel]=1
      CLONE_REL+=("$rel"); CLONE_URL+=("$url"); CLONE_SRC+=("$h")
    done <<<"$list"
  done
}

clone_missing() {
  local n=${#CLONE_REL[@]} i
  [ "$n" -gt 0 ] || return 0
  pnote "需要克隆 $n 个仓（并发 $JOBS）"
  prog_reset
  if [ "$JOBS" -le 1 ] || [ "$n" -eq 1 ]; then
    for i in $(seq 0 $((n - 1))); do
      clone_repo "${CLONE_SRC[$i]}" "${CLONE_REL[$i]}" "${CLONE_URL[$i]}"
      prog "$n" "${CLONE_REL[$i]}"
    done
  else
    # 与逐仓 fetch 并行同一套：子 shell 里 log / record 改写成落文件，跑完按队列原顺序回放，
    # 所以 stdout、last-sync.txt、日志顺序都跟串行时一模一样。
    CLD="$LOGDIR/.clone.$$"; rm -rf "$CLD"; mkdir -p "$CLD"
    for i in $(seq 0 $((n - 1))); do
      (
        t0=$(date +%s)
        log()    { printf '%s\n' "$*" >> "$CLD/$i.log"; }
        # 用 \x1f 而不是 tab：tab 属于 IFS 空白，read 会把连续 tab 折叠成一个，空的 branch 字段就丢了
        record() { printf '%s\x1f%s\x1f%s\x1f%s\n' "$1" "$2" "$3" "$4" > "$CLD/$i.row"; }
        clone_repo "${CLONE_SRC[$i]}" "${CLONE_REL[$i]}" "${CLONE_URL[$i]}"
        prog "$n" "$(cut -d$'\x1f' -f2 "$CLD/$i.row" 2>/dev/null) ${CLONE_REL[$i]}（$(( $(date +%s) - t0 ))s）"
      ) &
      while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
    done
    wait
    # 并行克隆偶发 git 内部断言 BUG: refs/files-backend.c: initial ref transaction called with existing refs
    # （2026-09-28 dev14 首次接入实测：30 个仓 8 路并行挂了 5 个，同样的仓串行克隆必成功，与仓/凭据/文件系统无关，
    #  只跟并发时序有关）。所以并行跑完把失败的串行重试一次，让这类瞬时失败在同一次运行里自愈；
    #  「没有 origin」「同名路径被占」是确定性失败，重试没意义，跳过。
    RETRY=()
    for i in $(seq 0 $((n - 1))); do
      if [ ! -s "$CLD/$i.row" ]; then RETRY+=("$i"); continue; fi
      if [ "$(cut -d$'\x1f' -f2 "$CLD/$i.row")" = clone-failed ]; then
        case "$(cut -d$'\x1f' -f4 "$CLD/$i.row")" in
          *"没有 origin"*|*"同名路径"*) ;;
          *) RETRY+=("$i") ;;
        esac
      fi
    done
    if [ "${#RETRY[@]}" -gt 0 ] && [ "$MODE" != dry-run ]; then
      pnote "并行时有 ${#RETRY[@]} 个仓失败，串行重试一次"
      for i in ${RETRY[@]+"${RETRY[@]}"}; do
        (
          log()    { printf '%s\n' "$*" >> "$CLD/$i.log"; }
          record() { printf '%s\x1f%s\x1f%s\x1f%s\n' "$1" "$2" "$3" "$4" > "$CLD/$i.row"; }
          clone_repo "${CLONE_SRC[$i]}" "${CLONE_REL[$i]}" "${CLONE_URL[$i]}"
        )
        pnote "重试 ${CLONE_REL[$i]} -> $(cut -d$'\x1f' -f2 "$CLD/$i.row" 2>/dev/null)"
      done
    fi
    for i in $(seq 0 $((n - 1))); do
      [ -s "$CLD/$i.log" ] && cat "$CLD/$i.log" >> "$LOG"
      if [ -s "$CLD/$i.row" ]; then
        IFS=$'\x1f' read -r c_rel c_cat c_branch c_detail < "$CLD/$i.row"
        record "$c_rel" "$c_cat" "$c_branch" "$c_detail"
      else
        record "${CLONE_REL[$i]}" clone-failed "" "子进程无结果（被杀或 OOM），见 $LOG"
      fi
    done
    rm -rf "$CLD"
  fi
  rmdir "$CLONE_TMP" 2>/dev/null
  return 0
}

# rsync_peer <机器>：拉仓外独立文件（同名取更新的，永不 --delete）
rsync_peer() {
  local h="$1" list rsrc excl out rc new upd
  list=$(cat "$PROBED/$h.list" 2>/dev/null || true)
  [ -n "$FAKE_REMOTE" ] && rsrc="$FAKE_REMOTE/$h/" || rsrc="$h:$WS/"
  # 仓外文件：项目相关产出全同步（文档、脚本、skill、hook、agent 相关），只排除跟机器绑定的（用户 2026-09-23 定）：
  #   logs/（每台自己的日志与锁）、settings.local.json（权限里写死本机 /tmp/claude-<uid> 路径）、按机器装的依赖 / 运行环境目录、
  #   任何 .git（仓内部走 git）、克隆临时目录、两边所有仓目录。
  #   -c 按内容比，只有 mtime 不同的同内容文件不算更新；被覆盖的旧版本备份进 logs/backup/<日期>/<机器>/（logs/ 不同步，7 天后清理）
  excl="$LOGDIR/.peer-excludes.$$"
  { printf '%s\n' /logs/ /.claude/settings.local.json /.sync-clone-tmp/ .git node_modules/ __pycache__/ venv/ .venv/
    { printf '%s\n' "$list" | cut -f1
      repo_rels
      printf '%s\n' "${!CLONED[@]}"
    } | sed '/^$/d; s|.*|/&/|'
  } > "$excl"
  local dry=(); [ "$MODE" = dry-run ] && dry=(-n)
  local bak=(--backup --backup-dir="$LOGDIR/backup/$(date +%F)/$h")
  log "--- @$h: rsync 仓外文件 $rsrc -> $WS/"
  out=$(timeout 600 rsync -a -c --update --itemize-changes --timeout=120 ${dry[@]+"${dry[@]}"} "${bak[@]}" \
        --exclude-from="$excl" "$rsrc" "$WS/" 2>&1); rc=$?
  rm -f "$excl"
  [ -n "$out" ] && log "$out"
  if [ "$rc" -ne 0 ]; then record "@$h" files-failed "" "$(printf '%s\n' "$out" | tail -n1)"; return; fi
  new=$(printf '%s\n' "$out" | grep -c '^>f+++++++++' || true)
  upd=$(printf '%s\n' "$out" | grep -c '^>f[^+]' || true)
  if [ $((new + upd)) -eq 0 ]; then record "@$h" files-same "" "仓外文件 +0 new ~0 updated"
  elif [ "$MODE" = dry-run ]; then record "@$h" would-sync "" "仓外文件 +$new new ~$upd updated"
  else record "@$h" files-synced "" "仓外文件 +$new new ~$upd updated"; fi
}

say "===== $NOW sync-repos mode=$MODE ws=$WS ====="
# 机器表：认出自己，其余每台都是 peer。表为空（测试）就不做多机；本机不在表里只提示，不影响 git 同步
PEERS=()
if [ -r "$HOSTS" ]; then
  NAMES=(); declare -A IP=()
  while read -r n ip _; do case "$n" in ''|'#'*) continue ;; esac; NAMES+=("$n"); IP[$n]=$ip; done < "$HOSTS"
  ME=${SYNC_REPOS_SELF:-}
  if [ -z "$ME" ]; then
    myips=$(hostname -I 2>/dev/null || true)
    for n in ${NAMES[@]+"${NAMES[@]}"}; do case " $myips " in *" ${IP[$n]} "*) ME=$n ;; esac; done
  fi
  if [ -n "$ME" ]; then
    for n in "${NAMES[@]}"; do [ "$n" != "$ME" ] && PEERS+=("$n"); done
  elif [ "${#NAMES[@]}" -gt 0 ]; then
    say "跳过多机并集：本机 IP 不在 $HOSTS 里"
  fi
fi
if [ "${#PEERS[@]}" -gt 0 ]; then
  pnote "列 ${#PEERS[@]} 台的仓"
  probe_peers
  collect_peers
  clone_missing
  for h in ${PEER_OK[@]+"${PEER_OK[@]}"}; do rsync_peer "$h"; done
fi
rm -rf "$PROBED"

mapfile -t REPOS < <(repo_rels | sed "s|^|$WS/|")
TODO=()
for repo in ${REPOS[@]+"${REPOS[@]}"}; do
  [ -n "${CLONED[${repo#"$WS"/}]:-}" ] && continue
  TODO+=("$repo")
done

N_TODO=${#TODO[@]}
[ "$N_TODO" -gt 0 ] && pnote "逐仓 fetch $N_TODO 个（并发 $JOBS）"
prog_reset
if [ "$JOBS" -le 1 ]; then
  for repo in ${TODO[@]+"${TODO[@]}"}; do process_repo "$repo"; prog "$N_TODO" "${repo#"$WS"/}"; done
else
  # 每个仓一个子 shell：子 shell 里 log / record 被改写成落文件，主 shell 的计数器碰不到，
  # 所以跑完后按 TODO 原顺序回放（输出顺序、last-sync.txt、日志都与串行时一模一样）。
  PARD="$LOGDIR/.par.$$"
  rm -rf "$PARD"; mkdir -p "$PARD"
  for i in "${!TODO[@]}"; do
    (
      log()    { printf '%s\n' "$*" >> "$PARD/$i.log"; }
      record() { printf '%s\x1f%s\x1f%s\x1f%s\n' "$1" "$2" "$3" "$4" > "$PARD/$i.row"; }
      process_repo "${TODO[$i]}"
      prog "$N_TODO" "$(cut -d$'\x1f' -f2 "$PARD/$i.row" 2>/dev/null) ${TODO[$i]#"$WS"/}"
    ) &
    while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
  done
  wait
  for i in "${!TODO[@]}"; do
    [ -s "$PARD/$i.log" ] && cat "$PARD/$i.log" >> "$LOG"
    if [ -s "$PARD/$i.row" ]; then
      IFS=$'\x1f' read -r p_rel p_cat p_branch p_detail < "$PARD/$i.row"
      record "$p_rel" "$p_cat" "$p_branch" "$p_detail"
    else
      record "${TODO[$i]#"$WS"/}" fetch-failed "" "子进程无结果（被杀或 OOM），见 $LOG"
    fi
  done
  rm -rf "$PARD"
fi

DUR=$(( $(date +%s) - START ))
SUMMARY="$NOW | updated=$n_updated up-to-date=$n_uptodate skipped=$n_skipped failed=$n_failed behind=$n_behind | ${DUR}s"
say "----- $SUMMARY (total $n_total)"
if [ "$n_total" -gt 0 ] && [ $((n_failed * 2)) -ge "$n_total" ]; then
  say "疑似凭据或网络问题：检查 git 凭据（$( [ -r "$CRED" ] && echo "已注入 $CRED" || echo "未找到 $CRED，且全局 credential.helper=$(git config --global credential.helper 2>/dev/null || echo 未配置)" )）与 git.fabu.ai 连通"
fi
if [ "$MODE" = sync ]; then
  { printf '%s\n' "$SUMMARY"; printf '%s\n' ${ROWS[@]+"${ROWS[@]}"}; } > "$LOGDIR/last-sync.txt"
  # 日志类产物只留 7 天（用户 2026-09-24 定）：日志、cron 输出、回收站、覆盖备份。last-sync.txt、锁、欠删清单不是日志，不删
  find "$LOGDIR" -maxdepth 1 -type f \( -name 'sync-*.log' -o -name 'cron*.log' \) -mtime +6 -delete 2>/dev/null
  find "$LOGDIR/trash" "$LOGDIR/backup" -mindepth 1 -maxdepth 1 -type d -mtime +6 -exec rm -rf {} + 2>/dev/null
fi
[ "$n_failed" -eq 0 ] && exit 0 || exit 1
