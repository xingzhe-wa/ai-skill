# sync-repos 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 一个脚本把 workspace 下所有 git 仓 fetch 并对干净仓快进，由 cron 每天 01:00 跑、`/sync-repos` 手动跑、SessionStart hook 报上次结果。

**Architecture:** 单个 bash 脚本 `sync-repos.sh` 是唯一执行体，三个入口（crontab 行、workspace skill、settings.json hook）都调它。脚本自带全部环境变量，不依赖登录 shell。逐仓按固定顺序分类，结果写日志和 `logs/last-sync.txt`。

**Tech Stack:** bash 4.4、GNU coreutils/findutils、git 2.55（`~/.local/git/current/bin`）、git-lfs（`~/.local/git-lfs/current/bin`）、flock、cron。

**Spec:** `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/DESIGN.md`

## Global Constraints

- workspace 根 `/home/portman/users/wuan/workspace` **不是 git 仓**，所有「Commit」步骤省略；文件直接落盘即为交付。
- 脚本 PATH 固定为 `/home/portman/.local/git/current/bin:/home/portman/.local/git-lfs/current/bin:/usr/local/bin:/usr/bin:/bin`，新 git 必须在系统 git 之前。
- 脚本必须 `unset` 所有代理变量：`HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy`。
- 脚本 `set -u`，禁止 `set -e`。
- `--status` 恒退出 0，任何异常都不能让会话启动失败。
- 脚本任何输出不得包含凭据；不打印 LFS 响应体。
- 单仓分类顺序严格按 DESIGN.md 表格 1→10，命中即停。
- `logs/last-sync.txt` 首行格式固定：`YYYY-MM-DD HH:MM:SS | updated=N up-to-date=N skipped=N failed=N | Ns`。
- crontab 是本机多人共用，只追加带 `# wuan sync-repos` 标识的一行，不得改动其他行；追加前必须查重。
- 测试用的 fixture 仓库全部建在 `$SYNC_REPOS_WS` 指向的临时目录下，绝不在真实 workspace 里造测试仓。

## 文件结构

| 文件 | 职责 |
|---|---|
| `.claude/skills/sync-repos/sync-repos.sh` | 执行体：环境、发现仓库、逐仓分类、写日志/摘要、`--status`/`--dry-run` |
| `.claude/skills/sync-repos/test-sync-repos.sh` | 自测：在临时目录造 8 种状态的 fixture 仓，断言分类、摘要、锁、`--status` |
| `.claude/skills/sync-repos/SKILL.md` | `/sync-repos [status]` 手动入口 |
| `.claude/settings.json` | SessionStart hook |
| `logs/` | 运行时产物，脚本自建 |
| crontab（portman 共用） | 一行定时 |

---

### Task 1: 脚本骨架 + `--status`

**Files:**
- Create: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh`
- Create: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/test-sync-repos.sh`

**Interfaces:**
- Consumes: 无。
- Produces: `sync-repos.sh [--dry-run|--status]`；环境变量 `SYNC_REPOS_WS` 覆盖 workspace 路径（测试用）；函数 `status_line`；全局 `WS`、`LOGDIR`、`MODE`。Task 2 在此文件里追加 `sync` 主体。

- [x] **Step 1: 写测试脚本，先只含 `--status` 三个用例**

