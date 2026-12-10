#!/usr/bin/env bash
# sync-sessions.sh 自测。用法: ./test-sync-sessions.sh   全部在临时目录里跑，不碰真实 ~/.claude 与 workspace。
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SCRIPT="$HERE/sync-sessions.sh"
export PATH=/usr/local/bin:/usr/bin:/bin TZ=Asia/Shanghai
# stdin 一律接 /dev/null：假机器会像 ssh 一样吃掉 stdin，继承到一个不关闭的管道就会挂住；要喂清单的用例自己用管道喂
exec </dev/null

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

# ---------- fixture ----------
echo "== fixture"
# 本机：only-local 独有；same 比对方旧；mine 比对方新；memory A/B
mkdir -p "$SRC/memory"
echo local-only > "$SRC/only-local.jsonl"
echo same-old   > "$SRC/same.jsonl";  touch -d '2 hours ago' "$SRC/same.jsonl"
echo mine-new   > "$SRC/mine.jsonl"
printf '# 索引\n\n- [A](a.md) — a\n- [B](b.md) — b-old\n' > "$SRC/memory/MEMORY.md"; touch -d '2 hours ago' "$SRC/memory/MEMORY.md"
echo a > "$SRC/memory/a.md"; echo b-old > "$SRC/memory/b.md"; touch -d '2 hours ago' "$SRC/memory/b.md"
# dev13：new1 独有；same 比本机新；mine 比本机旧；子目录 tool-results；memory A/C
mkdir -p "$REMOTE/dev13/memory" "$REMOTE/dev13/new1/tool-results"
echo remote-new1 > "$REMOTE/dev13/new1.jsonl"
echo tr          > "$REMOTE/dev13/new1/tool-results/x.txt"
echo same-new    > "$REMOTE/dev13/same.jsonl"
echo mine-old    > "$REMOTE/dev13/mine.jsonl"; touch -d '2 hours ago' "$REMOTE/dev13/mine.jsonl"
printf '# 索引\n\n- [A](a.md) — a-对方旧正文\n- [B](b.md) — b-new\n- [C](c.md) — c\n' > "$REMOTE/dev13/memory/MEMORY.md"
echo c > "$REMOTE/dev13/memory/c.md"
echo a > "$REMOTE/dev13/memory/a.md"; touch -d '3 hours ago' "$REMOTE/dev13/memory/a.md"   # 比本机旧 → 不传 → A 行不该变
echo b-new > "$REMOTE/dev13/memory/b.md"                                                    # 比本机新 → 传 → B 行该换
# dev16：没有目录 → no-data
mem_before=$(stat -c %Y "$SRC/memory/MEMORY.md")

# ---------- --dry-run ----------
echo "== --dry-run"
out=$(run --dry-run); rc=$?
assert_line "dry: dev13"  "$out" '^would-sync +dev13 +\+3 new ~2 updated memory\+1$'
assert_line "dry: dev16"  "$out" '^no-data +dev16 +'
assert_line "dry: 汇总"   "$out" '^----- .* \| synced=1 up-to-date=0 skipped=1 failed=0 \| [0-9]+s \(hosts 2\)$'
[ "$rc" -eq 0 ] && ok "dry: exit 0" || bad "dry: exit $rc"
[ ! -e "$WS/logs/last-sync-sessions.txt" ] && ok "dry: 不写 last-sync-sessions.txt" || bad "dry: 写了 last-sync-sessions.txt"
[ ! -e "$SRC/new1.jsonl" ] && ok "dry: 没拉文件" || bad "dry: 拉了文件"
[ "$(cat "$SRC/memory/MEMORY.md" | wc -l)" -eq 4 ] && ok "dry: MEMORY.md 未改" || bad "dry: MEMORY.md 被改"

