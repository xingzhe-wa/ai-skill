# sync-sessions 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 一个 `sync-sessions.sh` + `SKILL.md`，让三台开发机（dev15/dev16/dev13）上 `~/.claude/projects/-home-portman-users-wuan-workspace/` 取并集，手动 `/sync-sessions` 或每日 cron 触发。

**Architecture:** 每台自治、只拉不推：脚本读 sync-repos 的 `hosts.conf`，对其他每台 `rsync -a --update` 拉到本机同路径；`memory/MEMORY.md` 单独逐行合并去重。输出格式、锁、日志、`--status`、SKILL.md 弹窗流程全部照搬 sync-repos。设计见同目录 `DESIGN.md`。

**Tech Stack:** bash 4.4、rsync 3.1.2、ssh（别名由 `sync-repos/ssh-mesh.sh` 维护）、flock、cron。

## Global Constraints

- workspace 不是 git 仓，**没有 commit 步骤**；每个 task 结束以测试脚本通过为准。
- 脚本必须可移植：三台机器路径完全相同（`/home/portman/users/wuan/workspace`），不写死 IP、不写死 `-home-portman-users-wuan-workspace`（从 `WS` 推导：非字母数字全换成 `-`）。
- 永不 `rsync --delete`，本机永不写远程磁盘。
- 测试全部在临时目录里跑，通过 `SYNC_SESSIONS_WS / SYNC_SESSIONS_SRC / SYNC_SESSIONS_HOSTS / SYNC_SESSIONS_SELF / SYNC_SESSIONS_FAKE_REMOTE` 五个环境变量隔离，不碰真实 `~/.claude`。
- 输出格式：每台一行 `<类别> <机器> <说明>`；末尾 `----- 时间 | synced=N up-to-date=N skipped=N failed=N | 耗时s (hosts M)`；`last-sync-sessions.txt` 首行即摘要（不含 `----- ` 前缀和 `(hosts M)`）。
- 类别：`synced` / `would-sync`（dry-run）/ `up-to-date` / `no-data` / `unreachable` / `rsync-failed`。失败 = `unreachable` + `rsync-failed`，跳过 = `no-data`。
- 退出码：0 无失败，1 有失败，2 参数或机器表错误；`--status` 恒 0；锁冲突 0。
- 中文注释、中文输出，与 sync-repos.sh 同风格。
- 部署到远程机器只允许：`scp` 本目录、`--dry-run`、正式跑一次、追加 crontab 一行（`# wuan sync-sessions` 标识，先 grep 防重复）。

---

## 文件结构

| 文件 | 职责 |
|---|---|
| `sync-sessions/sync-sessions.sh` | 唯一执行体：环境、参数、`--status`、锁、逐机 rsync、MEMORY.md 合并、摘要与 last-sync 文件 |
| `sync-sessions/test-sync-sessions.sh` | 自测：用 FAKE_REMOTE 目录代替 ssh，覆盖 status / dry-run / sync / 二次 sync / rsync-failed / 锁 |
| `sync-sessions/SKILL.md` | `/sync-sessions` 入口说明，给 Claude 读 |
| `sync-sessions/DESIGN.md` | 已有 |
| `sync-repos/hosts.conf`、`sync-repos/ssh-mesh.sh` | 复用，不改 |

---

### Task 1: 脚本骨架 —— 环境、参数、`--status`、锁

**Files:**
- Create: `/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh`
- Create: `/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/test-sync-sessions.sh`

**Interfaces:**
- Produces: 环境变量 `WS LOGDIR HOSTS SRC FAKE_REMOTE MODE`；函数 `status_line`；锁文件 `$LOGDIR/.lock-sessions`；last 文件名 `$LOGDIR/last-sync-sessions.txt`。Task 2 在 `# ---------- 主体` 之后追加。

- [ ] **Step 1: 写测试脚本的 status 与锁两段**