```bash
cat > /home/portman/users/wuan/workspace/.claude/skills/sync-repos/test-sync-repos.sh <<'EOF'
#!/usr/bin/env bash
# sync-repos.sh 自测。用法: ./test-sync-repos.sh   全部在临时目录里跑，不碰真实 workspace。
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SCRIPT="$HERE/sync-repos.sh"
export PATH=/home/portman/.local/git/current/bin:/home/portman/.local/git-lfs/current/bin:/usr/local/bin:/usr/bin:/bin
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export TZ=Asia/Shanghai

T=$(mktemp -d "${TMPDIR:-/tmp}/sync-repos-test.XXXXXX")
trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok()   { pass=$((pass+1)); echo "  ok   $1"; }
bad()  { fail=$((fail+1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '%s\n' "$2" | sed 's/^/       /'; }
# assert_line <描述> <输出> <正则>
assert_line() { if printf '%s\n' "$2" | grep -Eq "$3"; then ok "$1"; else bad "$1" "want /$3/ in:"$'\n'"$2"; fi; }

# ---------- --status ----------
echo "== --status"
WS1="$T/ws-status"; mkdir -p "$WS1/logs"
out=$(SYNC_REPOS_WS="$WS1" "$SCRIPT" --status); rc=$?
assert_line "status: 无文件" "$out" '^repo 同步：尚未运行过'
[ "$rc" -eq 0 ] && ok "status: 无文件 exit 0" || bad "status: 无文件 exit $rc"

printf '%s | updated=3 up-to-date=17 skipped=4 failed=0 | 31s\n' "$(date '+%F %T')" > "$WS1/logs/last-sync.txt"
out=$(SYNC_REPOS_WS="$WS1" "$SCRIPT" --status)
assert_line "status: 新鲜" "$out" '^repo 同步：[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2} 完成，3 更新 / 17 已最新 / 4 跳过 / 0 失败。详情 /sync-repos status$'

printf '%s | updated=0 up-to-date=20 skipped=4 failed=0 | 20s\n' "$(date -d '2 days ago' '+%F %T')" > "$WS1/logs/last-sync.txt"
out=$(SYNC_REPOS_WS="$WS1" "$SCRIPT" --status)
assert_line "status: 过期" "$out" '（已 4[0-9]h 未同步，可跑 /sync-repos）$'

echo "== 结果: pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
EOF
chmod +x /home/portman/users/wuan/workspace/.claude/skills/sync-repos/test-sync-repos.sh
```

- [x] **Step 2: 跑测试确认失败**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/test-sync-repos.sh`
Expected: 三个 FAIL（脚本不存在，`out` 为空），末行 `fail=4` 或类似，退出非 0。

- [x] **Step 3: 写脚本骨架（环境、参数、`--status`）**

```bash
cat > /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh <<'EOF'
#!/usr/bin/env bash
# sync-repos.sh — 同步 workspace 下所有 git 仓库：fetch + 干净仓快进。设计见同目录 DESIGN.md。
# 用法: sync-repos.sh            完整同步，写 logs/last-sync.txt
#       sync-repos.sh --dry-run  只 fetch，报告本应快进几个提交，不 merge
#       sync-repos.sh --status   打印上次同步的一行摘要（SessionStart hook 用），恒退出 0
set -u

# ---------- 环境：cron 里什么都没有，全部显式 ----------
SKILL_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WS=${SYNC_REPOS_WS:-$(cd "$SKILL_DIR/../../.." && pwd)}
LOGDIR="$WS/logs"
export PATH=/home/portman/.local/git/current/bin:/home/portman/.local/git-lfs/current/bin:/usr/local/bin:/usr/bin:/bin
export HOME=${HOME:-/home/portman}
export TZ=Asia/Shanghai LANG=C.UTF-8 LC_ALL=C.UTF-8
export GIT_TERMINAL_PROMPT=0
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy

MODE=sync
case "${1:-}" in
  "")            ;;
  --dry-run)     MODE=dry-run ;;
  --status)      MODE=status ;;
  -h|--help)     sed -n '2,5p' "$0"; exit 0 ;;
  *)             echo "unknown arg: $1" >&2; exit 2 ;;
esac