# ---------- sync ----------
echo "== sync"
out=$(run); rc=$?
assert_line "sync: dev13" "$out" '^synced +dev13 +\+3 new ~2 updated memory\+1$'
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
want=$'# 索引\n\n- [A](a.md) — a\n- [B](b.md) — b-new\n- [C](c.md) — c'
[ "$(cat "$SRC/memory/MEMORY.md")" = "$want" ] && ok "sync: MEMORY.md 正文更新的换文字(B)、没更新的保留本机(A)、独有的追加(C)" || bad "sync: MEMORY.md 内容" "$(cat "$SRC/memory/MEMORY.md")"
[ "$(cat "$SRC/memory/a.md")" = a ] && ok "sync: 对方更旧的 memory 正文未覆盖本机" || bad "sync: a.md 被覆盖"
[ "$(stat -c %Y "$SRC/memory/MEMORY.md")" -ge "$mem_before" ] && ok "sync: MEMORY.md 已重写" || bad "sync: MEMORY.md 未重写"
mem_after=$(stat -c %Y "$SRC/memory/MEMORY.md")
sleep 1.1
out=$(run --status)
assert_line "sync 后 status" "$out" '完成，1 有更新 / 0 已最新 / 1 跳过 / 0 失败。'

# ---------- 第二次 sync：应 up-to-date ----------
echo "== sync2"
out=$(run); rc=$?
assert_line "sync2: dev13 up-to-date" "$out" '^up-to-date +dev13 +\+0 new ~0 updated memory\+0$'
[ "$rc" -eq 0 ] && ok "sync2: exit 0" || bad "sync2: exit $rc"
[ "$(stat -c %Y "$SRC/memory/MEMORY.md")" -eq "$mem_after" ] && ok "sync2: MEMORY.md 无变化不重写" || bad "sync2: MEMORY.md 被重写"

# ---------- rsync-failed：远端目录不可读 ----------
echo "== rsync-failed"
chmod 000 "$REMOTE/dev13"
out=$(run); rc=$?
chmod 755 "$REMOTE/dev13"
assert_line "fail: dev13" "$out" '^rsync-failed +dev13 +.+'
assert_line "fail: 汇总"  "$out" 'failed=1 \|'
[ "$rc" -eq 1 ] && ok "fail: exit 1" || bad "fail: exit $rc"

# ---------- 锁 ----------
echo "== 锁"
( exec 9>"$WS/logs/.lock-sessions"; flock 9; sleep 3 ) &
sleep 0.5
out=$(run); rc=$?
assert_line "lock: 提示" "$out" '^另一次 session 同步进行中'
[ "$rc" -eq 0 ] && ok "lock: exit 0" || bad "lock: exit $rc"
wait

# ---------- delete ----------
echo "== delete 列候选"
SESS="$T/sess"; WSD="$T/wsd"; mkdir -p "$SESS/memory" "$WSD/logs"
mk_sess() {  # <uuid> <天前> <首条用户消息>
  printf '%s\n' '{"type":"queue-operation","operation":"enqueue"}' > "$SESS/$1.jsonl"
  printf '{"type":"user","message":{"role":"user","content":"%s"}}\n' "$2" >> "$SESS/$1.jsonl"
  mkdir -p "$SESS/$1"; echo sidechain > "$SESS/$1/side.jsonl"
}
mk_sess aaaa1111-1111-1111-1111-111111111111 "帮我看下 fms-server 的日志"
mk_sess bbbb2222-2222-2222-2222-222222222222 "同步一下代码"
echo "记忆" > "$SESS/memory/MEMORY.md"
touch -d '40 days ago' "$SESS/aaaa1111-1111-1111-1111-111111111111.jsonl"
rund() { SYNC_SESSIONS_WS="$WSD" SYNC_SESSIONS_SRC="$SESS" SYNC_SESSIONS_HOSTS="$HOSTS" SYNC_SESSIONS_SELF=dev15 "$SCRIPT" "$@" 2>&1; }

out=$(rund --list-deletable)
assert_line "sdlist: 列出会话"     "$out" '^sess/aaaa1111-1111-1111-1111-111111111111\.jsonl\s'
assert_line "sdlist: 带摘要"       "$out" '帮我看下 fms-server 的日志'
assert_line "sdlist: 带大小与时间" "$out" '\s[0-9]+\s+[0-9]{4}-[0-9]{2}-[0-9]{2}'
printf '%s\n' "$out" | grep -q 'memory' && bad "sdlist: 列了 memory/" || ok "sdlist: 不列 memory/"
[ "$(printf '%s\n' "$out" | grep -c jsonl)" -eq 2 ] && ok "sdlist: 只列顶层会话文件" || bad "sdlist: 条数不对"