```bash
#!/usr/bin/env bash
# sync-sessions.sh 自测。用法: ./test-sync-sessions.sh   全部在临时目录里跑，不碰真实 ~/.claude 与 workspace。
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SCRIPT="$HERE/sync-sessions.sh"
export PATH=/usr/local/bin:/usr/bin:/bin TZ=Asia/Shanghai

T=$(mktemp -d "${TMPDIR:-/tmp}/sync-sessions-test.XXXXXX")
trap 'chmod -R u+rwx "$T" 2>/dev/null; rm -rf "$T"' EXIT
pass=0; fail=0
ok()   { pass=$((pass+1)); echo "  ok   $1"; }
bad()  { fail=$((fail+1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '%s\n' "$2" | sed 's/^/       /'; }
# assert_line <描述> <输出> <正则>
assert_line() { if printf '%s\n' "$2" | grep -Eq "$3"; then ok "$1"; else bad "$1" "want /$3/ in:"$'\n'"$2"; fi; }

# 所有用例共用的隔离环境
WS="$T/ws"; SRC="$T/local"; REMOTE="$T/remote"; HOSTS="$T/hosts.conf"
mkdir -p "$WS/logs" "$SRC" "$REMOTE"
printf 'dev15 10.0.0.15\ndev16 10.0.0.16\ndev13 10.0.0.13\n' > "$HOSTS"
run() { SYNC_SESSIONS_WS="$WS" SYNC_SESSIONS_SRC="$SRC" SYNC_SESSIONS_HOSTS="$HOSTS" SYNC_SESSIONS_SELF=dev15 SYNC_SESSIONS_FAKE_REMOTE="$REMOTE" "$SCRIPT" "$@"; }

# ---------- 参数 ----------
echo "== 参数"
out=$(run --bogus 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "未知参数 exit 2" || bad "未知参数 exit $rc"

# ---------- --status ----------
echo "== --status"
out=$(run --status); rc=$?
assert_line "status: 无文件" "$out" '^session 同步：尚未运行过'
[ "$rc" -eq 0 ] && ok "status: 无文件 exit 0" || bad "status: 无文件 exit $rc"

printf '%s | synced=1 up-to-date=1 skipped=0 failed=0 | 4s\n' "$(date '+%F %T')" > "$WS/logs/last-sync-sessions.txt"
out=$(run --status)
assert_line "status: 新鲜" "$out" '^session 同步：[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2} 完成，1 有更新 / 1 已最新 / 0 跳过 / 0 失败。详情 /sync-sessions status$'

printf '%s | synced=0 up-to-date=2 skipped=0 failed=0 | 3s\n' "$(date -d '2 days ago' '+%F %T')" > "$WS/logs/last-sync-sessions.txt"
out=$(run --status)
assert_line "status: 过期" "$out" '（已 4[0-9]h 未同步，可跑 /sync-sessions）$'
rm -f "$WS/logs/last-sync-sessions.txt"

# ---------- 锁 ----------
echo "== 锁"
( exec 9>"$WS/logs/.lock-sessions"; flock 9; sleep 3 ) &
sleep 0.5
out=$(run); rc=$?
assert_line "lock: 提示" "$out" '^另一次 session 同步进行中'
[ "$rc" -eq 0 ] && ok "lock: exit 0" || bad "lock: exit $rc"
wait

echo "== 结果: pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `chmod +x test-sync-sessions.sh && ./test-sync-sessions.sh`
Expected: 多条 `FAIL`（脚本不存在），末行 `pass=0 fail=N`，退出 1。

- [ ] **Step 3: 写脚本骨架**

```bash
#!/usr/bin/env bash
# sync-sessions.sh — 把 hosts.conf 里其他机器上同一 workspace 的 Claude Code session 目录拉到本机（只拉不推，三台取并集）。设计见同目录 DESIGN.md。
# 用法: sync-sessions.sh            从其他每台拉一轮，写 logs/last-sync-sessions.txt
#       sync-sessions.sh --dry-run  rsync -n，只报告会新增/更新多少文件，不写任何东西
#       sync-sessions.sh --status   打印上次同步的一行摘要，恒退出 0
set -u

# ---------- 环境：cron 里什么都没有，全部显式 ----------
SKILL_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WS=${SYNC_SESSIONS_WS:-$(cd "$SKILL_DIR/../../.." && pwd)}
LOGDIR="$WS/logs"
# 机器表复用 sync-repos 的，不存第二份
HOSTS=${SYNC_SESSIONS_HOSTS:-$SKILL_DIR/../sync-repos/hosts.conf}
export HOME=${HOME:-$(getent passwd "$(id -un)" | cut -d: -f6)}
export PATH=/usr/local/bin:/usr/bin:/bin TZ=Asia/Shanghai LANG=C.UTF-8 LC_ALL=C.UTF-8
# Claude Code 的项目目录名 = workspace 绝对路径里非字母数字全部换成 -
PROJ_NAME=$(printf '%s' "$WS" | sed 's/[^A-Za-z0-9]/-/g')
SRC=${SYNC_SESSIONS_SRC:-$HOME/.claude/projects/$PROJ_NAME}
# 测试钩子：设了就不走 ssh，把 $FAKE_REMOTE/<别名> 当作那台机器的 SRC
FAKE_REMOTE=${SYNC_SESSIONS_FAKE_REMOTE:-}
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10)

