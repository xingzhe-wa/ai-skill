#!/usr/bin/env bash
# add-host.sh — 往 sync-repos 的互通网里加一台新机器（两两免密 + 登记机器表）。
# 用法: add-host.sh <别名> <IP> [种子机IP]
#   例: add-host.sh dev14 192.168.50.14
# 在【能 ssh 到新机器的地方】跑；全新机器往往只有你 Mac 的公钥，所以通常在 Mac 上跑。
# 做的事: 探测新机 → 从种子机取最新 ssh-mesh.sh + hosts.conf → 在临时副本上加行跑 apply →
#         矩阵全通才把这行写回种子机的权威 hosts.conf。任何一步失败都不碰权威表。幂等，可反复跑。
# 环境变量: ADD_HOST_USER 账号（默认 portman）
set -u

SEED_DEFAULT=192.168.50.13
REMOTE_DIR='~/users/wuan/workspace/.claude/skills/sync-repos'
USER_NAME=${ADD_HOST_USER:-portman}
SSH_OPTS="-o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=accept-new"

die() { echo "✗ $*" >&2; exit 1; }

case "${1:-}" in ''|-h|--help) sed -n '2,8p' "$0"; exit 0 ;; esac
NAME=$1; IP=${2:-}; SEED=${3:-$SEED_DEFAULT}
[ -n "$IP" ] || die "用法: $0 <别名> <IP> [种子机IP]"
echo "$NAME" | grep -qE '^[A-Za-z][A-Za-z0-9_-]*$' || die "别名 ${NAME} 不合法：只能字母数字和 - _，且字母开头"
echo "$IP"   | grep -qE '^([0-9]{1,3}\.){3}[0-9]{1,3}$' || die "IP ${IP} 不合法"
for o in $(echo "$IP" | tr '.' ' '); do [ "$o" -le 255 ] || die "IP ${IP} 不合法：段位 ${o} 超过 255"; done

# 种子机可能就是本机（在成员机上跑时）——自己 ssh 自己通常不通，直接读本地文件
MYIPS=$( { hostname -I 2>/dev/null || ip -4 -o addr show 2>/dev/null | awk '{print $4}' | cut -d/ -f1; } || true)
SEED_IS_LOCAL=0
case " ${MYIPS} " in *" ${SEED} "*) SEED_IS_LOCAL=1 ;; esac
LOCAL_DIR=$(eval echo "$REMOTE_DIR")

echo "== 1/5 探测新机 ${NAME}（${IP}）"
if ! ssh $SSH_OPTS "${USER_NAME}@${IP}" true 2>/dev/null; then
  echo "✗ 登不上 ${USER_NAME}@${IP}。先把你这台的公钥授权进去，再重跑本脚本：" >&2
  MYPUB=""
  for k in "$HOME/.ssh/id_ed25519.pub" "$HOME/.ssh/id_rsa.pub" "$HOME/.ssh/id_ecdsa.pub"; do
    [ -r "$k" ] && { MYPUB=$(cat "$k"); break; }
  done
  [ -n "$MYPUB" ] || MYPUB="<你的公钥，通常在 ~/.ssh/id_*.pub>"
  echo "  在 ${IP} 上以 ${USER_NAME} 身份执行：" >&2
  echo "    mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '${MYPUB}' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys" >&2
  exit 1
fi
echo "  可达：$(ssh $SSH_OPTS "${USER_NAME}@${IP}" 'hostname' 2>/dev/null)"

echo "== 2/5 从种子机 ${SEED} 取最新 ssh-mesh.sh + hosts.conf"
TMP=$(mktemp -d) || die "建不了临时目录"
trap 'rm -rf "$TMP"' EXIT
if [ "$SEED_IS_LOCAL" = 1 ]; then
  echo "  种子机就是本机，直接读 ${LOCAL_DIR}"
  cp "$LOCAL_DIR/ssh-mesh.sh" "$LOCAL_DIR/hosts.conf" "$TMP/" 2>/dev/null
else
  ssh $SSH_OPTS "${USER_NAME}@${SEED}" "cd ${REMOTE_DIR} && tar cf - ssh-mesh.sh hosts.conf" 2>/dev/null | tar xf - -C "$TMP" 2>/dev/null
fi
[ -r "$TMP/ssh-mesh.sh" ] && [ -r "$TMP/hosts.conf" ] \
  || die "取不到种子机上的脚本。先确认 ssh ${USER_NAME}@${SEED} 能通，且 ${REMOTE_DIR} 存在"
echo "  取到 $(grep -cvE '^[[:space:]]*(#|$)' "$TMP/hosts.conf") 台已有机器"

echo "== 3/5 在临时副本上登记 ${NAME}"
if grep -qE "^${NAME}[[:space:]]" "$TMP/hosts.conf"; then
  echo "  机器表里已有 ${NAME}，跳过登记，只重跑一次 apply"
else
  printf '%s  %s\n' "$NAME" "$IP" >> "$TMP/hosts.conf"
  echo "  已写入临时副本（权威机器表还没动）"
fi

echo "== 4/5 打通两两免密"
SSH_MESH_CONF="$TMP/hosts.conf" bash "$TMP/ssh-mesh.sh" apply
rc=$?
[ "$rc" -eq 0 ] || die "互通没打全（见上面矩阵里的 FAIL / ?）。权威机器表未改动，修好后重跑本脚本即可。"

echo "== 5/5 写回权威机器表"
if [ "$SEED_IS_LOCAL" = 1 ]; then
  grep -qE "^${NAME}[[:space:]]" "$LOCAL_DIR/hosts.conf" || printf '%s  %s\n' "$NAME" "$IP" >> "$LOCAL_DIR/hosts.conf" \
    || die "写回失败。手工补一条： echo '${NAME}  ${IP}' >> ${LOCAL_DIR}/hosts.conf"
else
  ssh $SSH_OPTS "${USER_NAME}@${SEED}" \
    "grep -qE '^${NAME}[[:space:]]' ${REMOTE_DIR}/hosts.conf || printf '%s  %s\n' '${NAME}' '${IP}' >> ${REMOTE_DIR}/hosts.conf" \
    || die "写回失败。手工补一条： ssh ${USER_NAME}@${SEED} \"echo '${NAME}  ${IP}' >> ${REMOTE_DIR}/hosts.conf\""
fi

echo
echo "✓ ${NAME}（${IP}）已接入互通网，并登记进权威机器表。"
echo "  下次加机器：$0 <别名> <IP>"
echo "  说明：新机现在只进了互通网和机器表，上面还没有 workspace，各成员机同步时对它记 no-data，无副作用。"
