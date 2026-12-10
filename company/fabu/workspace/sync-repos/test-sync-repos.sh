#!/usr/bin/env bash
# sync-repos.sh 自测。用法: ./test-sync-repos.sh   全部在临时目录里跑，不碰真实 workspace。
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SCRIPT="$HERE/sync-repos.sh"
PATH=/usr/local/bin:/usr/bin:/bin; for d in "$HOME/.local/git-lfs/current/bin" "$HOME/.local/git/current/bin"; do [ -d "$d" ] && PATH="$d:$PATH"; done; export PATH
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export TZ=Asia/Shanghai

T=$(mktemp -d "${TMPDIR:-/tmp}/sync-repos-test.XXXXXX")
trap 'rm -rf "$T"' EXIT
# 默认用空机器表：否则脚本会读真实 hosts.conf，真的 ssh 到其他开发机并往临时目录里克隆
: > "$T/nohosts"; export SYNC_REPOS_HOSTS="$T/nohosts"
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
assert_line "status: 新鲜" "$out" '^repo 同步：[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2} 完成，3 有更新 / 17 无变化 / 4 跳过 / 0 失败。详情 /sync-repos status$'

printf '%s | updated=0 up-to-date=20 skipped=4 failed=0 | 20s\n' "$(date -d '2 days ago' '+%F %T')" > "$WS1/logs/last-sync.txt"
out=$(SYNC_REPOS_WS="$WS1" "$SCRIPT" --status)
assert_line "status: 过期" "$out" '（已 4[0-9]h 未同步，可跑 /sync-repos）$'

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
git clone -q "$REM/a.git" "$WS2/deep/x/y/deeprepo"                     # 第 4 层：原先 maxdepth 3 找不到
git clone -q "$REM/a.git" "$WS2/grp/uptodate/nested"                   # 仓里的嵌套仓：归父仓管，不单独处理
c1=$(git -C "$WS2/grp/behind" rev-parse HEAD)
remote_head=$(git -C "$seed" rev-parse HEAD)
idx_before=$(stat -c %y "$WS2/grp/dirty/.git/index")
div_head=$(git -C "$WS2/grp/diverged" rev-parse HEAD)

echo "== --dry-run（仓照常 fetch）"
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT" --dry-run); rc=$?
assert_line "dry: behind"    "$out" '^fetched +grp/behind +master +\+1（工作区落后 1）$'
assert_line "dry: uptodate"  "$out" '^unchanged +grp/uptodate +master *$'
assert_line "dry: dirty"     "$out" '^fetched +grp/dirty +master +\+1（工作区落后 1）$'
assert_line "dry: noup"      "$out" '^no-upstream +grp/noup +feat *$'
assert_line "dry: detached"  "$out" '^detached +grp/detached +\(detached\) *$'
assert_line "dry: diverged"  "$out" '^fetched +grp/diverged +master +\+1（工作区领先 1 落后 1）$'
assert_line "dry: empty"     "$out" '^empty +empty *$'
assert_line "dry: badremote" "$out" '^fetch-failed +grp/badremote +master +.+$'
assert_line "dry: 深层仓"    "$out" '^unchanged +deep/x/y/deeprepo +master *$'
printf '%s\n' "$out" | grep -q 'grp/uptodate/nested' && bad "dry: 嵌套仓被单独处理" || ok "dry: 嵌套仓不单独处理"
assert_line "dry: 汇总"      "$out" '^----- .* \| updated=3 up-to-date=2 skipped=3 failed=1 behind=3 \| [0-9]+s \(total 9\)$'
[ "$rc" -eq 1 ] && ok "dry: exit 1（有 fetch-failed）" || bad "dry: exit $rc"
[ ! -e "$WS2/logs/last-sync.txt" ] && ok "dry: 不写 last-sync.txt" || bad "dry: 写了 last-sync.txt"