MODE=sync
case "${1:-}" in
  "")            ;;
  --dry-run)     MODE=dry-run ;;
  --status)      MODE=status ;;
  -h|--help)     sed -n '2,5p' "$0"; exit 0 ;;
  *)             echo "unknown arg: $1" >&2; exit 2 ;;
esac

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

# ---------- 主体：Task 2 追加在这里 ----------
mkdir -p "$LOGDIR"
exec 9>"$LOGDIR/.lock-sessions"
if ! flock -n 9; then
  echo "另一次 session 同步进行中（$LOGDIR/.lock-sessions 被占用），本次退出"
  exit 0
fi
```

- [ ] **Step 4: 跑测试，确认通过**

Run: `chmod +x sync-sessions.sh && ./test-sync-sessions.sh`
Expected: `pass=8 fail=0`，退出 0。

---

### Task 2: 逐机 rsync、计数、摘要与 last-sync 文件

**Files:**
- Modify: `sync-sessions.sh`（在 `# ---------- 主体` 的 flock 之后追加）
- Modify: `test-sync-sessions.sh`（在「锁」段之前插入 fixture / dry-run / sync / 二次 sync / rsync-failed 段；锁段需要 `$WS/logs` 已存在，保持在最后）

**Interfaces:**
- Consumes: Task 1 的 `WS LOGDIR HOSTS SRC FAKE_REMOTE MODE SSH_OPTS`
- Produces: 函数 `log say record process_host`；`process_host <别名>` 内部调用 `merge_memory <别名> <远端SRC>`（Task 3 实现，本 task 先放一个恒返回 `-` 的占位实现，`-` 表示「对方没有 MEMORY.md，说明里不显示 memory 项」）。

- [ ] **Step 1: 在测试脚本「锁」段之前插入 fixture 与 dry-run / sync 用例**