# ---------- --status：只读 last-sync.txt 首行，任何异常都吞掉 ----------
status_line() {
  local f="$LOGDIR/last-sync.txt" first ts counts u a s fl age_h msg
  if [ ! -r "$f" ]; then echo "repo 同步：尚未运行过，可跑 /sync-repos"; return 0; fi
  first=$(head -n1 "$f")
  ts=${first%% | *}
  counts=${first#* | }; counts=${counts%% | *}
  u=$(sed -n 's/.*updated=\([0-9]*\).*/\1/p' <<<"$counts")
  a=$(sed -n 's/.*up-to-date=\([0-9]*\).*/\1/p' <<<"$counts")
  s=$(sed -n 's/.*skipped=\([0-9]*\).*/\1/p' <<<"$counts")
  fl=$(sed -n 's/.*failed=\([0-9]*\).*/\1/p' <<<"$counts")
  age_h=$(( ( $(date +%s) - $(date -d "$ts" +%s 2>/dev/null || date +%s) ) / 3600 ))
  msg="repo 同步：${ts:5:11} 完成，${u:-?} 更新 / ${a:-?} 已最新 / ${s:-?} 跳过 / ${fl:-?} 失败。详情 /sync-repos status"
  [ "$age_h" -ge 24 ] && msg="$msg（已 ${age_h}h 未同步，可跑 /sync-repos）"
  echo "$msg"
}
if [ "$MODE" = status ]; then
  status_line 2>/dev/null || echo "repo 同步：状态读取失败，可跑 /sync-repos status"
  exit 0
fi

# ---------- sync / dry-run 主体：Task 2 追加在这里 ----------
EOF
chmod +x /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh
```

- [x] **Step 4: 跑测试确认通过**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/test-sync-repos.sh`
Expected: 4 个 ok，`fail=0`，退出 0。

- [x] **Step 5: 语法与受限 PATH 检查**

Run: `bash -n /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh && env -i /bin/bash -c '/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh --status'`
Expected: 无语法错误；`env -i`（空环境，模拟 cron）下仍打印 `repo 同步：尚未运行过，可跑 /sync-repos`。

---

### Task 2: 同步主体（发现、分类、日志、摘要、锁）

**Files:**
- Modify: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh`（在 `# ---------- sync / dry-run 主体` 之后追加）
- Modify: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/test-sync-repos.sh`（在 `echo "== 结果` 之前插入 fixture 用例）

**Interfaces:**
- Consumes: Task 1 的 `WS`、`LOGDIR`、`MODE`。
- Produces: stdout 每仓一行 `<cat> <rel> <branch> <detail>`（`printf '%-14s %-32s %-16s %s'`）；`logs/sync-YYYY-MM-DD.log`；`logs/last-sync.txt`；退出码 `failed=0 → 0`，否则 `1`；锁冲突退出 0 并打印 `另一次同步进行中`。Task 3 的 SKILL.md 与 Task 5 的实跑依赖这些格式。

- [x] **Step 1: 在测试脚本里加 fixture 用例**

把下面这段插到 `test-sync-repos.sh` 的 `echo "== 结果: pass=$pass fail=$fail"` 之前：

```bash
# ---------- fixture workspace ----------
echo "== fixture 仓库"
WS2="$T/ws"; REM="$T/remotes"; mkdir -p "$WS2/grp" "$REM"
git init -q -b master --bare "$REM/a.git"
git init -q -b master --bare "$REM/empty.git"
seed="$T/seed"; git clone -q "$REM/a.git" "$seed" 2>/dev/null
( cd "$seed" && echo c1 > f.txt && git add f.txt && git commit -qm c1 && git push -q origin master )
for r in behind diverged dirty noup detached badremote; do git clone -q "$REM/a.git" "$WS2/grp/$r"; done
( cd "$seed" && echo c2 >> f.txt && git commit -qam c2 && git push -q origin master )
( cd "$WS2/grp/dirty"    && echo local >> f.txt )
( cd "$WS2/grp/noup"     && git checkout -q -b feat )
( cd "$WS2/grp/detached" && git checkout -q --detach )
( cd "$WS2/grp/diverged" && echo mine > g.txt && git add g.txt && git commit -qm mine )
( cd "$WS2/grp/badremote"&& git remote set-url origin "$T/nonexistent.git" )
git clone -q "$REM/a.git" "$WS2/grp/uptodate"
git clone -q "$REM/empty.git" "$WS2/empty" 2>/dev/null
remote_head=$(git -C "$seed" rev-parse HEAD)

echo "== --dry-run"
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT" --dry-run); rc=$?
assert_line "dry: behind"    "$out" '^would-update +grp/behind +master +\+1$'
assert_line "dry: uptodate"  "$out" '^up-to-date +grp/uptodate +master *$'
assert_line "dry: dirty"     "$out" '^fetched-only +grp/dirty +master +dirty\(1\)$'
assert_line "dry: noup"      "$out" '^fetched-only +grp/noup +feat +no-upstream$'
assert_line "dry: detached"  "$out" '^fetched-only +grp/detached +\(detached\) +detached$'
assert_line "dry: diverged"  "$out" '^fetched-only +grp/diverged +master +dirty\(0\)$|^diverged +grp/diverged +master +ahead 1 / behind 1$|^would-update +grp/diverged'
assert_line "dry: empty"     "$out" '^empty +empty *$'
assert_line "dry: badremote" "$out" '^fetch-failed +grp/badremote +master +.+$'
assert_line "dry: 汇总"      "$out" '^----- .* \| updated=[0-9]+ up-to-date=1 skipped=[0-9]+ failed=1 \| [0-9]+s \(total 8\)$'
[ "$rc" -eq 1 ] && ok "dry: exit 1（有 fetch-failed）" || bad "dry: exit $rc"
[ ! -e "$WS2/logs/last-sync.txt" ] && ok "dry: 不写 last-sync.txt" || bad "dry: 写了 last-sync.txt"
[ "$(git -C "$WS2/grp/behind" rev-parse HEAD)" != "$remote_head" ] && ok "dry: behind 未被推进" || bad "dry: behind 被推进了"

echo "== sync"
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT"); rc=$?
assert_line "sync: behind updated" "$out" '^updated +grp/behind +master +\+1$'
assert_line "sync: diverged"       "$out" '^diverged +grp/diverged +master +ahead 1 / behind 1$'
[ "$(git -C "$WS2/grp/behind" rev-parse HEAD)" = "$remote_head" ] && ok "sync: behind 已快进到远端" || bad "sync: behind HEAD 不等于远端"
[ "$(git -C "$WS2/grp/dirty"  rev-parse HEAD)" != "$remote_head" ] && ok "sync: dirty 未被动" || bad "sync: dirty 被动了"
[ "$rc" -eq 1 ] && ok "sync: exit 1" || bad "sync: exit $rc"
first=$(head -n1 "$WS2/logs/last-sync.txt")
assert_line "sync: last-sync 首行" "$first" '^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} \| updated=1 up-to-date=1 skipped=5 failed=1 \| [0-9]+s$'
[ "$(wc -l < "$WS2/logs/last-sync.txt")" -eq 9 ] && ok "sync: last-sync 1 摘要 + 8 行" || bad "sync: last-sync 行数 $(wc -l < "$WS2/logs/last-sync.txt")"
ls "$WS2/logs"/sync-*.log >/dev/null 2>&1 && ok "sync: 日志文件存在" || bad "sync: 无日志文件"
grep -q 'fatal\|error\|does not appear' "$WS2/logs"/sync-*.log && ok "sync: git 报错进了日志" || bad "sync: 日志里没有 git 报错"
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT" --status)
assert_line "sync 后 status" "$out" '完成，1 更新 / 1 已最新 / 5 跳过 / 1 失败。'

echo "== 第二次 sync（应全部 up-to-date / 跳过，不再有 updated）"
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT")
assert_line "sync2: behind up-to-date" "$out" '^up-to-date +grp/behind +master *$'

echo "== 锁"
( exec 9>"$WS2/logs/.lock"; flock 9; sleep 3 ) &
sleep 0.5
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT"); rc=$?
assert_line "lock: 提示" "$out" '^另一次同步进行中'
[ "$rc" -eq 0 ] && ok "lock: exit 0" || bad "lock: exit $rc"
wait
```

注意 `dry: diverged` 那条：diverged 仓在 dry-run 下只会走到第 7 步 `would-update`（还没 merge 就不知道 diverged），所以断言允许 `would-update`；真正的 `diverged` 在 sync 里断言。

- [x] **Step 2: 跑测试确认失败**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/test-sync-repos.sh`
Expected: `--status` 4 个 ok；fixture 部分全部 FAIL（脚本在 `--status` 之后没有主体，`out` 为空）。

- [x] **Step 3: 追加同步主体**

```bash
cat >> /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh <<'EOF'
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

ROWS=()
n_total=0 n_updated=0 n_uptodate=0 n_skipped=0 n_failed=0

# record <rel> <cat> <branch> <detail>：计数 + 输出一行
record() {
  local rel="$1" cat="$2" branch="$3" detail="$4" row
  n_total=$((n_total + 1))
  case "$cat" in
    updated|would-update)   n_updated=$((n_updated + 1)) ;;
    up-to-date)             n_uptodate=$((n_uptodate + 1)) ;;
    fetch-failed|ff-failed) n_failed=$((n_failed + 1)) ;;
    *)                      n_skipped=$((n_skipped + 1)) ;;
  esac
  row=$(printf '%-14s %-32s %-16s %s' "$cat" "$rel" "$branch" "$detail")
  ROWS+=("$row")
  say "$row"
}