echo "== sync（远端再推一个提交）"
( cd "$seed" && echo c3 >> f.txt && git commit -qam c3 && git push -q origin master )
remote_head=$(git -C "$seed" rev-parse HEAD)
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT"); rc=$?
assert_line "sync: behind 拉到新提交" "$out" '^fetched +grp/behind +master +\+1（工作区落后 2）$'
assert_line "sync: uptodate 也落后了" "$out" '^fetched +grp/uptodate +master +\+1（工作区落后 1）$'
assert_line "sync: diverged"          "$out" '^fetched +grp/diverged +master +\+1（工作区领先 1 落后 2）$'
[ "$(git -C "$WS2/grp/behind" rev-parse HEAD)" = "$c1" ]            && ok "sync: 只 fetch，HEAD 没动"        || bad "sync: behind 的 HEAD 被移动了"
[ "$(git -C "$WS2/grp/behind" rev-parse origin/master)" = "$remote_head" ] && ok "sync: 远端跟踪分支已更新" || bad "sync: origin/master 没更新"
[ "$(cat "$WS2/grp/behind/f.txt")" = c1 ]                           && ok "sync: 工作区文件没动"              || bad "sync: 工作区被改了"
[ "$(tail -n1 "$WS2/grp/dirty/f.txt")" = local ]                    && ok "sync: 本地改动原样保留"            || bad "sync: dirty 的改动没了"
[ "$(stat -c %y "$WS2/grp/dirty/.git/index")" = "$idx_before" ]     && ok "sync: .git/index 未被回写"         || bad "sync: .git/index 被改写"
[ "$(git -C "$WS2/grp/diverged" rev-parse HEAD)" = "$div_head" ]    && ok "sync: 本地提交原样保留"            || bad "sync: diverged 的 HEAD 变了"
printf '%s\n' "$out" | grep -Eq '^(updated|ff-failed|diverged) ' && bad "sync: 还有快进相关类别" || ok "sync: 没有快进类别"
grep -q 'merge' "$WS2/logs"/sync-*.log && bad "sync: 日志里出现 merge" || ok "sync: 没执行 merge"
[ "$rc" -eq 1 ] && ok "sync: exit 1" || bad "sync: exit $rc"
first=$(head -n1 "$WS2/logs/last-sync.txt")
assert_line "sync: last-sync 首行" "$first" '^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} \| updated=5 up-to-date=0 skipped=3 failed=1 behind=5 \| [0-9]+s$'
[ "$(wc -l < "$WS2/logs/last-sync.txt")" -eq 10 ] && ok "sync: last-sync 1 摘要 + 9 行" || bad "sync: last-sync 行数 $(wc -l < "$WS2/logs/last-sync.txt")"
ls "$WS2/logs"/sync-*.log >/dev/null 2>&1 && ok "sync: 日志文件存在" || bad "sync: 无日志文件"
grep -q 'fatal\|error\|does not appear' "$WS2/logs"/sync-*.log && ok "sync: git 报错进了日志" || bad "sync: 日志里没有 git 报错"
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT" --status)
assert_line "sync 后 status" "$out" '完成，5 有更新 / 0 无变化 / 3 跳过 / 1 失败，5 个仓工作区落后远端（只 fetch 不合并）。'

echo "== 第二次 sync（没有新提交：unchanged，但仍报落后）"
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT")
assert_line "sync2: behind unchanged" "$out" '^unchanged +grp/behind +master +工作区落后 2$'
printf '%s\n' "$out" | grep -q '^fetched ' && bad "sync2: 又报了 fetched" || ok "sync2: 不再报 fetched"

echo "== 日志 7 天清理"
L2="$WS2/logs"
touch -d '8 days ago' "$L2/sync-2000-01-01.log" "$L2/cron-2000-01-01.log" "$L2/cron.log"
touch -d '3 days ago' "$L2/sync-2000-01-05.log"
mkdir -p "$L2/trash/old" "$L2/backup/2000-01-01" "$L2/backup/recent"; touch -d '8 days ago' "$L2/trash/old" "$L2/backup/2000-01-01"
echo todo > "$L2/pending-deletes-dev16.txt"; touch -d '8 days ago' "$L2/pending-deletes-dev16.txt"
SYNC_REPOS_WS="$WS2" "$SCRIPT" >/dev/null
[ ! -e "$L2/sync-2000-01-01.log" ] && [ ! -e "$L2/cron-2000-01-01.log" ] && [ ! -e "$L2/cron.log" ] \
                                          && ok "prune: 超过 7 天的日志已删"   || bad "prune: 老日志还在"
[ -e "$L2/sync-2000-01-05.log" ]          && ok "prune: 7 天内的日志保留"     || bad "prune: 误删了新日志"
[ ! -e "$L2/trash/old" ] && [ ! -e "$L2/backup/2000-01-01" ] && ok "prune: 过期回收站 / 备份已删" || bad "prune: 过期回收站 / 备份还在"
[ -e "$L2/backup/recent" ]                && ok "prune: 新备份保留"           || bad "prune: 误删新备份"
[ -e "$L2/pending-deletes-dev16.txt" ] && [ -e "$L2/last-sync.txt" ] && ok "prune: 欠删清单与 last-sync 不当日志删" || bad "prune: 删了状态文件"

