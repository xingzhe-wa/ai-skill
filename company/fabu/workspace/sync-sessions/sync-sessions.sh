#!/usr/bin/env bash
# sync-sessions.sh — 把 hosts.conf 里其他机器上同一 workspace 的 Claude Code session 目录拉到本机（只拉不推，各台取并集），
#                    并管理「当前用户」会话的跨机删除。设计见同目录 DESIGN.md。
# 用法: sync-sessions.sh            从其他每台拉一轮，写 logs/last-sync-sessions.txt
#       sync-sessions.sh --cron     同上，stdout/stderr 自己写进 logs/cron-<日期>.log（cron 用，不依赖 logs/ 事先存在）
#       sync-sessions.sh --dry-run  rsync -n，只报告会新增/更新多少文件，不写任何东西
#       sync-sessions.sh --status   打印上次同步的一行摘要，恒退出 0
#       sync-sessions.sh --sessions                              列当前用户在所有互通机器上的会话（并集），只读
#       sync-sessions.sh --purge older <N>d|<N>w|<N>m [--yes]    所有机器上最后改动早于 N 天/周/月的会话；不带 --yes 只预览
#       sync-sessions.sh --purge range <起> <止> [--yes]          最后改动落在这个时间段里的会话；起止写 2026-09-02 / 09-02 / 2026-09-02T14:00 / 30d / 2w / 3m / now
#       sync-sessions.sh --purge list <清单文件|-> [--yes]         清单里的会话（完整 UUID / ≥8 位前缀 / 文件名，一行一个）；不带 --yes 只预览
#       sync-sessions.sh --list-sessions     （单机，机器可读）本机当前用户的会话：路径\t字节\t修改时间戳\t首条消息摘要
#       sync-sessions.sh --list-deletable    （单机，给人看）同上，时间格式化
#       sync-sessions.sh --delete <清单|->   （单机）清单里的会话连同同名子目录移进 logs/trash/<时间戳>/，并写删除记录；--purge 经 ssh 在各台调它
set -u

# ---------- 环境：cron 里什么都没有，全部显式 ----------
SKILL_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WS=${SYNC_SESSIONS_WS:-$(cd "$SKILL_DIR/../../.." && pwd)}
LOGDIR=${SYNC_SESSIONS_LOGDIR:-$WS/logs}
SELF_SCRIPT="$SKILL_DIR/sync-sessions.sh"
# 机器表复用 sync-repos 的，不存第二份
HOSTS=${SYNC_SESSIONS_HOSTS:-$SKILL_DIR/../sync-repos/hosts.conf}
export HOME=${HOME:-$(getent passwd "$(id -un)" | cut -d: -f6)}
export PATH=/usr/local/bin:/usr/bin:/bin TZ=Asia/Shanghai LANG=C.UTF-8 LC_ALL=C.UTF-8
# Claude Code 的项目目录名 = 启动目录绝对路径里非字母数字全部换成 -
mangle() { printf '%s' "$1" | sed 's/[^A-Za-z0-9]/-/g'; }
PROJ_NAME=$(mangle "$WS")
PROJROOT=${SYNC_SESSIONS_PROJROOT:-$HOME/.claude/projects}
SRC=${SYNC_SESSIONS_SRC:-$PROJROOT/$PROJ_NAME}          # 参与同步的只有 workspace 自己这一个目录
# 「当前用户」= workspace 的上一级（/home/portman/users/wuan）。portman 是多人共用账号，projects/ 里还有别人的目录，
# 删除只认：名字是 mangle(USER_ROOT) 或 mangle(USER_ROOT)-* 的目录，且会话里记的 cwd 在 USER_ROOT 之下（目录名有歧义：
# /users/wuan-x 与 /users/wuan/x 编码后同名，所以最终以 cwd 为准）。
USER_ROOT=${SYNC_SESSIONS_USER_ROOT:-$(dirname "$WS")}
UMANGLE=$(mangle "$USER_ROOT")
# 删除记录：跨机删除后写进 workspace 会话目录的 .tombstones/，随同步传到每台；同步时据此不再拉回、并补删本机残留
TOMB_DIR="$SRC/.tombstones"
PROTECT_MIN=${SYNC_SESSIONS_PROTECT_MIN:-30}          # 这么多分钟内还在写的会话视为「正在使用」，拒删
# 测试钩子：设了就不走 ssh，把 $FAKE_REMOTE/<别名> 当作那台机器的 SRC（同步用）
FAKE_REMOTE=${SYNC_SESSIONS_FAKE_REMOTE:-}
# 测试钩子：设了就不走 ssh，$FAKE_HOSTS/<别名>/{projects,logs} 当作那台机器（--sessions / --purge 用）；目录不存在 = 连不上
FAKE_HOSTS=${SYNC_SESSIONS_FAKE_HOSTS:-}
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10)