# process_repo <绝对路径>：按 DESIGN.md 表格顺序分类，命中即 return
process_repo() {
  local dir="$1" rel="${1#"$WS"/}" branch up out ndirty behind ahead
  # 1 空仓（HEAD 未出生）
  if ! git -C "$dir" rev-parse --verify -q HEAD >/dev/null 2>&1; then
    record "$rel" empty "" ""; return
  fi
  branch=$(git -C "$dir" symbolic-ref -q --short HEAD 2>/dev/null || echo "(detached)")
  # 2 fetch
  log "--- $rel: git fetch --prune origin"
  if ! out=$(timeout 300 git -C "$dir" fetch --prune origin 2>&1); then
    log "$out"; record "$rel" fetch-failed "$branch" "$(printf '%s\n' "$out" | tail -n1)"; return
  fi
  [ -n "$out" ] && log "$out"
  # 3 detached
  if [ "$branch" = "(detached)" ]; then record "$rel" fetched-only "$branch" detached; return; fi
  # 4 无 upstream
  if ! up=$(git -C "$dir" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null); then
    record "$rel" fetched-only "$branch" no-upstream; return
  fi
  # 5 脏（只看已跟踪文件）
  ndirty=$(git -C "$dir" status --porcelain --untracked-files=no 2>/dev/null | wc -l)
  if [ "$ndirty" -gt 0 ]; then record "$rel" fetched-only "$branch" "dirty($ndirty)"; return; fi
  # 6 已最新
  behind=$(git -C "$dir" rev-list --count "HEAD..$up" 2>/dev/null || echo 0)
  if [ "$behind" -eq 0 ]; then record "$rel" up-to-date "$branch" ""; return; fi
  # 7 dry-run 到此为止
  if [ "$MODE" = dry-run ]; then record "$rel" would-update "$branch" "+$behind"; return; fi
  # 8 快进
  log "--- $rel: git merge --ff-only $up"
  if out=$(timeout 300 git -C "$dir" merge --ff-only --no-edit "$up" 2>&1); then
    log "$out"; record "$rel" updated "$branch" "+$behind"; return
  fi
  log "$out"
  # 9 本地有未推提交
  ahead=$(git -C "$dir" rev-list --count "$up..HEAD" 2>/dev/null || echo 0)
  if [ "$ahead" -gt 0 ]; then record "$rel" diverged "$branch" "ahead $ahead / behind $behind"; return; fi
  # 10 其他 ff 失败（untracked 冲突、LFS 取不到等）
  record "$rel" ff-failed "$branch" "$(printf '%s\n' "$out" | tail -n1)"
}