```bash
# ---------- fixture ----------
echo "== fixture"
# 本机：only-local 独有；same 比对方旧；mine 比对方新；memory A/B
mkdir -p "$SRC/memory"
echo local-only > "$SRC/only-local.jsonl"
echo same-old   > "$SRC/same.jsonl";  touch -d '2 hours ago' "$SRC/same.jsonl"
echo mine-new   > "$SRC/mine.jsonl"
printf '# 索引\n\n- [A](a.md) — a\n- [B](b.md) — b\n' > "$SRC/memory/MEMORY.md"
echo a > "$SRC/memory/a.md"; echo b > "$SRC/memory/b.md"
# dev13：new1 独有；same 比本机新；mine 比本机旧；子目录 tool-results；memory A/C
mkdir -p "$REMOTE/dev13/memory" "$REMOTE/dev13/new1/tool-results"
echo remote-new1 > "$REMOTE/dev13/new1.jsonl"
echo tr          > "$REMOTE/dev13/new1/tool-results/x.txt"
echo same-new    > "$REMOTE/dev13/same.jsonl"
echo mine-old    > "$REMOTE/dev13/mine.jsonl"; touch -d '2 hours ago' "$REMOTE/dev13/mine.jsonl"
printf '# 索引\n\n- [A](a.md) — a\n- [C](c.md) — c\n' > "$REMOTE/dev13/memory/MEMORY.md"
echo c > "$REMOTE/dev13/memory/c.md"
# dev16：没有目录 → no-data
mem_before=$(stat -c %Y "$SRC/memory/MEMORY.md")

# ---------- --dry-run ----------
echo "== --dry-run"
out=$(run --dry-run); rc=$?
assert_line "dry: dev13"  "$out" '^would-sync +dev13 +\+3 new ~1 updated memory\+1$'
assert_line "dry: dev16"  "$out" '^no-data +dev16 +'
assert_line "dry: 汇总"   "$out" '^----- .* \| synced=1 up-to-date=0 skipped=1 failed=0 \| [0-9]+s \(hosts 2\)$'
[ "$rc" -eq 0 ] && ok "dry: exit 0" || bad "dry: exit $rc"
[ ! -e "$WS/logs/last-sync-sessions.txt" ] && ok "dry: 不写 last-sync-sessions.txt" || bad "dry: 写了 last-sync-sessions.txt"
[ ! -e "$SRC/new1.jsonl" ] && ok "dry: 没拉文件" || bad "dry: 拉了文件"
[ "$(cat "$SRC/memory/MEMORY.md" | wc -l)" -eq 4 ] && ok "dry: MEMORY.md 未改" || bad "dry: MEMORY.md 被改"

# ---------- sync ----------
echo "== sync"
out=$(run); rc=$?
assert_line "sync: dev13" "$out" '^synced +dev13 +\+3 new ~1 updated memory\+1$'
assert_line "sync: dev16" "$out" '^no-data +dev16 +'
[ "$rc" -eq 0 ] && ok "sync: exit 0" || bad "sync: exit $rc"
[ "$(cat "$SRC/new1.jsonl")" = remote-new1 ] && ok "sync: 对方独有已拉来" || bad "sync: new1 缺失"
[ "$(cat "$SRC/new1/tool-results/x.txt" 2>/dev/null)" = tr ] && ok "sync: 子目录已拉来" || bad "sync: 子目录缺失"
[ "$(cat "$SRC/same.jsonl")" = same-new ] && ok "sync: 对方更新的覆盖了本机" || bad "sync: same 未覆盖"
[ "$(cat "$SRC/mine.jsonl")" = mine-new ] && ok "sync: 本机更新的未被覆盖" || bad "sync: mine 被覆盖"
[ -e "$SRC/only-local.jsonl" ] && ok "sync: 本机独有保留" || bad "sync: only-local 丢了"
[ "$(cat "$SRC/memory/c.md")" = c ] && ok "sync: memory 正文已拉来" || bad "sync: c.md 缺失"
[ "$(cat "$REMOTE/dev13/mine.jsonl")" = mine-old ] && ok "sync: 远端未被写" || bad "sync: 远端被写了"
first=$(head -n1 "$WS/logs/last-sync-sessions.txt")
assert_line "sync: last 首行" "$first" '^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} \| synced=1 up-to-date=0 skipped=1 failed=0 \| [0-9]+s$'
[ "$(wc -l < "$WS/logs/last-sync-sessions.txt")" -eq 3 ] && ok "sync: last 1 摘要 + 2 行" || bad "sync: last 行数 $(wc -l < "$WS/logs/last-sync-sessions.txt")"
ls "$WS/logs"/sync-sessions-*.log >/dev/null 2>&1 && ok "sync: 日志文件存在" || bad "sync: 无日志文件"
grep -q '^>f+++++++++ new1.jsonl' "$WS/logs"/sync-sessions-*.log && ok "sync: itemize 进了日志" || bad "sync: 日志无 itemize"
out=$(run --status)
assert_line "sync 后 status" "$out" '完成，1 有更新 / 0 已最新 / 1 跳过 / 0 失败。'

# ---------- 第二次 sync：应 up-to-date ----------
echo "== sync2"
out=$(run); rc=$?
assert_line "sync2: dev13 up-to-date" "$out" '^up-to-date +dev13 +\+0 new ~0 updated memory\+0$'
[ "$rc" -eq 0 ] && ok "sync2: exit 0" || bad "sync2: exit $rc"

# ---------- rsync-failed：远端目录不可读 ----------
echo "== rsync-failed"
chmod 000 "$REMOTE/dev13"
out=$(run); rc=$?
chmod 755 "$REMOTE/dev13"
assert_line "fail: dev13" "$out" '^rsync-failed +dev13 +.+'
assert_line "fail: 汇总"  "$out" 'failed=1 \|'
[ "$rc" -eq 1 ] && ok "fail: exit 1" || bad "fail: exit $rc"
```

说明：`+3 new` = `new1.jsonl`、`new1/tool-results/x.txt`、`memory/c.md`；`~1 updated` = `same.jsonl`；`memory+1` = `- [C](c.md) — c` 这一行（Task 3 实现前先失败，本 task 结束时 memory 断言仍 FAIL，属预期）。

- [ ] **Step 2: 跑测试，确认新用例失败**

Run: `./test-sync-sessions.sh`
Expected: dry / sync / sync2 / fail 段全部 FAIL（脚本执行到 flock 后就结束，没有输出），status 和锁段仍 ok。

- [ ] **Step 3: 在脚本末尾追加主体**