MODE=sync
case "${1:-}" in
  "")            ;;
  --cron)        CRON=1 ;;
  --dry-run)     MODE=dry-run ;;
  --status)      MODE=status ;;
  --sessions)    MODE=sessions ;;
  --list-sessions)  MODE=list-sessions ;;
  --list-deletable) MODE=list-deletable ;;
  --purge)       MODE=purge; PKIND=${2:-}; PARG=${3:-}; PARG2=; YES=
                 purge_usage() { echo "用法: $0 --purge older <N>d|<N>w|<N>m [--yes]
      $0 --purge range <起> <止> [--yes]   （起止：2026-09-02 / 09-02 / 2026-09-02T14:00 / 30d / 2w / 3m / now）
      $0 --purge list <清单文件|-> [--yes]" >&2; exit 2; }
                 # to_epoch <时间> <start|end>：日期只写到天时，起取当天 00:00，止取当天 23:59:59
                 to_epoch() {
                   local t="$1"
                   if [[ "$t" =~ ^[1-9][0-9]*[dwm]$ ]]; then
                     case "${t: -1}" in d) date -d "${t%?} days ago" +%s ;; w) date -d "${t%?} weeks ago" +%s ;; m) date -d "${t%?} months ago" +%s ;; esac
                   elif [ "$t" = now ]; then date +%s
                   elif [[ "$t" =~ ^[0-9]{2}-[0-9]{2}$ ]]; then to_epoch "$(date +%Y)-$t" "$2"
                   elif [[ "$t" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
                     if [ "$2" = end ]; then date -d "$t 23:59:59" +%s 2>/dev/null; else date -d "$t 00:00:00" +%s 2>/dev/null; fi
                   elif [[ "$t" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}[T\ ][0-9]{2}:[0-9]{2}$ ]]; then date -d "${t/T/ }" +%s 2>/dev/null
                   else return 1; fi
                 }
                 case "$PKIND" in
                   older) [[ "$PARG" =~ ^[1-9][0-9]*[dwm]$ ]] || purge_usage; OPT=${4:-} ;;
                   range) PARG2=${4:-}; OPT=${5:-}
                          R_FROM=$(to_epoch "$PARG" start) && [ -n "$R_FROM" ] || purge_usage
                          R_TO=$(to_epoch "$PARG2" end)    && [ -n "$R_TO" ]   || purge_usage
                          [ "$R_FROM" -le "$R_TO" ] || { R_T=$R_FROM; R_FROM=$(to_epoch "$PARG2" start); R_TO=$(to_epoch "$PARG" end); } ;;   # 写反了就对调
                   list)  [ "$PARG" = - ] || [ -r "$PARG" ] || purge_usage; OPT=${4:-} ;;
                   *)     purge_usage ;;
                 esac
                 case "$OPT" in "") ;; --yes) YES=1 ;; *) purge_usage ;; esac ;;
  --delete)      MODE=delete; DLIST=${2:-}
                 [ "$DLIST" = - ] || [ -n "$DLIST" ] && [ "$DLIST" = - -o -r "$DLIST" ] \
                   || { echo "用法: $0 --delete <清单文件|->（- 表示从 stdin 读）" >&2; exit 2; } ;;
  -h|--help)     sed -n '2,15p' "$0"; exit 0 ;;
  *)             echo "unknown arg: $1" >&2; exit 2 ;;
esac
# cron 行不做重定向：logs/ 被整个删掉时 `>> logs/cron.log` 会让 shell 连脚本都不启动，且没有任何报错
if [ -n "${CRON:-}" ]; then mkdir -p "$LOGDIR" && exec >>"$LOGDIR/cron-$(date +%F).log" 2>&1; fi