say "===== $NOW sync-repos mode=$MODE ws=$WS ====="
mapfile -t REPOS < <(find "$WS" -mindepth 2 -maxdepth 3 -name .git \( -type d -o -type f \) -not -path '*/node_modules/*' -printf '%h\n' | sort)
for repo in ${REPOS[@]+"${REPOS[@]}"}; do
  process_repo "$repo"
done

DUR=$(( $(date +%s) - START ))
SUMMARY="$NOW | updated=$n_updated up-to-date=$n_uptodate skipped=$n_skipped failed=$n_failed | ${DUR}s"
say "----- $SUMMARY (total $n_total)"
if [ "$n_total" -gt 0 ] && [ $((n_failed * 2)) -ge "$n_total" ]; then
  say "疑似凭据或网络问题：检查 /home/portman/users/wuan/.git-credentials 与 git.fabu.ai 连通"
fi
if [ "$MODE" = sync ]; then
  { printf '%s\n' "$SUMMARY"; printf '%s\n' ${ROWS[@]+"${ROWS[@]}"}; } > "$LOGDIR/last-sync.txt"
  find "$LOGDIR" -name 'sync-*.log' -mtime +30 -delete 2>/dev/null
fi
[ "$n_failed" -eq 0 ] && exit 0 || exit 1
EOF
```

- [x] **Step 4: 跑测试确认通过**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/test-sync-repos.sh`
Expected: 全部 ok，`fail=0`，退出 0。若 `dry: 汇总` 的 `skipped` 数对不上，对照 stdout 行数与 DESIGN.md 表格重新数（dry-run 里 diverged 计入 updated，所以 skipped=4；sync 里 diverged 计入 skipped，所以 skipped=5）。