```bash
START=$(date +%s)
NOW=$(date '+%F %T')
LOG="$LOGDIR/sync-sessions-$(date +%F).log"
log() { printf '%s\n' "$*" >> "$LOG"; }        # 只进日志文件
say() { printf '%s\n' "$*"; log "$*"; }         # stdout + 日志文件

# ---------- 机器表：我是谁、要拉谁 ----------
[ -r "$HOSTS" ] || { echo "找不到机器表 $HOSTS" >&2; exit 2; }
NAMES=(); declare -A IP
while read -r n ip _; do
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

ROWS=()
n_total=0 n_synced=0 n_uptodate=0 n_skipped=0 n_failed=0

# record <机器> <类别> <说明>：计数 + 输出一行
record() {
  local h="$1" cat="$2" detail="$3" row
  n_total=$((n_total + 1))
  case "$cat" in
    synced|would-sync)       n_synced=$((n_synced + 1)) ;;
    up-to-date)              n_uptodate=$((n_uptodate + 1)) ;;
    unreachable|rsync-failed) n_failed=$((n_failed + 1)) ;;
    *)                       n_skipped=$((n_skipped + 1)) ;;
  esac
  row=$(printf '%-14s %-8s %s' "$cat" "$h" "$detail")
  ROWS+=("$row")
  say "$row"
}

# merge_memory <机器> <远端SRC>：Task 3 实现。占位：恒 "-"（对方没有 MEMORY.md）
merge_memory() { echo -; }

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
        --exclude 'memory/MEMORY.md' "$rsrc/" "$SRC/" 2>&1); rc=$?
  [ -n "$out" ] && log "$out"
  if [ "$rc" -ne 0 ]; then record "$h" rsync-failed "$(printf '%s\n' "$out" | tail -n1)"; return; fi
  new=$(printf '%s\n' "$out" | grep -c '^>f+++++++++' || true)
  upd=$(printf '%s\n' "$out" | grep -c '^>f[^+]' || true)
  # 3 MEMORY.md 逐行合并
  memo=$(merge_memory "$h" "$rsrc")
  detail="+$new new ~$upd updated"
  changed=$((new + upd))
  if [ "$memo" != - ]; then detail="$detail memory+$memo"; changed=$((changed + memo)); fi
  if [ "$changed" -eq 0 ]; then record "$h" up-to-date "$detail"
  elif [ "$MODE" = dry-run ]; then record "$h" would-sync "$detail"
  else record "$h" synced "$detail"; fi
}

say "===== $NOW sync-sessions mode=$MODE me=$ME src=$SRC ====="
for h in ${OTHERS[@]+"${OTHERS[@]}"}; do
  process_host "$h"
done

DUR=$(( $(date +%s) - START ))
SUMMARY="$NOW | synced=$n_synced up-to-date=$n_uptodate skipped=$n_skipped failed=$n_failed | ${DUR}s"
say "----- $SUMMARY (hosts $n_total)"
if [ "$MODE" = sync ]; then
  { printf '%s\n' "$SUMMARY"; printf '%s\n' ${ROWS[@]+"${ROWS[@]}"}; } > "$LOGDIR/last-sync-sessions.txt"
  find "$LOGDIR" -name 'sync-sessions-*.log' -mtime +30 -delete 2>/dev/null
fi
[ "$n_failed" -eq 0 ] && exit 0 || exit 1
```

- [ ] **Step 4: 跑测试**

Run: `./test-sync-sessions.sh`
Expected: 只剩 3 条 FAIL，都是 memory 相关：`dry: dev13`（少 `memory+1`）、`sync: dev13`、`sync2: dev13 up-to-date`（少 `memory+0`）。其余全部 ok。若 `fail: dev13` 也 FAIL，检查 `chmod 000` 后 `[ -d ]` 仍为真（是）而 rsync 报 `Permission denied`（rc 23）。

---

### Task 3: MEMORY.md 合并

**Files:**
- Modify: `sync-sessions.sh`（替换 `merge_memory() { echo -; }` 占位）
- Modify: `test-sync-sessions.sh`（在「sync」段末尾与「sync2」段末尾各加断言）

**Interfaces:**
- Consumes: `MODE SRC FAKE_REMOTE LOGDIR log`
- Produces: `merge_memory <机器> <远端SRC>` → stdout 一个数：新增行数；对方没有 MEMORY.md 时输出 `-`。sync 模式且内容有变才写文件；dry-run 只算不写。

- [ ] **Step 1: 加断言**

在「sync」段 `grep -q '^>f+++++++++ new1.jsonl'` 那行之后加：

```bash
want=$'# 索引\n\n- [A](a.md) — a\n- [B](b.md) — b\n- [C](c.md) — c'
[ "$(cat "$SRC/memory/MEMORY.md")" = "$want" ] && ok "sync: MEMORY.md 本机在前 + 对方独有行追加" || bad "sync: MEMORY.md 内容" "$(cat "$SRC/memory/MEMORY.md")"
[ "$(stat -c %Y "$SRC/memory/MEMORY.md")" -ge "$mem_before" ] && ok "sync: MEMORY.md 已重写" || bad "sync: MEMORY.md 未重写"
mem_after=$(stat -c %Y "$SRC/memory/MEMORY.md")
sleep 1.1
```

在「sync2」段 `[ "$rc" -eq 0 ]` 那行之后加：

```bash
[ "$(stat -c %Y "$SRC/memory/MEMORY.md")" -eq "$mem_after" ] && ok "sync2: MEMORY.md 无变化不重写" || bad "sync2: MEMORY.md 被重写"
```