# ---------- --status：只读 last-sync-sessions.txt 首行，任何异常都吞掉 ----------
status_line() {
  local f="$LOGDIR/last-sync-sessions.txt" first ts counts s a k fl age_h msg
  if [ ! -r "$f" ]; then echo "session 同步：尚未运行过，可跑 /sync-sessions"; return 0; fi
  first=$(head -n1 "$f")
  ts=${first%% | *}
  counts=${first#* | }; counts=${counts%% | *}
  s=$(sed -n 's/.*synced=\([0-9]*\).*/\1/p' <<<"$counts")
  a=$(sed -n 's/.*up-to-date=\([0-9]*\).*/\1/p' <<<"$counts")
  k=$(sed -n 's/.*skipped=\([0-9]*\).*/\1/p' <<<"$counts")
  fl=$(sed -n 's/.*failed=\([0-9]*\).*/\1/p' <<<"$counts")
  age_h=$(( ( $(date +%s) - $(date -d "$ts" +%s 2>/dev/null || date +%s) ) / 3600 ))
  msg="session 同步：${ts:5:11} 完成，${s:-?} 有更新 / ${a:-?} 已最新 / ${k:-?} 跳过 / ${fl:-?} 失败。详情 /sync-sessions status"
  [ "$age_h" -ge 24 ] && msg="$msg（已 ${age_h}h 未同步，可跑 /sync-sessions）"
  echo "$msg"
}
if [ "$MODE" = status ]; then
  status_line 2>/dev/null || echo "session 同步：状态读取失败，可跑 /sync-sessions status"
  exit 0
fi

# ---------- 当前用户的会话：只认各会话目录顶层 *.jsonl，memory/ 永远不进候选 ----------
# owned_dirs：<目录名>\t<绝对路径>。workspace 自己的（SRC）+ projects/ 下名字是 UMANGLE 或 UMANGLE-* 的
owned_dirs() {
  local d n
  [ -d "$SRC" ] && printf '%s\t%s\n' "${SRC##*/}" "$SRC"
  [ -d "$PROJROOT" ] || return 0
  for d in "$PROJROOT"/*/; do
    [ -d "$d" ] || continue
    d=${d%/}; n=${d##*/}
    [ "$d" = "$SRC" ] && continue
    case "$n" in "$UMANGLE"|"$UMANGLE"-*) printf '%s\t%s\n' "$n" "$d" ;; esac
  done
}
dir_of() { owned_dirs | awk -F'\t' -v n="$1" '$1 == n { print $2; exit }'; }
# session_owned <目录> <文件>：会话记的 cwd 在 USER_ROOT 之下才算当前用户的；没记 cwd 的只认 workspace 自己的目录
session_owned() {
  local cwd
  cwd=$(grep -m1 -o '"cwd":"[^"]*"' "$2" 2>/dev/null | sed 's/^"cwd":"//; s/"$//')
  if [ -z "$cwd" ]; then [ "$1" = "$SRC" ]; return; fi
  case "$cwd" in "$USER_ROOT"|"$USER_ROOT"/*) return 0 ;; esac
  return 1
}
# 摘要取第一条人真正说的话的前 38 个字符：跳过系统注入的那几类（caveat / 斜杠命令回显 / system-reminder / IDE 上下文）；
# content 可能是字符串，也可能是 [{"type":"text","text":…}]。截断用 sed 不用 cut -c：cut 按字节切，中文会切出半个字
summary_of() {
  sed -n '/"type":"user"/{
    s/.*"content":"\([^"]\{1,200\}\).*/\1/p
    t
    s/.*"content":\[{"type":"text","text":"\([^"]\{1,200\}\).*/\1/p
  }' "$1" \
    | grep -v -e '^<local-command' -e '^<command-' -e '^Caveat:' -e '^<system-reminder' -e '^<user-prompt' -e '^<ide_' -e '^\[Request interrupted' \
    | head -n1 | sed 's/\\n.*//; s/\t/ /g; s/\(.\{0,38\}\).*/\1/'
}
# list_sessions：<目录名>/<文件>\t字节\t修改时间戳\t摘要（本机，当前用户）
list_sessions() {
  local name dir f
  while IFS=$'\t' read -r name dir; do
    for f in "$dir"/*.jsonl; do
      [ -e "$f" ] || continue
      session_owned "$dir" "$f" || continue
      printf '%s/%s\t%s\t%s\t%s\n' "$name" "${f##*/}" "$(stat -c %s "$f")" "$(stat -c %Y "$f")" "$(summary_of "$f")"
    done
  done < <(owned_dirs)
}
# 目录名的人话标签：去掉用户根前缀，workspace 自己的就叫 workspace
label_of() { local l=${1#"$UMANGLE"}; l=${l#-}; printf '%s' "${l:-~}"; }
human_size() { awk -v b="$1" 'BEGIN { if (b >= 1048576) printf "%.1fM", b/1048576; else if (b >= 1024) printf "%.0fK", b/1024; else printf "%dB", b }'; }

if [ "$MODE" = list-sessions ]; then list_sessions; exit 0; fi
if [ "$MODE" = list-deletable ]; then
  list_sessions | sort -t$'\t' -k3,3n | while IFS=$'\t' read -r rel size ep sum; do
    printf '%s\t%s\t%(%F %H:%M)T\t%s\n' "$rel" "$size" "$ep" "$sum"
  done
  exit 0
fi

# ---------- 主体 ----------
mkdir -p "$LOGDIR"
START=$(date +%s)
NOW=$(date '+%F %T')
LOG="$LOGDIR/sync-sessions-$(date +%F).log"
log() { printf '%s\n' "$*" >> "$LOG" 2>/dev/null; }   # 只进日志文件（logs/ 被中途删掉也不报错）
say() { printf '%s\n' "$*"; log "$*"; }                # stdout + 日志文件

# ---------- 机器表：我是谁、其他是谁 ----------
load_hosts() {
  [ -r "$HOSTS" ] || { echo "找不到机器表 $HOSTS" >&2; exit 2; }
  NAMES=(); declare -gA IP=()
  local n ip _r myips
  while read -r n ip _r; do
    case "$n" in ''|'#'*) continue ;; esac
    NAMES+=("$n"); IP[$n]=$ip
  done < "$HOSTS"
  ME=${SYNC_SESSIONS_SELF:-}
  if [ -z "$ME" ]; then
    myips=$(hostname -I 2>/dev/null || true)
    for n in "${NAMES[@]}"; do case " $myips " in *" ${IP[$n]} "*) ME=$n ;; esac; done
  fi
  [ -n "$ME" ] || { echo "本机 IP 不在 $HOSTS 里，先把这台加进表" >&2; exit 2; }
  OTHERS=(); for n in "${NAMES[@]}"; do [ "$n" != "$ME" ] && OTHERS+=("$n"); done
}

# remote_run <别名> <参数…>：在那台上跑同一个脚本（stdin 透传）。退出码 255 = 连不上
remote_run() {
  local h="$1"; shift
  if [ -n "$FAKE_HOSTS" ]; then
    [ -d "$FAKE_HOSTS/$h" ] || { echo "ssh: connect to host $h: No route to host" >&2; return 255; }
    # 像 ssh 一样把本机 stdin 整个吃掉再转给对方（终端上不吃，免得挂住）：测试才抓得到「ssh 吞掉清单」这类问题
    if [ -t 0 ]; then
      SYNC_SESSIONS_PROJROOT="$FAKE_HOSTS/$h/projects" SYNC_SESSIONS_LOGDIR="$FAKE_HOSTS/$h/logs" \
        SYNC_SESSIONS_SRC= SYNC_SESSIONS_FAKE_HOSTS= SYNC_SESSIONS_SELF="$h" "$SELF_SCRIPT" "$@"
    else
      cat | SYNC_SESSIONS_PROJROOT="$FAKE_HOSTS/$h/projects" SYNC_SESSIONS_LOGDIR="$FAKE_HOSTS/$h/logs" \
        SYNC_SESSIONS_SRC= SYNC_SESSIONS_FAKE_HOSTS= SYNC_SESSIONS_SELF="$h" "$SELF_SCRIPT" "$@"
    fi
  else
    ssh "${SSH_OPTS[@]}" "$h" "$SELF_SCRIPT" "$@"
  fi
}