- [x] **Step 5: 空环境跑一次 dry-run，确认 cron 条件下能用**

Run: `env -i SYNC_REPOS_WS=/tmp/nonexist-$$ /bin/bash /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh --dry-run; echo "rc=$?"; rm -rf /tmp/nonexist-$$`
Expected: 打印运行头和 `----- ... (total 0)`，`rc=0`；`/tmp/nonexist-$$/logs/` 被创建（说明 mkdir 与 flock 在空环境正常）。

---

### Task 3: skill `/sync-repos`

**Files:**
- Create: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/SKILL.md`

**Interfaces:**
- Consumes: Task 2 的 stdout 行格式与 `logs/last-sync.txt` 格式、退出码。
- Produces: 用户可用 `/sync-repos` 与 `/sync-repos status`。

- [x] **Step 1: 写 SKILL.md**

```bash
cat > /home/portman/users/wuan/workspace/.claude/skills/sync-repos/SKILL.md <<'EOF'
---
name: sync-repos
description: 同步 workspace 下所有 git 仓库到远端最新（fetch + 干净仓快进），或查看上次同步结果。触发：用户说「同步代码」「拉一下所有仓」「更新一下 workspace」「拉取最新代码」，或 /sync-repos、/sync-repos status。cron 每天 01:00 也跑同一个脚本；本 skill 只是手动入口，不要用它做单仓 pull。
---

# sync-repos

## 一句话

跑 `sync-repos.sh`（与 cron 同一脚本），读 `logs/last-sync.txt`，把「更新了什么 / 跳过了什么 / 失败了什么」讲给用户。设计见同目录 `DESIGN.md`。

## 用法

| 调用 | 做什么 |
|---|---|
| `/sync-repos` | 立即同步一次，然后汇报 |
| `/sync-repos status` | 不同步，只汇报上次结果 |

## 流程

1. **判断子命令**：参数是 `status` 走第 3 步；否则第 2 步。
2. **同步**：执行
   ```
   /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh
   ```
   超时给 10 分钟。退出码 0 = 无失败，1 = 有 fetch-failed / ff-failed，2 = 参数错。stdout 是逐仓一行 + 末尾 `----- 摘要`。若输出是「另一次同步进行中」，直接告诉用户等一会再试（可能是 cron 正在跑）。
3. **读结果**：`cat /home/portman/users/wuan/workspace/logs/last-sync.txt`。首行是摘要，其余每行 `<类别> <仓> <分支> <说明>`。
4. **汇报**（中文，短）：
   - 一句总览：时间、N 更新 / N 已最新 / N 跳过 / N 失败。
   - `updated` 的仓逐个列：仓名、分支、+几个提交。没有就说「没有仓有新提交」。
   - 跳过的仓按原因分组：`dirty(N)` 说「有未提交改动，只 fetch 了」；`no-upstream` 说「本地分支无上游」；`detached` 说「detached HEAD」；`diverged` 说「本地有未推提交，需要你自己 rebase」；`empty` 说「远端是空仓」。
   - 失败的仓列出说明列的 git 原话，并给日志路径 `logs/sync-<日期>.log`。若摘要后有「疑似凭据或网络问题」那行，原样转告。