echo "== --cron（logs/ 被整个删掉也能跑）"
rm -rf "$WS2/logs"
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT" --cron); rc=$?
[ -z "$out" ]                                   && ok "cron: stdout 为空"             || bad "cron: stdout 有输出" "$out"
[ -e "$WS2/logs/last-sync.txt" ]                && ok "cron: 自己建了 logs/ 并同步"   || bad "cron: 没跑起来"
grep -q '^----- ' "$WS2/logs/cron-$(date +%F).log" 2>/dev/null && ok "cron: 输出进了 cron-<日期>.log" || bad "cron: cron 日志里没有摘要"

echo "== 锁"
( exec 9>"$WS2/logs/.lock"; flock 9; sleep 3 ) &
sleep 0.5
out=$(SYNC_REPOS_WS="$WS2" "$SCRIPT"); rc=$?
assert_line "lock: 提示" "$out" '^另一次同步进行中'
[ "$rc" -eq 0 ] && ok "lock: exit 0" || bad "lock: exit $rc"
wait

# ---------- 多机并集（FAKE_REMOTE：$T/peers/<别名> 当作那台的 workspace） ----------
echo "== peers fixture"
WS3="$T/ws3"; PEERS="$T/peers"; P16="$PEERS/dev16"
printf 'dev15 10.0.0.15\ndev16 10.0.0.16\ndev13 10.0.0.13\n' > "$T/hosts3"   # dev13 没有目录 → no-data
mkdir -p "$WS3/grp" "$P16/grp" "$P16/docs" "$P16/logs" "$P16/.claude"
git clone -q "$REM/a.git" "$WS3/grp/uptodate"
git clone -q "$REM/a.git" "$P16/grp/uptodate"; echo x > "$P16/grp/uptodate/peer-untracked.txt"
git clone -q "$REM/a.git" "$P16/grp/newrepo"                                   # 本机缺 → 克隆
git init -q "$P16/grp/norigin"                                                  # 没有 origin → clone-failed
git clone -q "$REM/a.git" "$P16/deep/x/y/peerdeep"; echo pd > "$P16/deep/x/y/peerdeep/untracked.txt"   # 深层仓 → 克隆，不当仓外文件拷
echo doc      > "$P16/docs/x.md"                                                # 新文件
echo shared-new > "$P16/shared.md"; echo shared-old > "$WS3/shared.md"; touch -d '2 hours ago' "$WS3/shared.md"
echo keep-old > "$P16/keep.md";     echo keep-mine  > "$WS3/keep.md";   touch -d '2 hours ago' "$P16/keep.md"
echo same     > "$P16/same.md";     echo same       > "$WS3/same.md";   touch -d '2 hours ago' "$WS3/same.md"   # 只有 mtime 不同
echo peerlog  > "$P16/logs/foo.log"
echo '{}'     > "$P16/.claude/settings.local.json"
# 项目产出要同步（skill、hook、agent 历史、编辑器项目配置）；按机器装的依赖目录不同步
mkdir -p "$P16/.claude/skills/x" "$P16/.specstory/history" "$P16/grp/node_modules" "$P16/tools/.venv"
echo skill > "$P16/.claude/skills/x/SKILL.md"; echo '{}' > "$P16/.claude/settings.json"
echo h     > "$P16/.specstory/history/h.md";   echo i  > "$P16/.cursorindexingignore"
echo m     > "$P16/grp/node_modules/m.js";     echo v  > "$P16/tools/.venv/pyvenv.cfg"
runp() { SYNC_REPOS_WS="$WS3" SYNC_REPOS_HOSTS="$T/hosts3" SYNC_REPOS_SELF=dev15 SYNC_REPOS_FAKE_REMOTE="$PEERS" "$SCRIPT" "$@"; }