# ---------- --sessions / --purge：跨机汇总，在本机协调；不占锁（各台的 --delete 自己占锁） ----------
if [ "$MODE" = sessions ] || [ "$MODE" = purge ]; then
  load_hosts
  TMPD=$(mktemp -d "${TMPDIR:-/tmp}/sync-sessions.XXXXXX"); trap 'rm -rf "$TMPD"' EXIT
  now_s=$(date +%s)
  # 清单先整个读进来：下面并行的 ssh 默认会把本机 stdin 吃掉，`--purge list -` 的清单就没了
  if [ "$MODE" = purge ] && [ "$PKIND" = list ]; then
    if [ "$PARG" = - ]; then cat > "$TMPD/input"; else cat "$PARG" > "$TMPD/input"; fi
  fi
  # 1 各台列会话（并行）：本机直接列，别的机器 ssh 跑 --list-sessions（stdin 接 /dev/null）
  list_sessions > "$TMPD/$ME.list"; echo 0 > "$TMPD/$ME.rc"
  for h in ${OTHERS[@]+"${OTHERS[@]}"}; do
    ( remote_run "$h" --list-sessions < /dev/null > "$TMPD/$h.list" 2> "$TMPD/$h.err"; echo $? > "$TMPD/$h.rc" ) &
  done
  wait
  REACH=(); DOWN=()
  if [ "$MODE" = purge ]; then say "===== $NOW sync-sessions mode=purge($PKIND $PARG${PARG2:+ $PARG2}${YES:+ --yes}) me=$ME user=$USER_ROOT ====="
  else say "===== $NOW sync-sessions mode=sessions me=$ME user=$USER_ROOT ====="; fi
  for h in "${NAMES[@]}"; do
    rc=$(cat "$TMPD/$h.rc" 2>/dev/null || echo 1)
    case "$rc" in
      0)   REACH+=("$h"); say "$(printf '%-9s %-8s %s' host "$h" "ok，$(grep -c . "$TMPD/$h.list") 个会话")" ;;
      255) DOWN+=("$h");  say "$(printf '%-9s %-8s %s' host "$h" "unreachable：$(tail -n1 "$TMPD/$h.err")")" ;;
      2)   DOWN+=("$h");  say "$(printf '%-9s %-8s %s' host "$h" "old-script：那台脚本不认 --list-sessions，先把本 skill 目录部署过去")" ;;
      *)   DOWN+=("$h");  say "$(printf '%-9s %-8s %s' host "$h" "failed：$(tail -n1 "$TMPD/$h.err")")" ;;
    esac
  done
  # 2 并集：同一会话取各台里最新的修改时间；记下它在哪几台。行 = 时间戳	字节	机器	路径	摘要
  for h in ${REACH[@]+"${REACH[@]}"}; do awk -v h="$h" '{ print h "\t" $0 }' "$TMPD/$h.list"; done \
    | awk -F'\t' '{ r = $2
        if (!(r in ep) || $4 + 0 > ep[r] + 0) { ep[r] = $4; sz[r] = $3 }
        if (sm[r] == "" && $5 != "") sm[r] = $5
        if (r in hs) hs[r] = hs[r] "," $1; else hs[r] = $1 }   # 别写成 hs[r] = (r in hs) ? …：mawk 先建左边的元素，in 永远为真
      END { for (r in ep) printf "%s\t%s\t%s\t%s\t%s\n", ep[r], sz[r], hs[r], r, sm[r] }' \
    | sort -t$'\t' -k1,1n > "$TMPD/union"
  row() {   # row <标签> <时间戳> <字节> <机器> <路径> <摘要>
    local rel="$5" d f
    d=${rel%%/*}; f=${rel#*/}
    printf '%-9s %(%F %H:%M)T %7s  %-18s %-38s %-26s %s\n' "$1" "$2" "$(human_size "$3")" "$(label_of "$d")" "${f%.jsonl}" "$4" "$6"
  }
  if [ "$MODE" = sessions ]; then
    tot=0
    while IFS=$'\t' read -r ep sz hs rel sm; do row session "$ep" "$sz" "$hs" "$rel" "$sm"; tot=$((tot + sz)); done < "$TMPD/union"
    say "----- $NOW | 会话=$(grep -c . "$TMPD/union") 大小=$(human_size "$tot") 连上=${#REACH[@]} 未连上=${#DOWN[@]}${DOWN[*]:+（${DOWN[*]}）}"
    exit 0
  fi
  # 3 选出要删的
  : > "$TMPD/cand"; n_ref=0
  refuse() { n_ref=$((n_ref + 1)); say "$(printf '%-9s %-38s %s' refused "$1" "$2")"; }
  if [ "$PKIND" = older ]; then
    num=${PARG%?}
    case "${PARG: -1}" in d) unit=days; zh=天 ;; w) unit=weeks; zh=周 ;; m) unit=months; zh=个月 ;; esac
    cutoff=$(date -d "$num $unit ago" +%s)
    awk -F'\t' -v c="$cutoff" '$1 + 0 < c + 0' "$TMPD/union" > "$TMPD/cand"
    say "条件：所有机器上最后一次改动都早于 $(printf '%(%F %H:%M)T' "$cutoff")（$num $zh前）"
  elif [ "$PKIND" = range ]; then
    awk -F'\t' -v a="$R_FROM" -v b="$R_TO" '$1 + 0 >= a + 0 && $1 + 0 <= b + 0' "$TMPD/union" > "$TMPD/cand"
    say "条件：所有机器上最后一次改动落在 $(printf '%(%F %H:%M)T' "$R_FROM") ~ $(printf '%(%F %H:%M)T' "$R_TO") 之间"
  else
    while IFS= read -r tok || [ -n "$tok" ]; do
      tok=$(printf '%s' "$tok" | sed 's/#.*//; s/^[[:space:]]*//; s/[[:space:]]*$//')
      [ -n "$tok" ] || continue
      if ! [[ "$tok" =~ ^[A-Za-z0-9._/-]+$ ]] || [[ "$tok" == *..* ]]; then refuse "$tok" "bad-name：只接受 UUID / 前缀 / 文件名"; continue; fi
      base=${tok##*/}; base=${base%.jsonl}
      if [[ "$tok" == */* ]]; then
        m=$(awk -F'\t' -v t="${tok%.jsonl}.jsonl" '$4 == t' "$TMPD/union")
      else
        m=$(awk -F'\t' -v t="$base" '{ f = $4; sub(/^[^\/]*\//, "", f); sub(/\.jsonl$/, "", f); if (f == t) print }' "$TMPD/union")
        if [ -z "$m" ] && [ "${#base}" -ge 8 ]; then
          m=$(awk -F'\t' -v t="$base" '{ f = $4; sub(/^[^\/]*\//, "", f); if (index(f, t) == 1) print }' "$TMPD/union")
        fi
      fi
      nm=$(printf '%s' "$m" | grep -c . || true)
      if [ "$nm" -eq 0 ]; then refuse "$tok" "not-found：连上的机器里都没有（或不是当前用户的会话）"; continue; fi
      if [ "$nm" -gt 1 ]; then refuse "$tok" "ambiguous：匹配到 $nm 个，写长一点"; continue; fi
      ep=${m%%$'\t'*}
      if [ $(( (now_s - ep) / 60 )) -lt "$PROTECT_MIN" ]; then refuse "$tok" "in-use：$(( (now_s - ep) / 60 )) 分钟前还在写，可能正在使用"; continue; fi
      grep -qxF "$m" "$TMPD/cand" || printf '%s\n' "$m" >> "$TMPD/cand"
    done < "$TMPD/input"
    sort -t$'\t' -k1,1n -o "$TMPD/cand" "$TMPD/cand"
  fi
  # 时间段可能一直伸到现在：正在写的会话（通常就是当前这个）一律拿出来记 in-use
  if [ "$PKIND" != list ]; then
    : > "$TMPD/cand.ok"
    while IFS=$'\t' read -r ep sz hs rel sm; do
      if [ $(( (now_s - ep) / 60 )) -lt "$PROTECT_MIN" ]; then f=${rel#*/}; refuse "${f%.jsonl}" "in-use：$(( (now_s - ep) / 60 )) 分钟前还在写，可能正在使用"
      else printf '%s\t%s\t%s\t%s\t%s\n' "$ep" "$sz" "$hs" "$rel" "$sm" >> "$TMPD/cand.ok"; fi
    done < "$TMPD/cand"
    mv "$TMPD/cand.ok" "$TMPD/cand"
  fi
  tot=0
  while IFS=$'\t' read -r ep sz hs rel sm; do row cand "$ep" "$sz" "$hs" "$rel" "$sm"; tot=$((tot + sz)); done < "$TMPD/cand"
  n_cand=$(grep -c . "$TMPD/cand" || true)
  if [ -z "$YES" ] || [ "$n_cand" -eq 0 ]; then
    say "----- 预览 | 会话=$n_cand 大小=$(human_size "$tot") 拒绝=$n_ref 未连上=${#DOWN[@]}${DOWN[*]:+（${DOWN[*]}）} | $( [ "$n_cand" -eq 0 ] && echo 没有要删的 || echo '加 --yes 执行')"
    exit 0
  fi
  # 4 执行：每台（含本机）跑 --delete，清单同一份；各台自己占锁、自己进回收站、自己写删除记录
  cut -f4 "$TMPD/cand" > "$TMPD/del.txt"
  for h in "${REACH[@]}"; do
    if [ "$h" = "$ME" ]; then ( "$SELF_SCRIPT" --delete "$TMPD/del.txt" > "$TMPD/$h.del" 2>&1 ) &
    else ( remote_run "$h" --delete - < "$TMPD/del.txt" > "$TMPD/$h.del" 2>&1 ) & fi
  done
  wait
  n_bad=0; n_del=0
  for h in "${REACH[@]}"; do
    sum=$(grep '^----- .*deleted=' "$TMPD/$h.del" | tail -n1)
    # 这台上本来有几个（并集里记着每个会话在哪几台）：其余的它本来就没有，删了个空，正常
    have=$(awk -F'\t' -v h="$h" '{ n = split($3, a, ","); for (i = 1; i <= n; i++) if (a[i] == h) { c++; break } } END { print c + 0 }' "$TMPD/cand")
    if [ -n "$sum" ]; then
      c=$(sed -n 's/.*\(deleted=[0-9]* not-found=[0-9]* refused=[0-9]* failed=[0-9]*\).*/\1/p' <<<"$sum")
      nd=$(sed -n 's/.*deleted=\([0-9]*\).*/\1/p' <<<"$sum"); nf=$(sed -n 's/.*not-found=\([0-9]*\).*/\1/p' <<<"$sum")
      n_del=$((n_del + nd))
      [[ "$c" == *"failed=0"* ]] || n_bad=$((n_bad + 1))
      note="这台有 $have 个"
      [ "$nf" -gt 0 ] && note="$note，另 $nf 个它本来就没有（空删除，正常）"
      say "$(printf '%-9s %-8s %s（%s）' exec "$h" "$c" "$note")"
      grep -E '^(refused|delete-failed) ' "$TMPD/$h.del" | sed "s/^/          $h: /" | while IFS= read -r l; do say "$l"; done
    elif grep -q '另一次 session 同步进行中' "$TMPD/$h.del"; then
      n_bad=$((n_bad + 1)); say "$(printf '%-9s %-8s %s' exec "$h" "busy：那台正在同步，这次没删；workspace 目录的会话会在它下次同步时按删除记录补删")"
    else
      n_bad=$((n_bad + 1)); say "$(printf '%-9s %-8s %s' exec "$h" "failed：$(tail -n1 "$TMPD/$h.del")")"
    fi
  done
  for h in ${DOWN[@]+"${DOWN[@]}"}; do
    say "$(printf '%-9s %-8s %s' pending "$h" "没连上：workspace 目录的会话在它下次同步时按删除记录补删；其他目录的等它在线后再跑一次同样的 purge")"
  done
  say "----- 已执行 | 会话=$n_cand 大小=$(human_size "$tot") 各台删除合计=$n_del 出错=$n_bad 未连上=${#DOWN[@]} | 回收站：各台 logs/trash/<时间戳>/，7 天后自动清理"
  [ "$n_bad" -eq 0 ] && [ "${#DOWN[@]}" -eq 0 ] && exit 0 || exit 1
fi

exec 9>"$LOGDIR/.lock-sessions"
if ! flock -n 9; then
  echo "另一次 session 同步进行中（$LOGDIR/.lock-sessions 被占用），本次退出"
  exit 0
fi

# ---------- --delete（单机）：会话连同同名子目录移进回收站，并写删除记录 ----------
# 清单每行：<目录名>/<文件>（--list-sessions 的第一列），或裸文件名（= workspace 目录，兼容旧用法）。
# 回收站放 logs/ 下：sync-sessions 只同步 projects/<proj>/，logs/ 不在其中，回收站不会被别的机器当成新会话拉回来。
# 删除记录只对 workspace 目录（唯一参与同步的）有意义：写进 $TOMB_DIR，随同步传开，离线的机器回来后自己补删。
if [ "$MODE" = delete ]; then
  say "===== $NOW sync-sessions mode=delete me=${SYNC_SESSIONS_SELF:-$(hostname -s)} user=$USER_ROOT ====="
  TS=$(date '+%F-%H%M%S'); TRASH="$LOGDIR/trash/$TS"
  now_s=$(date +%s); TOMB_NEW=()
  d_ok=0 d_nf=0 d_ref=0 d_err=0
  dsay() { printf '%-14s %s\n' "$1" "$2"; log "$(printf '%-14s %s' "$1" "$2")"; }
  while IFS= read -r rel || [ -n "$rel" ]; do
    rel=$(printf '%s' "$rel" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
    [ -n "$rel" ] || continue
    case "$rel" in
      /*|*..*|*/*/*) dsay refused "$rel  越界路径"; d_ref=$((d_ref+1)); continue ;;
      */*)           dname=${rel%%/*}; fname=${rel#*/} ;;
      *)             dname=${SRC##*/}; fname=$rel ;;
    esac
    if ! [[ "$fname" =~ ^[A-Za-z0-9._-]+\.jsonl$ ]]; then dsay refused "$rel  不是会话文件"; d_ref=$((d_ref+1)); continue; fi
    dir=$(dir_of "$dname")
    if [ -z "$dir" ]; then
      # 名字属于当前用户、只是这台没有这个目录（非 workspace 目录不参与同步，常见）= 空删除，不是拒绝
      case "$dname" in
        "$UMANGLE"|"$UMANGLE"-*|"${SRC##*/}") dsay not-found "$rel"; d_nf=$((d_nf+1)); continue ;;
      esac
      dsay refused "$rel  不是当前用户的会话目录"; d_ref=$((d_ref+1)); continue
    fi
    f="$dir/$fname"
    if [ ! -e "$f" ]; then
      dsay not-found "$rel"; d_nf=$((d_nf+1))
      [ "$dir" = "$SRC" ] && TOMB_NEW+=("$fname")      # 本机没有也记：防止以后从别的机器拉回来
      continue
    fi
    if ! session_owned "$dir" "$f"; then dsay refused "$rel  不是当前用户的会话（cwd 不在 $USER_ROOT 下）"; d_ref=$((d_ref+1)); continue; fi
    age=$(( (now_s - $(stat -c %Y "$f")) / 60 ))
    if [ "$age" -lt "$PROTECT_MIN" ] && [ -z "${SYNC_SESSIONS_FORCE:-}" ]; then
      dsay refused "$rel  ${age} 分钟前还在写，可能正在使用"; d_ref=$((d_ref+1)); continue
    fi
    if mkdir -p "$TRASH/$dname" && mv "$f" "$TRASH/$dname/$fname"; then
      # 同名子目录（subagents / tool-results 等）跟着走，没有就算了
      [ -d "$dir/${fname%.jsonl}" ] && mv "$dir/${fname%.jsonl}" "$TRASH/$dname/${fname%.jsonl}" 2>/dev/null
      dsay deleted "$rel"; d_ok=$((d_ok+1))
      [ "$dir" = "$SRC" ] && TOMB_NEW+=("$fname")
    else
      dsay delete-failed "$rel"; d_err=$((d_err+1))
    fi
  done < <(if [ "$DLIST" = - ]; then cat; else cat "$DLIST"; fi)
  if [ "${#TOMB_NEW[@]}" -gt 0 ]; then
    mkdir -p "$TOMB_DIR" && printf '%s\n' "${TOMB_NEW[@]}" >> "$TOMB_DIR/$TS-${SYNC_SESSIONS_SELF:-$(hostname -s)}.txt"
  fi
  say "----- $NOW | deleted=$d_ok not-found=$d_nf refused=$d_ref failed=$d_err | 回收站 $TRASH"
  [ "$d_err" -eq 0 ] && exit 0 || exit 1
fi

# ---------- 同步：机器表 ----------
load_hosts

ROWS=()
n_total=0 n_synced=0 n_uptodate=0 n_skipped=0 n_failed=0

# record <机器> <类别> <说明>：计数 + 输出一行
record() {
  local h="$1" cat="$2" detail="$3" row
  n_total=$((n_total + 1))
  case "$cat" in
    synced|would-sync)        n_synced=$((n_synced + 1)) ;;
    up-to-date)               n_uptodate=$((n_uptodate + 1)) ;;
    unreachable|rsync-failed) n_failed=$((n_failed + 1)) ;;
    *)                        n_skipped=$((n_skipped + 1)) ;;
  esac
  row=$(printf '%-14s %-8s %s' "$cat" "$h" "$detail")
  ROWS+=("$row")
  say "$row"
}

