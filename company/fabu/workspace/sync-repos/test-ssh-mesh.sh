#!/usr/bin/env bash
# test-ssh-mesh.sh — ssh-mesh.sh 的离线冒烟测试。
# 覆盖：外部操作机模式（执行者不在机器表里）、取不到本机 IP、Mac 可移植性静态检查、成员机模式回归。
# 除「成员机模式回归」外都不真连机器（用 RFC 5737 的不可路由 IP）。
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
MESH="$HERE/ssh-mesh.sh"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
pass=0; fail=0
ok()   { printf '  \033[32mPASS\033[0m %s\n' "$1"; pass=$((pass+1)); }
no()   { printf '  \033[31mFAIL\033[0m %s\n' "$1"; [ -n "${2:-}" ] && printf '        %s\n' "$2"; fail=$((fail+1)); }

# 假机器表：两台不可路由的地址，本机 IP 一定不在里面
cat > "$TMP/fake.conf" <<'EOF'
# 测试用假机器表
faketest-a  192.0.2.10
faketest-b  192.0.2.11
EOF

echo "== T1 外部操作机模式：本机不在机器表里也要能跑"
out=$(SSH_MESH_CONF="$TMP/fake.conf" timeout 120 "$MESH" check 2>&1); rc=$?
if [ "$rc" -eq 2 ]; then no "T1 仍然以「本机不在表里」退出 2" "$(printf '%s' "$out" | tail -n1)"
elif ! printf '%s' "$out" | grep -q '操作机'; then no "T1 没有说明自己在以操作机身份运行" "$(printf '%s' "$out" | head -n1)"
elif ! printf '%s' "$out" | grep -q 'faketest-a'; then no "T1 矩阵里没有机器名"
else ok "T1 进入操作机模式并打出矩阵（退出码 ${rc}）"; fi

echo "== T2 取不到本机 IP（Mac 上没有 hostname -I / ip）也不能崩"
mkdir -p "$TMP/stub"
printf '#!/bin/sh\necho "hostname: illegal option -- I" >&2\nexit 1\n' > "$TMP/stub/hostname"
printf '#!/bin/sh\nexit 127\n' > "$TMP/stub/ip"
chmod +x "$TMP/stub/hostname" "$TMP/stub/ip"
out=$(PATH="$TMP/stub:$PATH" SSH_MESH_CONF="$TMP/fake.conf" timeout 120 "$MESH" check 2>&1); rc=$?
if [ "$rc" -eq 2 ]; then no "T2 取不到 IP 就退出了" "$(printf '%s' "$out" | tail -n1)"
elif printf '%s' "$out" | grep -qi 'unbound variable\|syntax error'; then no "T2 脚本报错" "$(printf '%s' "$out" | grep -i 'unbound\|syntax' | head -n1)"
else ok "T2 取不到本机 IP 时静默进操作机模式"; fi

echo "== T3 Mac 可移植性（macOS 自带 bash 3.2 + BSD 工具）"
# 只看代码，整行注释里提到这些名字不算（脚本里有解释「为什么不用 declare -A」的注释）
CODE="$TMP/mesh.code"; grep -v '^[[:space:]]*#' "$MESH" > "$CODE"
bad=""
grep -q 'declare -A'      "$CODE" && bad="$bad declare-A(bash4-only)"
grep -q 'base64 -w'       "$CODE" && bad="$bad base64-w(GNU-only)"
grep -qE '\bmapfile\b|\breadarray\b' "$CODE" && bad="$bad mapfile(bash4-only)"
grep -q 'wait -n'         "$CODE" && bad="$bad wait-n(bash4.3-only)"
grep -qE '\$\{[A-Za-z_][A-Za-z0-9_]*\^\^|\$\{[A-Za-z_][A-Za-z0-9_]*,,' "$CODE" && bad="$bad case-expansion(bash4-only)"
grep -q 'hostname -I' "$CODE" && ! grep -q '2>/dev/null' "$CODE" && bad="$bad hostname-I(无兜底)"
[ -z "$bad" ] && ok "T3 没有用 bash4 / GNU 专有特性" || no "T3 用了 Mac 上不存在的特性:$bad"

echo "== T6 bash 3.2 多字节陷阱：\$变量后面不能直接跟中文（要写 \${变量}）"
# macOS 自带 bash 3.2 会把全角标点的首字节算进变量名，报 "MODE?: unbound variable"
hits=$(python3 - "$MESH" <<'PY'
import re,sys
s=open(sys.argv[1],encoding='utf-8').read()
out=[l.strip()[:70] for l in s.split('\n')
     if not l.lstrip().startswith('#')
     and re.search(r'\$[A-Za-z_][A-Za-z0-9_]*[^\x00-\x7f]', l)]
print('\n'.join(out))
PY
)
[ -z "$hits" ] && ok "T6 没有「\$变量紧跟非 ASCII」的写法" || no "T6 有会在 bash 3.2 上炸的写法" "$hits"

echo "== T4 全不可达时给出人工授权提示，且不崩"
out=$(SSH_MESH_CONF="$TMP/fake.conf" timeout 180 "$MESH" apply 2>&1); rc=$?
if printf '%s' "$out" | grep -qi 'unbound variable\|syntax error\|command not found'; then
  no "T4 apply 在全不可达时报错" "$(printf '%s' "$out" | grep -i 'unbound\|syntax\|not found' | head -n1)"
elif ! printf '%s' "$out" | grep -q 'authorized_keys'; then no "T4 没有给出人工授权命令"
else ok "T4 apply 全不可达时给出人工授权提示（退出码 ${rc}）"; fi

echo "== T5 成员机模式回归（真连机器，需在成员机上跑）"
if [ -r "$HERE/hosts.conf" ] && (hostname -I 2>/dev/null || true) | grep -qE '192\.168\.50\.(13|15|16)'; then
  out=$(timeout 180 "$MESH" check 2>&1); rc=$?
  if [ "$rc" -ne 0 ]; then no "T5 成员机模式不再全通" "$(printf '%s' "$out" | tail -n1)"
  elif ! printf '%s' "$out" | grep -q '本机 = '; then no "T5 没有识别出本机是哪台"
  else ok "T5 成员机模式行为未变：$(printf '%s' "$out" | tail -n1)"; fi
else
  printf '  \033[33mSKIP\033[0m T5 不在成员机上，跳过\n'
fi

echo; echo "结果：$pass 通过 / $fail 失败"
[ "$fail" -eq 0 ]
