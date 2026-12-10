#!/usr/bin/env bash
# ssh-mesh.sh — 让 hosts.conf 里的机器 SSH 两两免密（同一账号，各自 ~/.ssh/id_ed25519）。
# 用法: ssh-mesh.sh check   只检查：每台密钥是否存在、两两能否免密登录，打印矩阵。不写任何东西。
#       ssh-mesh.sh apply   补齐：缺密钥的生成、authorized_keys 互加、~/.ssh/config 加别名，然后再 check。
# 在表里任意一台上运行，也可以在【不在表里的操作机】（比如你的 Mac）上运行——只要它能 ssh 到表里每台机器。
# 加一台新机器 = 在任一成员机上往 hosts.conf 追加一行，然后在能够着新机器的地方跑一次 apply。
# 够不着的机器不会中断流程，会打印需要人工在那台执行的一条命令。幂等，可反复跑。
# 环境变量: SSH_MESH_CONF 机器表路径  SSH_MESH_USER 账号（默认 portman）  SSH_MESH_KEY 指定私钥
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CONF=${SSH_MESH_CONF:-$HERE/hosts.conf}
USER_NAME=${SSH_MESH_USER:-portman}
KEY=${SSH_MESH_KEY:-$HOME/.ssh/id_ed25519}
MODE=${1:-check}
case "$MODE" in check|apply) ;; -h|--help) sed -n '2,9p' "$0"; exit 0 ;; *) echo "用法: $0 [check|apply]" >&2; exit 2 ;; esac
[ -r "$CONF" ] || { echo "找不到机器表 $CONF" >&2; exit 2; }

# ---------- 读机器表 ----------
# 用位置数组而不是 declare -A：macOS 自带的 bash 3.2 没有关联数组，这样脚本在 Mac 上也能跑。
NAMES=(); IPS=()
while read -r n ip _; do
  case "$n" in ''|'#'*) continue ;; esac
  NAMES+=("$n"); IPS+=("$ip")