- [ ] **Step 2: 跑测试，确认 memory 断言失败**

Run: `./test-sync-sessions.sh`
Expected: `sync: MEMORY.md 本机在前 + 对方独有行追加` FAIL（内容仍是 A/B），加上 Task 2 遗留的 3 条，共 4–5 条 FAIL。

- [ ] **Step 3: 实现 merge_memory**

用下面的函数替换占位：

```bash
# merge_memory <机器> <远端SRC>：MEMORY.md 是索引，两边各自追加过行，不能覆盖。
# 本机内容原样在前，对方独有的行（本机没有的）按对方顺序追加。stdout 输出新增行数；对方没有该文件输出 "-"。
merge_memory() {
  local h="$1" rsrc="$2" local_f="$SRC/memory/MEMORY.md" tmp="$LOGDIR/.memory-$h.$$" added
  if [ -n "$FAKE_REMOTE" ]; then
    [ -r "$rsrc/memory/MEMORY.md" ] || { echo -; return; }
    cp "$rsrc/memory/MEMORY.md" "$tmp"
  else
    if ! rsync --timeout=60 "$rsrc/memory/MEMORY.md" "$tmp" 2>/dev/null; then rm -f "$tmp"; echo -; return; fi
  fi
  [ -r "$local_f" ] || local_f=/dev/null
  # 第一个文件（本机）原样打印并登记；第二个文件（对方）只打印本机没有、且自身未重复的行
  awk 'FILENAME==ARGV[1] { seen[$0]=1; print; next } !seen[$0]++' "$local_f" "$tmp" > "$tmp.merged"
  added=$(( $(wc -l < "$tmp.merged") - $(wc -l < "$local_f") ))
  if [ "$MODE" = sync ] && ! cmp -s "$tmp.merged" "$local_f"; then
    log "--- $h: MEMORY.md 合并，新增 $added 行"
    mkdir -p "$SRC/memory"
    mv "$tmp.merged" "$SRC/memory/MEMORY.md"
  fi
  rm -f "$tmp" "$tmp.merged"
  echo "$added"
}
```

注意：本机 MEMORY.md 若末行没有换行符，`wc -l` 少算 1，`added` 会多 1；awk 输出总是带换行，所以结果文件正确，只是计数偏 1。真实文件末尾有换行（已核对），不处理。

- [ ] **Step 4: 跑测试，全部通过**

Run: `./test-sync-sessions.sh`
Expected: `pass=38 fail=0`（具体数字以实际为准，关键是 `fail=0`），退出 0。