echo "== peers --dry-run"
out=$(runp --dry-run); rc=$?
assert_line "pdry: would-clone" "$out" '^would-clone +grp/newrepo +from dev16$'
assert_line "pdry: 深层仓"      "$out" '^would-clone +deep/x/y/peerdeep +from dev16$'
assert_line "pdry: norigin"     "$out" '^clone-failed +grp/norigin +dev16 上该仓没有 origin$'
assert_line "pdry: 仓外文件"    "$out" '^would-sync +@dev16 +仓外文件 \+5 new ~1 updated$'
assert_line "pdry: dev13"       "$out" '^no-data +@dev13 +对方没有这个 workspace$'
[ ! -e "$WS3/grp/newrepo" ] && ok "pdry: 没真克隆" || bad "pdry: 真克隆了"
[ ! -e "$WS3/docs/x.md" ] && [ "$(cat "$WS3/shared.md")" = shared-old ] && ok "pdry: 没真拉文件" || bad "pdry: 真拉了文件"

echo "== peers sync"
out=$(runp); rc=$?
assert_line "psync: cloned"     "$out" '^cloned +grp/newrepo +master +from dev16$'
assert_line "psync: 仓外文件"   "$out" '^files-synced +@dev16 +仓外文件 \+5 new ~1 updated$'
printf '%s\n' "$out" | grep -Eq '^[a-z-]+ +grp/newrepo +master *$' && bad "psync: 刚克隆的仓又进了 fetch 循环" || ok "psync: 刚克隆的仓不重复处理"
[ "$(git -C "$WS3/grp/newrepo" rev-parse HEAD 2>/dev/null)" = "$remote_head" ] && ok "psync: newrepo 在远端最新" || bad "psync: newrepo HEAD 不对"
[ ! -e "$WS3/.sync-clone-tmp" ] && ok "psync: 克隆临时目录已清理" || bad "psync: 残留 .sync-clone-tmp"
[ "$(cat "$WS3/docs/x.md" 2>/dev/null)" = doc ]  && ok "psync: 新文件拉到"           || bad "psync: docs/x.md 没拉到"
[ "$(cat "$WS3/shared.md")" = shared-new ]        && ok "psync: 对方更新的覆盖本机"   || bad "psync: shared.md 没更新"
[ "$(cat "$WS3/logs/backup/$(date +%F)/dev16/shared.md" 2>/dev/null)" = shared-old ] \
                                                  && ok "psync: 被覆盖的旧版本进了备份" || bad "psync: 没有 logs/backup/<日期>/dev16/shared.md"
[ "$(git -C "$WS3/deep/x/y/peerdeep" rev-parse HEAD 2>/dev/null)" = "$remote_head" ] && [ ! -e "$WS3/deep/x/y/peerdeep/untracked.txt" ] \
                                                  && ok "psync: 深层仓走克隆，不按文件拷" || bad "psync: 深层仓处理不对"
[ "$(cat "$WS3/keep.md")" = keep-mine ]           && ok "psync: 本机更新的不被覆盖"   || bad "psync: keep.md 被覆盖"
[ ! -e "$WS3/logs/foo.log" ]                      && ok "psync: logs/ 不同步"          || bad "psync: 拉了对方 logs"
[ ! -e "$WS3/.claude/settings.local.json" ]       && ok "psync: settings.local.json 不同步" || bad "psync: 拉了 settings.local.json"
[ -e "$WS3/.claude/skills/x/SKILL.md" ] && [ -e "$WS3/.claude/settings.json" ] \
                                                  && ok "psync: skill 与 hook 同步"      || bad "psync: .claude 下的 skill / settings.json 没拉到"
[ -e "$WS3/.specstory/history/h.md" ] && [ -e "$WS3/.cursorindexingignore" ] \
                                                  && ok "psync: agent 历史与编辑器项目配置同步" || bad "psync: .specstory / .cursorindexingignore 没拉到"
[ ! -e "$WS3/grp/node_modules" ] && [ ! -e "$WS3/tools/.venv" ] \
                                                  && ok "psync: 依赖目录不同步"          || bad "psync: 拉了 node_modules / .venv"
[ ! -e "$WS3/grp/uptodate/peer-untracked.txt" ]   && ok "psync: 不往仓里拷文件"        || bad "psync: 仓内未跟踪文件被拷进来"
[ ! -e "$WS3/grp/norigin" ]                       && ok "psync: 克隆失败不留目录"      || bad "psync: grp/norigin 残留"
[ "$rc" -eq 1 ] && ok "psync: exit 1（有 clone-failed）" || bad "psync: exit $rc"