done < "$CONF"
[ "${#NAMES[@]}" -ge 2 ] || { echo "机器表至少要两台" >&2; exit 2; }
idx_of() { local n="$1" i; for i in $(seq 0 $(( ${#NAMES[@]} - 1 ))); do [ "${NAMES[$i]}" = "$n" ] && { echo "$i"; return 0; }; done; return 1; }
ip_of()  { local i; i=$(idx_of "$1") || return 1; printf '%s' "${IPS[$i]}"; }

# ---------- 我是谁 ----------
# 本机 IP 在表里 = 成员机模式（自己那台走本地执行）；不在表里（含 Mac 上取不到 IP）= 外部操作机模式，全部走 ssh。
myips=$( { hostname -I 2>/dev/null || ip -4 -o addr show 2>/dev/null | awk '{print $4}' | cut -d/ -f1; } || true)
ME=""
for i in $(seq 0 $(( ${#NAMES[@]} - 1 ))); do case " $myips " in *" ${IPS[$i]} "*) ME=${NAMES[$i]} ;; esac; done
if [ -n "$ME" ]; then
  echo "本机 = ${ME}（$(ip_of "$ME")），模式 = ${MODE}，机器表 = ${NAMES[*]}"
else
  echo "本机不在机器表里，以【外部操作机】身份运行：所有机器都走 ssh。模式 = ${MODE}，机器表 = ${NAMES[*]}"
fi

SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=accept-new)
# 成员机之间按约定固定用 id_ed25519；操作机用 ssh 默认身份 / agent（除非 SSH_MESH_KEY 显式指定）
if [ -n "$ME" ] || [ -n "${SSH_MESH_KEY:-}" ]; then SSH_OPTS+=(-o IdentitiesOnly=yes -i "$KEY"); fi
# rx <名字> <命令串>：在那台上执行（自己就本地执行）。一律关掉 stdin，免得 ssh 把调用方的输入吃掉。
rx() { local n="$1"; shift; if [ "$n" = "$ME" ]; then bash -c "$*" </dev/null; else ssh "${SSH_OPTS[@]}" "$USER_NAME@$(ip_of "$n")" "$*" </dev/null; fi; }
# rx_script <名字> <脚本文本> [参数...]：把脚本喂给那台的 bash -s，参数只传 base64 这类无空格字符串
rx_script() { local n="$1" s="$2"; shift 2; if [ "$n" = "$ME" ]; then bash -s -- "$@" <<<"$s"; else ssh "${SSH_OPTS[@]}" "$USER_NAME@$(ip_of "$n")" bash -s -- "$@" <<<"$s"; fi; }
# b64 <文本>：单行 base64。macOS 的 base64 没有 GNU 的 -w0，用 tr 去掉换行。
b64() { printf '%s' "$1" | base64 | tr -d '\n'; }

# ---------- 1. 可达性 + 公钥收集（apply 时顺便生成缺的密钥） ----------
REACH=(); PUB=()
for i in $(seq 0 $(( ${#NAMES[@]} - 1 ))); do REACH+=("no"); PUB+=(""); done
echo; echo "== 1. 可达性与密钥"
for i in $(seq 0 $(( ${#NAMES[@]} - 1 ))); do
  n=${NAMES[$i]}
  if rx "$n" true >/dev/null 2>&1; then REACH[$i]=yes; else echo "  $n: 够不着（公钥未授权或网络不通）"; continue; fi
  pub=$(rx "$n" 'cat ~/.ssh/id_ed25519.pub 2>/dev/null' || true)
  if [ -z "$pub" ] && [ "$MODE" = apply ]; then
    rx "$n" "ssh-keygen -q -t ed25519 -N '' -C $USER_NAME@\$(hostname) -f ~/.ssh/id_ed25519 </dev/null" && echo "  $n: 生成了新密钥"
    pub=$(rx "$n" 'cat ~/.ssh/id_ed25519.pub 2>/dev/null' || true)
  fi
  PUB[$i]=$pub
  if [ -n "$pub" ]; then echo "  $n: 可达，公钥 ${pub##* }"; else echo "  $n: 可达，但没有 ~/.ssh/id_ed25519（apply 会生成）"; fi
done

# ---------- 2. apply：authorized_keys 互加 + config 别名 ----------
read -r -d '' ADDKEYS <<'EOS' || true
b64="$1"; mkdir -p ~/.ssh; chmod 700 ~/.ssh; touch ~/.ssh/authorized_keys; chmod 600 ~/.ssh/authorized_keys
echo "$b64" | base64 -d | while IFS= read -r line; do
  [ -z "$line" ] && continue
  kp=$(printf '%s' "$line" | awk '{print $2}')
  if grep -qF "$kp" ~/.ssh/authorized_keys; then echo "    已有 ${line##* }"; else printf '%s\n' "$line" >> ~/.ssh/authorized_keys; echo "    加入 ${line##* }"; fi
done
EOS
read -r -d '' ADDALIAS <<'EOS' || true
b64="$1"; user="$2"; mkdir -p ~/.ssh; chmod 700 ~/.ssh; touch ~/.ssh/config; chmod 600 ~/.ssh/config
echo "$b64" | base64 -d | while read -r name ip; do
  [ -z "$name" ] && continue
  if grep -qE "^Host $name\$" ~/.ssh/config; then echo "    别名已有 $name"; else
    printf '\nHost %s\n    HostName %s\n    User %s\n    IdentityFile ~/.ssh/id_ed25519\n    IdentitiesOnly yes\n    StrictHostKeyChecking accept-new\n    ConnectTimeout 10\n' "$name" "$ip" "$user" >> ~/.ssh/config
    echo "    加别名 $name -> $ip"
  fi
done
EOS
if [ "$MODE" = apply ]; then
  echo; echo "== 2. 名单与别名"
  for i in $(seq 0 $(( ${#NAMES[@]} - 1 ))); do
    [ "${REACH[$i]}" = yes ] || continue
    h=${NAMES[$i]}; keys=""; aliases=""
    for j in $(seq 0 $(( ${#NAMES[@]} - 1 ))); do
      [ "$j" = "$i" ] && continue
      [ -n "${PUB[$j]}" ] && keys="$keys${PUB[$j]}"$'\n'
      aliases="$aliases${NAMES[$j]} ${IPS[$j]}"$'\n'
    done
    echo "  $h:"
    rx_script "$h" "$ADDKEYS" "$(b64 "$keys")"
    rx_script "$h" "$ADDALIAS" "$(b64 "$aliases")" "$USER_NAME"
  done
fi

# ---------- 3. 免密矩阵 ----------
echo; echo "== 3. 免密矩阵（行 = 从哪台，列 = 到哪台）"
printf '  %-8s' from; for b in "${NAMES[@]}"; do printf '%-8s' "$b"; done; echo
bad=0
for i in $(seq 0 $(( ${#NAMES[@]} - 1 ))); do
  a=${NAMES[$i]}
  printf '  %-8s' "$a"
  for j in $(seq 0 $(( ${#NAMES[@]} - 1 ))); do
    b=${NAMES[$j]}
    if [ "$i" = "$j" ]; then printf '%-8s' -; continue; fi
    if [ "${REACH[$i]}" != yes ]; then printf '%-8s' '?'; bad=$((bad+1)); continue; fi
    got=$(rx "$a" "ssh -o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=accept-new $USER_NAME@${IPS[$j]} hostname" 2>/dev/null || true)
    if [ -n "$got" ]; then printf '%-8s' ok; else printf '%-8s' FAIL; bad=$((bad+1)); fi
  done
  echo
done

# ---------- 4. 够不着的机器：给人工命令 ----------
# 这台机器上没有任何成员的公钥，所以只能人工授权一次：把「执行者自己的公钥」贴进它的 authorized_keys。
if [ -r "$KEY.pub" ]; then MYPUB=$(cat "$KEY.pub"); else MYPUB=""; fi
[ -n "$ME" ] && WHO="$ME" || WHO="你这台操作机"
for i in $(seq 0 $(( ${#NAMES[@]} - 1 ))); do
  [ "${REACH[$i]}" = no ] || continue
  n=${NAMES[$i]}
  echo; echo "== $n 够不着。请在 $n 上（或任何能登上它的地方）执行下面这条，把 $WHO 的公钥授权进去，然后重跑 $0 apply："
  if [ -n "$MYPUB" ]; then
    echo "  ssh $USER_NAME@${IPS[$i]} \"mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '$MYPUB' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys\""
  else
    echo "  ssh $USER_NAME@${IPS[$i]} \"mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '<把这里换成你这台操作机的公钥，通常是 ~/.ssh/id_*.pub>' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys\""
    echo "  （没找到 $KEY.pub；用 SSH_MESH_KEY=<私钥路径> 指定，或手工把自己的公钥填进上面那条命令）"
  fi
done
echo
if [ "$bad" -eq 0 ]; then echo "结论：${#NAMES[@]} 台两两免密全部 OK"; exit 0; else echo "结论：还有 $bad 个方向不通（见矩阵中的 FAIL / ?）"; exit 1; fi