# merge_memory <机器> <远端SRC> <本次拉到的 memory 文件清单>：MEMORY.md 是索引，两边各自追加过行，不能覆盖。
# 每行的键 = 链接目标「](xxx.md)」，没有链接就整行为键。规则：
#   - 本机已有的键：只有当这次 rsync 真把它指向的 memory/xxx.md 拉了过来（说明对方正文更新），才换成对方那行；
#   - 本机没有的键：按对方顺序追加到末尾。
# 即索引行跟着正文走。正文由 rsync --update 收敛，索引也就跟着收敛；不会出现各机器各留一份旧文字（2026-09-23 修：
# 原先按整个 MEMORY.md 的 mtime 定新旧，谁先合并谁就变新，三台会各自停在不同文字上，永不收敛）。
# stdout 输出新增行数；对方没有该文件输出 "-"。
merge_memory() {
  local h="$1" rsrc="$2" fresh="$3" local_f="$SRC/memory/MEMORY.md" tmp="$LOGDIR/.memory-$h.$$" added
  if [ -n "$FAKE_REMOTE" ]; then
    [ -r "$rsrc/memory/MEMORY.md" ] || { echo -; return; }
    cp -p "$rsrc/memory/MEMORY.md" "$tmp"
  else
    if ! rsync -t --timeout=60 "$rsrc/memory/MEMORY.md" "$tmp" 2>/dev/null; then rm -f "$tmp"; echo -; return; fi
  fi
  [ -r "$local_f" ] || local_f=/dev/null
  awk '
    function key(l,  k) { return match(l, /\]\([^)]+\)/) ? substr(l, RSTART, RLENGTH) : l }
    function target(k) { return (substr(k,1,2) == "](") ? substr(k, 3, length(k)-3) : "" }
    FILENAME==ARGV[1] { fresh[$0]=1; next }                       # 本次拉到的 memory 文件名
    FILENAME==ARGV[2] { n++; line[n]=$0; k=key($0); at[k]=n; next } # 本机：保序
    { k=key($0); t=target(k)
      if (k in at) { if (t != "" && (t in fresh)) line[at[k]]=$0 }  # 正文更新了才换文字
      else if (!(k in appended)) { appended[k]=1; n++; line[n]=$0; added++ } }
    END { for (i=1; i<=n; i++) print line[i]; print added+0 > "/dev/stderr" }
  ' "$fresh" "$local_f" "$tmp" > "$tmp.merged" 2> "$tmp.added"
  added=$(cat "$tmp.added" 2>/dev/null); added=${added:-0}
  if [ "$MODE" = sync ] && ! cmp -s "$tmp.merged" "$local_f"; then
    log "--- $h: MEMORY.md 合并，新增 $added 行，按正文更新替换 $(diff <(cat "$local_f") "$tmp.merged" 2>/dev/null | grep -c '^<') 行"
    mkdir -p "$SRC/memory"
    mv "$tmp.merged" "$SRC/memory/MEMORY.md"
  fi
  rm -f "$tmp" "$tmp.merged" "$tmp.added"
  echo "$added"
}