- [ ] **Step 5: 真实 dry-run 一次**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh --dry-run`
Expected：
```
===== ... sync-sessions mode=dry-run me=dev15 src=/home/portman/.claude/projects/-home-portman-users-wuan-workspace =====
unreachable    dev16    ssh: Could not resolve hostname dev16: ...   （dev16 别名还没加，Task 5 处理）
would-sync     dev13    +N new ~0 updated memory+K                   （N ≥ 2：dev13 的两个 uuid）
----- ... | synced=1 up-to-date=0 skipped=0 failed=1 | Ns (hosts 2)
```
退出 1。`logs/last-sync-sessions.txt` 不存在。检查 `logs/sync-sessions-<日期>.log` 里 itemize 只有 `>f+++++++++`（新增）没有 `>f.` 开头的行覆盖本机文件。

---

### Task 4: SKILL.md

**Files:**
- Create: `/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/SKILL.md`

**Interfaces:**
- Consumes: 脚本的 stdout 格式、`last-sync-sessions.txt` 格式、`sync-repos/hosts.conf`、`sync-repos/ssh-mesh.sh`。

- [ ] **Step 1: 写 SKILL.md**

````markdown
---
name: sync-sessions
description: 把三台开发机（本机 dev15、dev16、dev13）上同一 workspace 的 Claude Code session 数据（~/.claude/projects/<workspace>/ 下的会话 jsonl、子目录和 memory/）取并集，让 claude --resume 在任一台都能续上别处开的会话；只拉不推，跑完必须弹结果对话框。触发：用户说「同步会话」「同步 session」「把 dev13 的会话拉过来」「同步记忆」，或 /sync-sessions [dev16|dev13|all]、/sync-sessions status [dev16|dev13|all]。cron 每天 01:10 在每台机器上各自跑同一个脚本；本 skill 只是手动入口。不同步 git 仓（那是 /sync-repos）。
---

# sync-sessions

## 一句话

跑 `sync-sessions.sh`（与 cron 同一脚本），它从 `hosts.conf` 里其他每台机器 `rsync --update` 把 session 目录拉到本机（只拉不推），读 `logs/last-sync-sessions.txt`，**用 AskUserQuestion 弹一个结果对话框**。设计见同目录 `DESIGN.md`。

## 用法

| 调用 | 做什么 | 弹窗 |
|---|---|---|
| `/sync-sessions` | 本机从其他两台拉一轮，弹结果 | 弹，**没有任何更新也弹** |
| `/sync-sessions dev16` / `dev13` | ssh 让那台跑同一脚本（那台从其他机器拉） | 弹 |
| `/sync-sessions all` | 三台各拉一轮，跑完三台都是并集，弹一个合并对话框 | 弹 |
| `/sync-sessions status [dev16\|dev13\|all]` | 不同步，只文字汇报上次结果（默认本机） | 不弹 |
| `/sync-sessions mesh [apply]` | 转到 `../sync-repos/ssh-mesh.sh check|apply`，贴矩阵 | 不弹 |

## 机器表

**唯一事实来源是 `../sync-repos/hosts.conf`**（`<别名> <IP>` 一行一台），先 `cat` 它再决定合法的机器名。脚本路径三台相同：`/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh`。

远程执行统一用：
```
timeout 600 ssh -o BatchMode=yes dev16 /home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh
```
stdout 与本地完全一样；ssh 本身失败（255）时 stderr 末行就是原因。

## 流程

1. **判断子命令**：`status` 走第 6 步；`mesh` 跑 `../sync-repos/ssh-mesh.sh <check|apply>` 原样贴输出后结束（若有「本机够不着」段落，把它给出的人工命令原样转给用户）；`all` 或 `hosts.conf` 里的别名记下目标；否则本机。
2. **同步**：本机执行
   ```
   /home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh
   ```
   远程机器用上面的 ssh 命令。`all` 时三条命令在**一个** Bash 调用里并行跑，各自 stdout 存到 scratchpad 文件再分段打印：
   ```
   S=/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh; D=<scratchpad>
   "$S" > "$D/local.out" 2>&1 & timeout 600 ssh -o BatchMode=yes dev16 "$S" > "$D/dev16.out" 2>&1 & timeout 600 ssh -o BatchMode=yes dev13 "$S" > "$D/dev13.out" 2>&1 & wait
   for h in local dev16 dev13; do echo "##### $h"; cat "$D/$h.out"; done
   ```
   超时 10 分钟。退出码 0 = 无失败，1 = 有 unreachable / rsync-failed，2 = 参数或机器表错，255 = ssh 连不上。
   若某台 stdout 是「另一次 session 同步进行中」→ 锁冲突；ssh 失败 → 连接失败，原因取 stderr 末行。
3. **读结果**：本机 `cat /home/portman/users/wuan/workspace/logs/last-sync-sessions.txt`；远程直接用第 2 步 stdout。首行 `时间 | synced=N up-to-date=N skipped=N failed=N | 耗时`，其余每行 `<类别> <机器> <说明>`。
4. **弹结果对话框（硬性要求）**：**必须调用 AskUserQuestion**，不得只用文字汇报，不得因为「没有更新」而跳过。
   - `header`：`session 同步`（远程单台 `同步 dev16`，`all` 写 `同步 3 台`）
   - `question`：一段话以问号结尾。单台把每个来源机器写进去，例如：`session 同步完成（09-23 17:00，4 秒）：dev13 +2 个新文件 ~0 更新 memory+1 行；dev16 已最新。要看明细吗？`；有失败：`…；dev16 连接失败（Permission denied (publickey)）。要看明细吗？`；`all` 按机器分三段，每段前缀机器名。锁冲突：`另一次 session 同步正在进行（可能是 cron 或别的会话），本次没有执行。要看上次的结果吗？`。
   - `options`（第一个是推荐项）：正常 `知道了`、`看明细`；有失败再加 `看失败原因`。锁冲突 `知道了`、`看上次结果`。
5. **收尾**：
   - `知道了` → 一句话结束。
   - `看明细` / `看上次结果` → last-sync-sessions.txt 除首行外放代码块，解释类别：`no-data` 是「那台没开过这个 workspace 的会话」；`unreachable` 是「ssh 连不上」；`rsync-failed` 是「rsync 出错，看日志」。
   - `看失败原因` → 从 `logs/sync-sessions-<日期>.log` 摘出 `--- <机器>: rsync` 之后的 rsync/ssh 原话，给日志路径。`Permission denied (publickey)` 的建议是跑 `/sync-sessions mesh apply`；`Could not resolve hostname` 同样是 mesh apply（别名没加）；超时是检查那台是否开机。
6. **`status`**：本机读 last-sync-sessions.txt；`status dev16` 用 `ssh -o BatchMode=yes dev16 cat /home/portman/users/wuan/workspace/logs/last-sync-sessions.txt`；`status all` 三台都读。文字汇报每台一句总览，不弹窗。
7. **不要做的事**：不 `--delete`、不手动 rsync 单个文件、不改脚本、不碰 `~/.claude` 其他目录、不在远程机器上做部署以外的写操作、不用 PushNotification。

## 类别速查

| 类别 | 含义 |
|---|---|
| `synced` | 拉成功且有变化，说明 `+N new ~M updated memory+K` |
| `up-to-date` | 拉成功，0 新增 0 更新 |
| `no-data` | 那台没有这个 workspace 的 session 目录，跳过 |
| `unreachable` | ssh 连不上，说明是 stderr 末行 |
| `rsync-failed` | rsync 非 0，看日志 |
````

- [ ] **Step 2: 核对**

Run: `head -3 SKILL.md | grep -c '^name: sync-sessions$'`
Expected: `1`。另外 `grep -n 'last-sync\.txt' SKILL.md` 应无输出（不能混用 sync-repos 的文件名）。

---

### Task 5: 部署到三台并加 cron

**Files:**
- 无新文件；远程写操作仅限 scp 本目录、crontab 追加一行。

**Interfaces:**
- Consumes: `../sync-repos/ssh-mesh.sh`、`../sync-repos/hosts.conf`。

- [ ] **Step 1: 打通 dev16**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/ssh-mesh.sh check`
Expected: 矩阵里 dev15→dev16 为 `no`。然后 `ssh-mesh.sh apply`；若打印「本机够不着 dev16」和一条人工命令，把那条命令原样交给用户在 dev16 上执行，执行后再 `apply` 一次，直到矩阵 dev15→dev16 / dev13 都是 `yes`。`ssh -o BatchMode=yes dev16 true` 退出 0。