echo "== peers 第二次 sync（收敛）"
out=$(runp)
assert_line "psync2: 仓外文件无变化" "$out" '^files-same +@dev16 +仓外文件 \+0 new ~0 updated$'
assert_line "psync2: newrepo 进入常规循环" "$out" '^unchanged +grp/newrepo +master *$'
printf '%s\n' "$out" | grep -q '^cloned ' && bad "psync2: 又克隆了一次" || ok "psync2: 不再克隆"

# ---------- delete：列候选 + 移进回收站 ----------
echo "== delete 列候选"
WS4="$T/ws4"; mkdir -p "$WS4/docs" "$WS4/grp" "$WS4/logs"
git init -q -b master --bare "$REM/d.git"
git clone -q "$REM/d.git" "$WS4/grp/inrepo" 2>/dev/null
echo x > "$WS4/grp/inrepo/code.txt"; git -C "$WS4/grp/inrepo" add -A
git -C "$WS4/grp/inrepo" commit -qm c; git -C "$WS4/grp/inrepo" push -q origin master
echo "老文档" > "$WS4/docs/old.md"; echo "新文档" > "$WS4/docs/keep.md"
mkdir -p "$WS4/tools"; echo "脚本" > "$WS4/tools/s.sh"
echo "日志" > "$WS4/logs/x.log"
rund() { SYNC_REPOS_WS="$WS4" "$SCRIPT" "$@" 2>&1; }

out=$(rund --list-deletable)
assert_line "dlist: 列出仓外文档"   "$out" '^docs/old\.md\s'
assert_line "dlist: 列出仓外脚本"   "$out" '^tools/s\.sh\s'
printf '%s\n' "$out" | grep -q 'grp/inrepo' && bad "dlist: 列了仓内文件" || ok "dlist: 不列仓内文件"
printf '%s\n' "$out" | grep -q '^logs/'      && bad "dlist: 列了 logs/"   || ok "dlist: 不列 logs/"
mkdir -p "$WS4/.claude"; echo '{}' > "$WS4/.claude/settings.local.json"
printf '%s\n' "$(rund --list-deletable)" | grep -q 'settings.local.json' \
  && bad "dlist: 列了机器专用配置" || ok "dlist: 不列 settings.local.json"
printf '.claude/settings.local.json\n' | rund --delete - | grep -q '^refused' \
  && ok "dsafe: 拒删机器专用配置" || bad "dsafe: 删了 settings.local.json"
assert_line "dlist: 带大小与时间" "$out" '^docs/old\.md\s+[0-9]+\s+[0-9]{4}-[0-9]{2}-[0-9]{2}'

echo "== delete 执行"
printf 'docs/old.md\ntools/s.sh\nnot/here.md\n' > "$T/dlist.txt"
out=$(rund --delete "$T/dlist.txt"); rc=$?
assert_line "ddel: 删掉的记 deleted"  "$out" '^deleted +docs/old\.md'
assert_line "ddel: 不存在的记 not-found" "$out" '^not-found +not/here\.md'
[ ! -e "$WS4/docs/old.md" ]  && ok "ddel: 文件已移走"      || bad "ddel: 文件还在"
[ -e "$WS4/docs/keep.md" ]   && ok "ddel: 没动没选的文件"  || bad "ddel: 误删 keep.md"
trashed=$(find "$WS4/logs/trash" -name old.md 2>/dev/null | head -1)
[ -n "$trashed" ] && ok "ddel: 进了回收站"                 || bad "ddel: 回收站里没有 old.md"
printf '%s\n' "$trashed" | grep -q '/docs/old.md$' && ok "ddel: 回收站保留原相对路径" || bad "ddel: 回收站路径不对: $trashed"
[ "$rc" -eq 0 ] && ok "ddel: exit 0" || bad "ddel: exit $rc"

echo "== delete 从 stdin 读清单（远程执行用）"
echo "临时" > "$WS4/docs/viastdin.md"
out=$(printf 'docs/viastdin.md\n' | rund --delete -)
assert_line "dstdin: deleted" "$out" '^deleted +docs/viastdin\.md'
[ ! -e "$WS4/docs/viastdin.md" ] && ok "dstdin: 文件已移走" || bad "dstdin: 文件还在"