# process_host <别名>：探活 → rsync → 合并 MEMORY.md → 记一行
process_host() {
  local h="$1" rsrc out rc new upd memo changed detail
  # 1 探活：对方有没有这个 workspace 的 session 目录
  if [ -n "$FAKE_REMOTE" ]; then
    rsrc="$FAKE_REMOTE/$h"
    [ -d "$rsrc" ] || { record "$h" no-data "对方没有 session 目录"; return; }
  else
    out=$(ssh "${SSH_OPTS[@]}" "$h" test -d "$SRC" 2>&1); rc=$?
    if [ "$rc" -eq 255 ]; then record "$h" unreachable "$(printf '%s\n' "$out" | tail -n1)"; return; fi
    if [ "$rc" -ne 0 ]; then record "$h" no-data "对方没有 session 目录"; return; fi
    rsrc="$h:$SRC"
  fi
  # 2 拉 session 与 memory 正文（MEMORY.md 单独合并）。--update：同名只在对方更新时覆盖；永不 --delete
  local dry=(); [ "$MODE" = dry-run ] && dry=(-n)
  [ "$MODE" = sync ] && mkdir -p "$SRC"
  log "--- $h: rsync $rsrc/ -> $SRC/"
  out=$(timeout 300 rsync -a --update --itemize-changes --timeout=120 ${dry[@]+"${dry[@]}"} \
        --exclude 'memory/MEMORY.md' --exclude-from="$TOMB_EXCL" "$rsrc/" "$SRC/" 2>&1); rc=$?
  [ -n "$out" ] && log "$out"
  if [ "$rc" -ne 0 ]; then record "$h" rsync-failed "$(printf '%s\n' "$out" | tail -n1)"; return; fi
  new=$(printf '%s\n' "$out" | grep -c '^>f+++++++++' || true)
  upd=$(printf '%s\n' "$out" | grep -c '^>f[^+]' || true)
  # 这次从对方拉来的 memory/*.md（新增或更新），它们的索引行应以对方为准
  local freshf="$LOGDIR/.memfresh-$h.$$"
  printf '%s\n' "$out" | sed -n 's#^>f[^ ]* memory/##p' > "$freshf"
  # 3 MEMORY.md 逐行合并
  memo=$(merge_memory "$h" "$rsrc" "$freshf")
  rm -f "$freshf"
  detail="+$new new ~$upd updated"
  changed=$((new + upd))
  if [ "$memo" != - ]; then detail="$detail memory+$memo"; changed=$((changed + memo)); fi
  if [ "$changed" -eq 0 ]; then record "$h" up-to-date "$detail"
  elif [ "$MODE" = dry-run ]; then record "$h" would-sync "$detail"
  else record "$h" synced "$detail"; fi
}