- [ ] **Step 2: 本机正式跑一次**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh; echo EXIT=$?`
Expected: dev13 `synced +N new …`，dev16 `synced` 或 `no-data`，`EXIT=0`。然后 `ls ~/.claude/projects/-home-portman-users-wuan-workspace/ | grep -c 6f0fe4ae` 得 `2`（dev13 的 uuid jsonl + 子目录）。`wc -l ~/.claude/projects/-home-portman-users-wuan-workspace/memory/MEMORY.md` 行数 ≥ 10（本机原有 10 行，只增不减）。

- [ ] **Step 3: 分发到 dev16、dev13**

Run:
```bash
for h in dev16 dev13; do
  scp -r -o BatchMode=yes /home/portman/users/wuan/workspace/.claude/skills/sync-sessions "$h:/home/portman/users/wuan/workspace/.claude/skills/" && \
  ssh -o BatchMode=yes "$h" /home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh --dry-run
done
```
Expected: 每台 dry-run 里 `me=` 是它自己的别名，其他两台 `would-sync` 或 `up-to-date`，无 `unreachable`。若那台目录下没有 `sync-repos/hosts.conf`（sync-repos 尚未部署到那台），脚本报「找不到机器表」退出 2 —— 那就先把 `sync-repos/` 也 scp 过去。

- [ ] **Step 4: 两台各正式跑一次**

Run: `for h in dev16 dev13; do echo "## $h"; ssh -o BatchMode=yes "$h" /home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh; done`
Expected: 各 `EXIT` 0；`ssh dev13 ls ~/.claude/projects/-home-portman-users-wuan-workspace/ | wc -l` 数量与本机一致（并集）。

- [ ] **Step 5: 三台 crontab 各追加一行**

Run（对 local、dev16、dev13 各一次；远程用 `ssh <h> bash -s <<'EOS' … EOS`）：
```bash
LINE='10 1 * * * /home/portman/users/wuan/workspace/.claude/skills/sync-sessions/sync-sessions.sh >> /home/portman/users/wuan/workspace/logs/cron.log 2>&1 # wuan sync-sessions'
if crontab -l 2>/dev/null | grep -q 'wuan sync-sessions'; then echo "已有"; else { crontab -l 2>/dev/null; echo "$LINE"; } | crontab -; echo "已加"; fi
crontab -l | grep -c 'wuan sync-sessions'
```
Expected: 三台各输出 `1`。

- [ ] **Step 6: 手动走一遍 skill**

在 Claude Code 里 `/sync-sessions`，确认弹出 AskUserQuestion，正文包含 dev16 与 dev13 两段；选「看明细」能看到表格。再 `/sync-sessions status all` 三台各一句。