echo "== delete 执行"
printf 'aaaa1111-1111-1111-1111-111111111111.jsonl\nnope-0000-0000-0000-000000000000.jsonl\n' > "$T/sdel.txt"
out=$(rund --delete "$T/sdel.txt"); rc=$?
assert_line "sddel: deleted"   "$out" '^deleted +aaaa1111'
assert_line "sddel: not-found" "$out" '^not-found +nope-0000'
[ ! -e "$SESS/aaaa1111-1111-1111-1111-111111111111.jsonl" ] && ok "sddel: 会话已移走" || bad "sddel: 会话还在"
[ ! -e "$SESS/aaaa1111-1111-1111-1111-111111111111" ] && ok "sddel: 同名子目录一起移走" || bad "sddel: 子目录还在"
[ -e "$SESS/bbbb2222-2222-2222-2222-222222222222.jsonl" ] && ok "sddel: 没动没选的会话" || bad "sddel: 误删"
[ -n "$(find "$WSD/logs/trash" -name 'aaaa1111*.jsonl' 2>/dev/null)" ] && ok "sddel: 进了回收站" || bad "sddel: 回收站里没有"
[ -e "$SESS/memory/MEMORY.md" ] && ok "sddel: memory/ 没被碰" || bad "sddel: memory 没了"
[ "$rc" -eq 0 ] && ok "sddel: exit 0" || bad "sddel: exit $rc"

echo "== delete 从 stdin 读清单"
mk_sess cccc3333-3333-3333-3333-333333333333 "临时会话"
out=$(printf 'cccc3333-3333-3333-3333-333333333333.jsonl\n' | rund --delete -)
assert_line "sdinuse: 刚写过的拒删" "$out" '^refused +cccc3333.*可能正在使用'
[ -e "$SESS/cccc3333-3333-3333-3333-333333333333.jsonl" ] && ok "sdinuse: 文件还在" || bad "sdinuse: 正在用的被删了"
touch -d '2 hours ago' "$SESS/cccc3333-3333-3333-3333-333333333333.jsonl"
out=$(printf 'cccc3333-3333-3333-3333-333333333333.jsonl\n' | rund --delete -)
assert_line "sdstdin: deleted" "$out" '^deleted +cccc3333'
[ ! -e "$SESS/cccc3333-3333-3333-3333-333333333333.jsonl" ] && ok "sdstdin: 已移走" || bad "sdstdin: 还在"

echo "== delete 安全校验"
printf 'memory/MEMORY.md\n../outside.jsonl\n/etc/passwd\n' > "$T/sbad.txt"
out=$(rund --delete "$T/sbad.txt")
[ -e "$SESS/memory/MEMORY.md" ] && ok "sdsafe: 拒删 memory/" || bad "sdsafe: 删了 memory"
assert_line "sdsafe: 越界记 refused" "$out" '^refused +\.\./outside\.jsonl'
assert_line "sdsafe: 绝对路径记 refused" "$out" '^refused +/etc/passwd'

echo "== delete 回收站不在同步范围内"
[ -z "$(find "$SESS" -name trash 2>/dev/null)" ] && ok "sdtrash: 回收站不在 session 目录里" || bad "sdtrash: 回收站会被同步"