5. **不要做的事**：不替用户 stash / rebase / 处理 diverged；不改脚本；不在真实 workspace 里跑 `--dry-run` 以外的实验。

## 类别速查

| 类别 | 含义 |
|---|---|
| `updated +N` | 已快进 N 个提交 |
| `up-to-date` | 本来就是最新 |
| `fetched-only` | 只 fetch，说明列给原因：`dirty(N)` / `no-upstream` / `detached` |
| `diverged` | 本地有未推提交，快进不了 |
| `empty` | 远端空仓，跳过 |
| `fetch-failed` / `ff-failed` | 失败，看日志 |
EOF
```

- [x] **Step 2: 校验 frontmatter 能被解析**

Run: `head -4 /home/portman/users/wuan/workspace/.claude/skills/sync-repos/SKILL.md && sed -n '2p;3p' /home/portman/users/wuan/workspace/.claude/skills/sync-repos/SKILL.md | grep -c '^name: sync-repos$\|^description: '`
Expected: 输出前 4 行且计数为 2（name 与 description 都在）。

- [x] **Step 3: 演练 skill 的第 3–4 步（用 Task 2 测试留下的格式）**

Run: `SYNC_REPOS_WS=/home/portman/users/wuan/workspace /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh --status`
Expected: 此时真实 workspace 还没跑过，输出 `repo 同步：尚未运行过，可跑 /sync-repos`。这验证 skill 里写的路径正确。

---

### Task 4: SessionStart hook

**Files:**
- Create: `/home/portman/users/wuan/workspace/.claude/settings.json`（当前不存在，先 `ls` 确认；若已存在则合并 `hooks` 键而不是覆盖）

**Interfaces:**
- Consumes: `sync-repos.sh --status`（恒退出 0，一行 stdout）。
- Produces: 每次 startup / resume 会话时上下文里多一行 `repo 同步：…`。

- [x] **Step 1: 确认文件不存在**

Run: `ls -la /home/portman/users/wuan/workspace/.claude/settings.json 2>&1`
Expected: `No such file or directory`。若存在，用 `cat` 看内容，把下面的 `hooks` 键合并进去，其余键保留。

- [x] **Step 2: 写 settings.json**

```bash
cat > /home/portman/users/wuan/workspace/.claude/settings.json <<'EOF'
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
EOF
```

- [x] **Step 3: JSON 合法性 + 模拟 hook 执行**

Run: `python3 -m json.tool /home/portman/users/wuan/workspace/.claude/settings.json >/dev/null && echo json-ok; cd /home/portman/users/wuan/workspace && CLAUDE_PROJECT_DIR=/home/portman/users/wuan/workspace bash -c "$(python3 -c 'import json;print(json.load(open(".claude/settings.json"))["hooks"]["SessionStart"][0]["hooks"][0]["command"])')"; echo "rc=$?"`
Expected: `json-ok`，然后一行 `repo 同步：…`，`rc=0`。这一步把 settings.json 里的 command 字符串原样取出来执行，验证引号与变量展开没写错。

- [x] **Step 4: 真会话验证（放到 Task 5 之后做，因为那时才有真实摘要）**

见 Task 5 Step 5。

---

### Task 5: 真实 workspace 首跑

**Files:**
- 产物：`/home/portman/users/wuan/workspace/logs/sync-<今天>.log`、`logs/last-sync.txt`

**Interfaces:**
- Consumes: Task 2 脚本。
- Produces: 真实的 `last-sync.txt`，供 Task 4 Step 4 的会话验证与 Task 6 的 cron 参照。

- [x] **Step 1: dry-run 并核对 24 仓分类**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh --dry-run; echo "rc=$?"`
Expected（按 2026-09-20 摸底）：
- `empty`：`np-fms/fms-deploy`、`psa-ahtfms/esbsdk`
- `fetched-only … no-upstream`：`hdmap_service`（分支 feat/cad-layers）
- `fetched-only … dirty(23)`：`psa-ahtfms/fms-server`（分支 temp/temp_doc）
- 其余 20 个：`up-to-date` 或 `would-update +N`
- 汇总 `failed=0`，`(total 24)`，`rc=0`
- `logs/last-sync.txt` **不存在**