# 删除记录里的会话：拉的时候跳过（别的机器还没补删时不会被拉回来），拉完把本机残留补删掉
tomb_names() { cat "$TOMB_DIR"/*.txt 2>/dev/null | grep -E '^[A-Za-z0-9._-]+\.jsonl$' | sort -u; }
TOMB_EXCL=$(mktemp "${TMPDIR:-/tmp}/sync-sessions-tomb.XXXXXX")   # 不放 logs/：用户会随手删 logs/
tomb_names | while read -r n; do printf '/%s\n/%s/\n' "$n" "${n%.jsonl}"; done > "$TOMB_EXCL"
apply_tombstones() {
  local n f cnt=0 now_s trash
  now_s=$(date +%s); trash="$LOGDIR/trash/$(date '+%F-%H%M%S')-tombstone/${SRC##*/}"
  while read -r n; do
    f="$SRC/$n"; [ -e "$f" ] || continue
    [ $(( (now_s - $(stat -c %Y "$f")) / 60 )) -lt "$PROTECT_MIN" ] && continue   # 正在用的先不动，下次再说
    cnt=$((cnt + 1))
    [ "$MODE" = sync ] || continue
    mkdir -p "$trash" && mv "$f" "$trash/$n" && log "--- 删除记录：$n 移进 $trash"
    [ -d "$SRC/${n%.jsonl}" ] && mv "$SRC/${n%.jsonl}" "$trash/${n%.jsonl}" 2>/dev/null
  done < <(tomb_names)
  echo "$cnt"
}