# ---------- 跨机删除：--sessions / --purge（FAKE_HOSTS：$FH/<别名>/{projects,logs} 当作那台） ----------
echo "== purge fixture（dev15 本机，dev16 / dev13 假机器，dev14 连不上）"
PU="$T/pu"; U="$PU/home/wuan"; WSP="$U/workspace"; LP="$PU/local-projects"; FH="$PU/fake"
mkdir -p "$WSP/logs" "$FH/dev16/projects" "$FH/dev13/projects"
printf 'dev15 10.0.0.15\ndev16 10.0.0.16\ndev13 10.0.0.13\ndev14 10.0.0.14\n' > "$PU/hosts"
mg() { printf '%s' "$1" | sed 's/[^A-Za-z0-9]/-/g'; }
WN=$(mg "$WSP"); FN=$(mg "$U/workspace/fms-server"); ON=$(mg "$PU/home/other/workspace"); EN=$(mg "$PU/home/wuan-evil/x")
mk() {  # mk <projects 根> <目录名> <uuid> <天前> <cwd> <首条消息>
  mkdir -p "$1/$2/$3/subagents"; echo side > "$1/$2/$3/subagents/a.jsonl"
  printf '{"type":"user","cwd":"%s","message":{"role":"user","content":"%s"}}\n' "$5" "$6" > "$1/$2/$3.jsonl"
  touch -d "$4 days ago" "$1/$2/$3.jsonl"
}
O1=11111111-aaaa-aaaa-aaaa-000000000001; O2=22222222-aaaa-aaaa-aaaa-000000000002; MID=33333333-aaaa-aaaa-aaaa-000000000003
FO=44444444-aaaa-aaaa-aaaa-000000000004; OT=55555555-aaaa-aaaa-aaaa-000000000005; EV=66666666-aaaa-aaaa-aaaa-000000000006
RC=77777777-aaaa-aaaa-aaaa-000000000007
mk "$LP" "$WN" "$O1" 100 "$WSP" "很老的会话"               ; mk "$FH/dev16/projects" "$WN" "$O1" 100 "$WSP" "很老的会话"
mk "$LP" "$WN" "$O2" 100 "$WSP" "本机老但 dev13 上刚续过"  ; mk "$FH/dev13/projects" "$WN" "$O2" 1 "$WSP" "本机老但 dev13 上刚续过"
mk "$LP" "$WN" "$MID" 40 "$WSP" "四十天前"                 ; mk "$FH/dev13/projects" "$WN" "$MID" 40 "$WSP" "四十天前"
mk "$LP" "$FN" "$FO" 200 "$U/workspace/fms-server" "fms-server 目录里的老会话"
mk "$LP" "$ON" "$OT" 300 "$PU/home/other/workspace" "别人的会话"
mk "$LP" "$EN" "$EV" 300 "$PU/home/wuan-evil/x" "目录名撞前缀的别人"
mk "$LP" "$WN" "$RC" 0 "$WSP" "正在用的会话"
mkdir -p "$LP/$WN/memory"; echo "# 索引" > "$LP/$WN/memory/MEMORY.md"; touch -d '400 days ago' "$LP/$WN/memory/MEMORY.md"
runpu() { SYNC_SESSIONS_WS="$WSP" SYNC_SESSIONS_PROJROOT="$LP" SYNC_SESSIONS_HOSTS="$PU/hosts" SYNC_SESSIONS_SELF=dev15 \
          SYNC_SESSIONS_FAKE_HOSTS="$FH" "$SCRIPT" "$@" 2>&1; }

echo "== --sessions（并集）"
out=$(runpu --sessions); rc=$?
assert_line "sess: dev14 连不上"      "$out" '^host +dev14 +unreachable'
assert_line "sess: dev16 ok"          "$out" '^host +dev16 +ok，1 个会话'
assert_line "sess: O1 在两台"         "$out" "^session .* workspace +$O1 +dev15,dev16|^session .* workspace +$O1 +dev16,dev15"
assert_line "sess: fms-server 目录也算" "$out" "^session .* workspace-fms-server +$FO "
assert_line "sess: 带摘要"            "$out" "$O1 .*很老的会话"
printf '%s\n' "$out" | grep -q "$OT" && bad "sess: 列了别人的会话" || ok "sess: 不列别人的会话"
printf '%s\n' "$out" | grep -q "$EV" && bad "sess: 列了目录名撞前缀的别人" || ok "sess: 目录名撞前缀但 cwd 不对的不列"
printf '%s\n' "$out" | grep -q 'MEMORY' && bad "sess: 列了 memory" || ok "sess: 不列 memory/"
assert_line "sess: 汇总"              "$out" '^----- .* 会话=5 .* 连上=3 未连上=1（dev14）'

echo "== --purge older 3m（预览）"
out=$(runpu --purge older 3m); rc=$?
assert_line "p3m: O1 入选"            "$out" "^cand .* $O1 "
assert_line "p3m: fms-server 老会话入选" "$out" "^cand .* $FO "
printf '%s\n' "$out" | grep -q "^cand .* $O2 " && bad "p3m: 别处刚续过的也入选了" || ok "p3m: 按各台最新改动算，别处刚续过的不删"
printf '%s\n' "$out" | grep -q "^cand .* $MID " && bad "p3m: 40 天的入选了" || ok "p3m: 40 天的不入选"
assert_line "p3m: 预览摘要"           "$out" '^----- 预览 \| 会话=2 .*加 --yes 执行'
[ -e "$LP/$WN/$O1.jsonl" ] && [ -e "$FH/dev16/projects/$WN/$O1.jsonl" ] && ok "p3m: 预览不删" || bad "p3m: 预览就删了"