echo "== delete 安全校验（清单里塞危险路径）"
printf 'grp/inrepo/code.txt\n../outside.md\n/etc/passwd\nlogs/x.log\n' > "$T/bad.txt"
out=$(rund --delete "$T/bad.txt")
[ -e "$WS4/grp/inrepo/code.txt" ] && ok "dsafe: 拒删仓内文件"   || bad "dsafe: 删了仓内文件"
[ -e "$WS4/logs/x.log" ]          && ok "dsafe: 拒删 logs/"     || bad "dsafe: 删了 logs/"
[ -e /etc/passwd ]                && ok "dsafe: 拒删绝对路径"   || bad "dsafe: 碰了 /etc/passwd"
assert_line "dsafe: 越界路径记 refused" "$out" '^refused +\.\./outside\.md'

echo "== delete 回收站不会被同步拉回来"
# 对方（dev16）是干净 workspace，本机 WS4 刚删了东西；同步后回收站不该出现在对方，本机也不该把删掉的文件拉回来
P16D="$T/peers2/dev16"; mkdir -p "$P16D/docs"; echo "对方的" > "$P16D/docs/peer.md"
printf 'dev13 1.1.1.13\ndev16 1.1.1.16\n' > "$T/hosts4"
out=$(SYNC_REPOS_WS="$WS4" SYNC_REPOS_SELF=dev13 SYNC_REPOS_HOSTS="$T/hosts4" \
      SYNC_REPOS_FAKE_REMOTE="$T/peers2" "$SCRIPT" 2>&1)
[ -e "$WS4/docs/peer.md" ]   && ok "dtrash: 对方新文件正常拉到" || bad "dtrash: 没拉到对方文件"
[ ! -e "$WS4/docs/old.md" ]  && ok "dtrash: 删掉的文件没被拉回来" || bad "dtrash: old.md 又回来了"
[ ! -e "$P16D/logs" ]        && ok "dtrash: 回收站没推给对方"   || bad "dtrash: 对方多了 logs/"

# ---------- 新机器：workspace 完全为空 → not-onboarded，而不是静默 files-same ----------
echo "== 空 workspace 的对端"
WS5="$T/ws5"; mkdir -p "$WS5/docs"; echo local > "$WS5/docs/mine.md"
mkdir -p "$T/peers3/dev16/ai"                    # 只有空目录：新机器刚装好就是这样（dev14 实测带个空 ai/）
mkdir -p "$T/peers3/dev15/docs"; echo peer > "$T/peers3/dev15/docs/p.md"   # 有文档没仓：正常 peer
printf 'dev13 2.2.2.13\ndev15 2.2.2.15\ndev16 2.2.2.16\n' > "$T/hosts5"
out=$(SYNC_REPOS_WS="$WS5" SYNC_REPOS_SELF=dev13 SYNC_REPOS_HOSTS="$T/hosts5" \
      SYNC_REPOS_FAKE_REMOTE="$T/peers3" "$SCRIPT" 2>/dev/null)
assert_line "empty: 空 workspace 记 not-onboarded" "$out" '^not-onboarded +@dev16 +workspace 是空的，还没接入：跑 sync-repos.sh --bootstrap dev16$'
printf '%s\n' "$out" | grep -Eq '^files-(same|synced) +@dev16' && bad "empty: 空机器仍被当成正常 peer" || ok "empty: 空机器不再报 files-same"
assert_line "empty: 有文档没仓的仍是正常 peer" "$out" '^files-synced +@dev15'
[ -e "$WS5/docs/p.md" ] && ok "empty: 正常 peer 的文件照拉" || bad "empty: dev15 的文件没拉到"
printf '%s\n' "$out" | grep -q 'skipped=1' && ok "empty: not-onboarded 计入 skipped" || bad "empty: 计数不对"

# ---------- 并行克隆：结果必须与串行逐字一致 ----------
echo "== 并行克隆 vs 串行克隆"
git init -q -b master --bare "$REM/p1.git"; git init -q -b master --bare "$REM/p2.git"; git init -q -b master --bare "$REM/p3.git"
seedp="$T/seedp"; for r in p1 p2 p3; do
  git clone -q "$REM/$r.git" "$seedp-$r"; echo $r > "$seedp-$r/f.txt"
  git -C "$seedp-$r" add -A; git -C "$seedp-$r" commit -qm init; git -C "$seedp-$r" push -q origin master
done
mk_peer() { rm -rf "$1"; mkdir -p "$1/dev16/grp"; for r in p1 p2 p3; do git clone -q "$REM/$r.git" "$1/dev16/grp/$r"; done; }
printf 'dev13 3.3.3.13\ndev16 3.3.3.16\n' > "$T/hosts6"
runc() { SYNC_REPOS_WS="$1" SYNC_REPOS_SELF=dev13 SYNC_REPOS_HOSTS="$T/hosts6" \
         SYNC_REPOS_FAKE_REMOTE="$2" SYNC_REPOS_JOBS="$3" "$SCRIPT" 2>/dev/null; }