任何仓落到 `fetch-failed` 都要先查原因（`logs/sync-<今天>.log` 里该仓的 git 原话）再往下走，不要带着失败进 cron。

- [x] **Step 2: 正式跑**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh; echo "rc=$?"`
Expected: 分类与 Step 1 一致，只是 `would-update` 变成 `updated`；`rc=0`；`logs/last-sync.txt` 存在，首行匹配 `^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \| updated=\d+ up-to-date=\d+ skipped=4 failed=0 \| \d+s$`。

- [x] **Step 3: 抽查一个 updated 仓（若 Step 2 有 updated）**

Run: `cd /home/portman/users/wuan/workspace/<某个 updated 仓> && git rev-parse HEAD @{u} && git status --short | head -3`
Expected: 两个 SHA 相同，`status` 无输出。若 Step 2 没有任何 `updated`，改抽一个 `up-to-date` 仓做同样检查，结论相同。

- [x] **Step 4: `--status` 用真实数据**

Run: `/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh --status`
Expected: `repo 同步：09-20 HH:MM 完成，N 更新 / N 已最新 / 4 跳过 / 0 失败。详情 /sync-repos status`，无「已过期」后缀。

- [x] **Step 5: 真会话验证 hook**

让用户在 workspace 目录新开一个 Claude Code 会话（或 `/resume`），会话开头上下文应出现 Step 4 那一行。这一步需要用户操作，实施者只需在汇报里写清「新开会话应看到：<那一行>」。

---

### Task 6: crontab

**Files:**
- Modify: portman 的 crontab（共用，只追加一行）

**Interfaces:**
- Consumes: Task 5 已验证的脚本绝对路径。
- Produces: 每天 01:00 自动跑。

- [x] **Step 1: 查重，确认还没有这一行**

Run: `crontab -l | grep -c '# wuan sync-repos'`
Expected: `0`。若为 1，跳到 Step 3。

- [x] **Step 2: 追加（只加不改）**

```bash
( crontab -l 2>/dev/null; echo '0 1 * * * /home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh >> /home/portman/users/wuan/workspace/logs/cron.log 2>&1 # wuan sync-repos' ) | crontab -
```

- [x] **Step 3: 验证只多了一行，别人的行原样**

Run: `crontab -l`
Expected: 原有 4 行（syncthing 两行、yangchaohuan 的 02:30、cuijianshun 的 00:00）一字不差，末尾多一行 `0 1 * * * … # wuan sync-repos`；`grep -c '# wuan sync-repos'` 为 1。

- [x] **Step 4: 用 cron 的方式跑一遍（模拟 cron 环境）**

Run: `env -i /bin/sh -c '/home/portman/users/wuan/workspace/.claude/skills/sync-repos/sync-repos.sh >> /home/portman/users/wuan/workspace/logs/cron.log 2>&1'; echo "rc=$?"; tail -3 /home/portman/users/wuan/workspace/logs/cron.log`
Expected: `rc=0`，cron.log 末尾是本次的 `----- … failed=0` 汇总。这证明空环境 + `/bin/sh` 启动（cron 默认 shell）也能跑，因为脚本 shebang 是 bash 且自带 PATH。

- [x] **Step 5: 汇报给用户**

写清：脚本路径、三个入口各怎么用、明天 01:00 后看 `logs/sync-<日期>.log` 或开会话看那一行、以及要删除时 `crontab -e` 删掉带 `# wuan sync-repos` 的那行即可。