echo "== --purge older 3m --yes"
out=$(runpu --purge older 3m --yes); rc=$?
[ ! -e "$LP/$WN/$O1.jsonl" ] && [ ! -e "$LP/$WN/$O1" ]           && ok "p3my: 本机删了（连同子目录）"   || bad "p3my: 本机 O1 还在"
[ ! -e "$FH/dev16/projects/$WN/$O1.jsonl" ]                       && ok "p3my: dev16 也删了"            || bad "p3my: dev16 的 O1 还在"
[ ! -e "$LP/$FN/$FO.jsonl" ]                                       && ok "p3my: 非 workspace 目录也删了"  || bad "p3my: fms-server 的老会话还在"
[ -e "$LP/$WN/$O2.jsonl" ] && [ -e "$LP/$WN/$MID.jsonl" ]         && ok "p3my: 不该删的都在"            || bad "p3my: 误删"
[ -e "$LP/$ON/$OT.jsonl" ] && [ -e "$LP/$EN/$EV.jsonl" ]          && ok "p3my: 别人的会话没碰"          || bad "p3my: 删了别人的会话"
[ -e "$LP/$WN/memory/MEMORY.md" ]                                  && ok "p3my: memory 没碰"             || bad "p3my: memory 没了"
[ -n "$(find "$WSP/logs/trash" -name "$O1.jsonl")" ]               && ok "p3my: 本机进了回收站"          || bad "p3my: 本机回收站里没有"
[ -n "$(find "$FH/dev16/logs/trash" -name "$O1.jsonl")" ]          && ok "p3my: dev16 进了它自己的回收站" || bad "p3my: dev16 回收站里没有"
grep -qx "$O1.jsonl" "$LP/$WN/.tombstones/"*.txt 2>/dev/null       && ok "p3my: 本机写了删除记录"        || bad "p3my: 本机没有删除记录"
grep -qx "$O1.jsonl" "$FH/dev16/projects/$WN/.tombstones/"*.txt 2>/dev/null && ok "p3my: dev16 也写了删除记录" || bad "p3my: dev16 没有删除记录"
grep -q "$FO" "$LP/$WN/.tombstones/"*.txt && bad "p3my: 不同步的目录也记了删除记录" || ok "p3my: 删除记录只记 workspace 目录"
assert_line "p3my: dev14 待补删"      "$out" '^pending +dev14 +没连上'
assert_line "p3my: 本机执行结果"      "$out" '^exec +dev15 +deleted=2 not-found=0 refused=0 failed=0'
[ "$rc" -eq 1 ] && ok "p3my: 有机器没连上 exit 1" || bad "p3my: exit $rc"

echo "== --purge list（前缀 / 完整 UUID / 各种拒绝）"
printf '%s\n' "33333333" "$RC" "zzzz" "$OT" "../x.jsonl" "# 注释行" > "$PU/list.txt"
out=$(runpu --purge list "$PU/list.txt"); rc=$?
assert_line "plist: 前缀命中"         "$out" "^cand .* $MID "
assert_line "plist: 正在用的拒删"     "$out" "^refused +$RC +in-use"
assert_line "plist: 找不到"           "$out" '^refused +zzzz +not-found'
assert_line "plist: 别人的会话=找不到" "$out" "^refused +$OT +not-found"
assert_line "plist: 越界拒绝"         "$out" '^refused +\.\./x\.jsonl +bad-name'
assert_line "plist: 预览摘要"         "$out" '^----- 预览 \| 会话=1 .* 拒绝=4 '
out=$(printf '%s\n' "$RC" "33333333" | runpu --purge list -)
assert_line "plist-stdin: 清单从 stdin 读也不会被 ssh 吞掉" "$out" "^refused +$RC +in-use"
assert_line "plist-stdin: 前缀命中" "$out" "^cand .* $MID "
out=$(printf '%s\n' "33333333" | runpu --purge list - --yes)
[ ! -e "$LP/$WN/$MID.jsonl" ] && [ ! -e "$FH/dev13/projects/$WN/$MID.jsonl" ] && ok "plist: 两台都删了" || bad "plist: MID 还在"
[ -e "$LP/$WN/$RC.jsonl" ] && ok "plist: 正在用的还在" || bad "plist: 正在用的被删了"