mk_peer "$T/pser"; mkdir -p "$T/wsser"; ser=$(runc "$T/wsser" "$T/pser" 1 | grep -E '^(cloned|clone-failed)')
mk_peer "$T/ppar"; mkdir -p "$T/wspar"; par=$(runc "$T/wspar" "$T/ppar" 8 | grep -E '^(cloned|clone-failed)')
[ "$ser" = "$par" ] && ok "并行: 逐行结果与串行一致" || bad "并行: 与串行不一致" "串行:"$'\n'"$ser"$'\n'"并行:"$'\n'"$par"
[ "$(printf '%s\n' "$par" | grep -c '^cloned ')" = 3 ] && ok "并行: 3 个仓都克隆到了" || bad "并行: 克隆数不对" "$par"
for r in p1 p2 p3; do [ "$(cat "$T/wspar/grp/$r/f.txt" 2>/dev/null)" = "$r" ] || bad "并行: $r 内容不对"; done
[ ! -e "$T/wspar/.sync-clone-tmp" ] && ok "并行: 克隆临时目录已清理" || bad "并行: 残留 .sync-clone-tmp"

# ---------- 克隆失败的重试策略 ----------
echo "== 克隆重试"
# grp/norigin 是确定性失败（没有 origin），不该被重试，也不该在输出里出现两行
out=$(runp 2>/dev/null)
[ "$(printf '%s\n' "$out" | grep -c '^clone-failed +*grp/norigin\|^clone-failed  *grp/norigin')" = 1 ] \
  && ok "重试: 确定性失败只记一行" || bad "重试: norigin 出现多行" "$out"
perr2=$(SYNC_REPOS_WS="$WS3" SYNC_REPOS_HOSTS="$T/hosts3" SYNC_REPOS_SELF=dev15 \
        SYNC_REPOS_FAKE_REMOTE="$PEERS" "$SCRIPT" 2>&1 >/dev/null)
printf '%s\n' "$perr2" | grep -q '串行重试' && bad "重试: 对确定性失败也去重试了" || ok "重试: 不重试没有 origin 的仓"

# ---------- 流式进度 ----------
echo "== 流式进度"
# 注意别用 runc：它自带 2>/dev/null，会把要测的 stderr 吞掉
perr=$(SYNC_REPOS_WS="$T/wspar" SYNC_REPOS_SELF=dev13 SYNC_REPOS_HOSTS="$T/hosts6" \
       SYNC_REPOS_FAKE_REMOTE="$T/ppar" SYNC_REPOS_JOBS=8 "$SCRIPT" 2>&1 >/dev/null)
printf '%s\n' "$perr" | grep -q '^>>> \[' && ok "进度: stderr 有 >>> [n/m] 行" || bad "进度: 没有进度行" "$perr"
pout=$(runc "$T/wspar" "$T/ppar" 8 2>/dev/null)
printf '%s\n' "$pout" | grep -q '^>>>' && bad "进度: 污染了 stdout" || ok "进度: 不进 stdout"
cerr=$(SYNC_REPOS_WS="$T/wspar" SYNC_REPOS_SELF=dev13 SYNC_REPOS_HOSTS="$T/hosts6" \
       SYNC_REPOS_FAKE_REMOTE="$T/ppar" "$SCRIPT" --cron 2>&1)
printf '%s\n' "$cerr" | grep -q '^>>>' && bad "进度: --cron 下没关掉" || ok "进度: --cron 下不输出"

# ---------- --bootstrap 的前置校验 ----------
echo "== --bootstrap 校验"
out=$(SYNC_REPOS_WS="$T/wspar" "$SCRIPT" --bootstrap 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "boot: 不给别名 exit 2" || bad "boot: exit $rc"
out=$(SYNC_REPOS_WS="$T/wspar" SYNC_REPOS_HOSTS="$T/hosts6" "$SCRIPT" --bootstrap nosuch 2>&1); rc=$?
assert_line "boot: 不在机器表里就拒绝" "$out" '不在机器表里'
[ "$rc" -eq 2 ] && ok "boot: 不在机器表 exit 2" || bad "boot: exit $rc"

echo "== 结果: pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