say "===== $NOW sync-sessions mode=$MODE me=$ME src=$SRC ====="
for h in ${OTHERS[@]+"${OTHERS[@]}"}; do
  process_host "$h"
done
rm -f "$TOMB_EXCL"
n_purged=$(apply_tombstones)
if [ "$n_purged" -gt 0 ]; then   # 不进计数：计数按机器，这一行是本机动作
  row=$(printf '%-14s %-8s %s' "$( [ "$MODE" = sync ] && echo purged || echo would-purge )" local "按删除记录移进回收站 $n_purged 个会话")
  ROWS+=("$row"); say "$row"
fi

DUR=$(( $(date +%s) - START ))
SUMMARY="$NOW | synced=$n_synced up-to-date=$n_uptodate skipped=$n_skipped failed=$n_failed | ${DUR}s"
say "----- $SUMMARY (hosts $n_total)"
if [ "$MODE" = sync ]; then
  { printf '%s\n' "$SUMMARY"; printf '%s\n' ${ROWS[@]+"${ROWS[@]}"}; } > "$LOGDIR/last-sync-sessions.txt"
  # 日志类产物只留 7 天（用户 2026-09-24 定），与 sync-repos 同口径
  find "$LOGDIR" -maxdepth 1 -type f \( -name 'sync-sessions-*.log' -o -name 'cron*.log' \) -mtime +6 -delete 2>/dev/null
  find "$LOGDIR/trash" -mindepth 1 -maxdepth 1 -type d -mtime +6 -exec rm -rf {} + 2>/dev/null
fi
[ "$n_failed" -eq 0 ] && exit 0 || exit 1