echo "== 删除记录：离线机器回来后不再拉回、本机残留补删"
mkdir -p "$PU/rsrc/dev14"
cp -p "$FH/dev13/projects/$WN/$O2.jsonl" "$PU/rsrc/dev14/"                                  # 正常会话：该拉
printf '{"type":"user","cwd":"%s"}\n' "$WSP" > "$PU/rsrc/dev14/$O1.jsonl"; touch -d '100 days ago' "$PU/rsrc/dev14/$O1.jsonl"   # 已删的：不该拉回
mkdir -p "$PU/rsrc/dev14/$O1"; echo x > "$PU/rsrc/dev14/$O1/side.jsonl"
cp -p "$PU/rsrc/dev14/$O1.jsonl" "$LP/$WN/$MID.jsonl"; touch -d '40 days ago' "$LP/$WN/$MID.jsonl"   # 本机残留（比如当时没连上）
printf 'dev15 10.0.0.15\ndev14 10.0.0.14\n' > "$PU/hosts2"
out=$(SYNC_SESSIONS_WS="$WSP" SYNC_SESSIONS_PROJROOT="$LP" SYNC_SESSIONS_HOSTS="$PU/hosts2" SYNC_SESSIONS_SELF=dev15 \
      SYNC_SESSIONS_FAKE_REMOTE="$PU/rsrc" "$SCRIPT" 2>&1)
[ ! -e "$LP/$WN/$O1.jsonl" ] && [ ! -e "$LP/$WN/$O1" ] && ok "tomb: 已删的没被拉回来" || bad "tomb: O1 被拉回来了"
[ ! -e "$LP/$WN/$MID.jsonl" ] && ok "tomb: 本机残留按删除记录补删" || bad "tomb: MID 残留还在"
assert_line "tomb: 结果里有补删行" "$out" '^purged +local +按删除记录移进回收站 1 个会话'
[ -e "$LP/$WN/$RC.jsonl" ] && ok "tomb: 没记录的会话不受影响" || bad "tomb: 误删"

echo "== 空删除：会话只在部分机器上有"
printf 'dev15 10.0.0.15\ndev16 10.0.0.16\ndev13 10.0.0.13\n' > "$PU/hosts3"      # 这次三台都连得上
ON13=88888888-aaaa-aaaa-aaaa-000000000008
mk "$FH/dev13/projects" "$WN" "$ON13" 10 "$WSP" "只在 dev13 上有"
out=$(printf '%s\n' "$ON13" | SYNC_SESSIONS_WS="$WSP" SYNC_SESSIONS_PROJROOT="$LP" SYNC_SESSIONS_HOSTS="$PU/hosts3" SYNC_SESSIONS_SELF=dev15 \
      SYNC_SESSIONS_FAKE_HOSTS="$FH" "$SCRIPT" --purge list - --yes 2>&1); rc=$?
assert_line "empty: dev13 真删"        "$out" '^exec +dev13 +deleted=1 not-found=0 refused=0 failed=0（这台有 1 个）'
assert_line "empty: dev15 空删除"      "$out" '^exec +dev15 +deleted=0 not-found=1 refused=0 failed=0（这台有 0 个，另 1 个它本来就没有（空删除，正常））'
assert_line "empty: dev16 空删除"      "$out" '^exec +dev16 +deleted=0 not-found=1 '
assert_line "empty: 不算出错"          "$out" '^----- 已执行 \| .* 出错=0 未连上=0 '
FO2=44444444-bbbb-bbbb-bbbb-000000000009
mk "$LP" "$FN" "$FO2" 10 "$U/workspace/fms-server" "只在本机 fms-server 目录"      # dev16 / dev13 连这个目录都没有
out=$(printf '%s\n' "$FO2" | SYNC_SESSIONS_WS="$WSP" SYNC_SESSIONS_PROJROOT="$LP" SYNC_SESSIONS_HOSTS="$PU/hosts3" SYNC_SESSIONS_SELF=dev15 \
      SYNC_SESSIONS_FAKE_HOSTS="$FH" "$SCRIPT" --purge list - --yes 2>&1)
assert_line "empty-dir: 那台没有这个目录也算空删除" "$out" '^exec +dev13 +deleted=0 not-found=1 refused=0 failed=0'
printf '%s\n' "$out" | grep -q '不是当前用户的会话目录' && bad "empty-dir: 被当成拒绝了" || ok "empty-dir: 不报拒绝"
[ ! -e "$LP/$FN/$FO2.jsonl" ] && ok "empty-dir: 本机那份删了" || bad "empty-dir: 本机那份还在"
[ ! -e "$FH/dev13/projects/$WN/$ON13.jsonl" ] && ok "empty: dev13 上的确删了" || bad "empty: dev13 还在"
grep -qx "$ON13.jsonl" "$LP/$WN/.tombstones/"*.txt && ok "empty: 本机没有也记了删除记录（以后不会从别处拉回）" || bad "empty: 本机没记删除记录"
[ "$rc" -eq 0 ] && ok "empty: 全部连上且没出错 exit 0" || bad "empty: exit $rc"

echo "== --purge range（时间段批量勾选）"
R1=99999999-aaaa-aaaa-aaaa-000000000001; R2=99999999-aaaa-aaaa-aaaa-000000000002; R3=99999999-aaaa-aaaa-aaaa-000000000003
mk "$LP" "$WN" "$R1" 5 "$WSP" "五天前"; mk "$LP" "$WN" "$R2" 12 "$WSP" "十二天前"; mk "$LP" "$WN" "$R3" 20 "$WSP" "二十天前"
runr() { SYNC_SESSIONS_WS="$WSP" SYNC_SESSIONS_PROJROOT="$LP" SYNC_SESSIONS_HOSTS="$PU/hosts3" SYNC_SESSIONS_SELF=dev15 \
         SYNC_SESSIONS_FAKE_HOSTS="$FH" "$SCRIPT" "$@" 2>&1; }
out=$(runr --purge range 15d 7d)
assert_line "range 相对: R2 入选" "$out" "^cand .* $R2 "
printf '%s\n' "$out" | grep -Eq "^cand .* ($R1|$R3) " && bad "range 相对: 选多了" || ok "range 相对: 只选时间段内的"
assert_line "range 相对: 条件行" "$out" '^条件：所有机器上最后一次改动落在 .* ~ .* 之间'
out=$(runr --purge range "$(date -d '25 days ago' +%F)" "$(date -d '10 days ago' +%F)")
assert_line "range 日期: R2" "$out" "^cand .* $R2 "
assert_line "range 日期: R3" "$out" "^cand .* $R3 "
printf '%s\n' "$out" | grep -q "^cand .* $R1 " && bad "range 日期: 选了 R1" || ok "range 日期: 5 天前的不在段内"
out=$(runr --purge range 7d 15d)
assert_line "range 写反: 自动对调" "$out" "^cand .* $R2 "
out=$(runr --purge range 2d now)
assert_line "range 到现在: 正在用的拒删" "$out" "^refused +$RC +in-use"
out=$(runr --purge range 2d)
[ $? -eq 2 ] || printf '%s\n' "$out" | grep -q '用法' && ok "range: 缺止点报用法" || bad "range: 缺止点没报错"
out=$(runr --purge range 15d 7d --yes)
[ ! -e "$LP/$WN/$R2.jsonl" ] && [ -e "$LP/$WN/$R1.jsonl" ] && [ -e "$LP/$WN/$R3.jsonl" ] && ok "range --yes: 只删了段内的" || bad "range --yes: 删错了"

echo "== 日志 7 天清理"
touch -d '8 days ago' "$WS/logs/sync-sessions-2000-01-01.log" "$WS/logs/cron-2000-01-01.log"
touch -d '3 days ago' "$WS/logs/sync-sessions-2000-01-05.log"
run >/dev/null
[ ! -e "$WS/logs/sync-sessions-2000-01-01.log" ] && [ ! -e "$WS/logs/cron-2000-01-01.log" ] \
                                              && ok "prune: 超过 7 天的日志已删" || bad "prune: 老日志还在"
[ -e "$WS/logs/sync-sessions-2000-01-05.log" ] && ok "prune: 7 天内的日志保留"   || bad "prune: 误删新日志"

echo "== --cron（logs/ 被整个删掉也能跑）"
rm -rf "$WS/logs"
out=$(run --cron); rc=$?
[ -z "$out" ]                            && ok "cron: stdout 为空"           || bad "cron: stdout 有输出" "$out"
[ -e "$WS/logs/last-sync-sessions.txt" ] && ok "cron: 自己建了 logs/ 并同步" || bad "cron: 没跑起来"
grep -q '^----- ' "$WS/logs/cron-$(date +%F).log" 2>/dev/null && ok "cron: 输出进了 cron-<日期>.log" || bad "cron: cron 日志里没有摘要"

echo "== 结果: pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
