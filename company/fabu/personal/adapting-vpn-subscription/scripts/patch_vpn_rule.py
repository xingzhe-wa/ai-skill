#!/usr/bin/env python3
"""把公司内网兼容配置注入 Clash/Mihomo (FlClash) 订阅 yaml。

做四件事（全部幂等，已存在则跳过）：
1. dns.fake-ip-filter 增加 +.fabu.ai（必须是通配符写法；本机 Mihomo 对
   "DOMAIN-SUFFIX,xx,real-ip" 规则式条目不生效，2026-12-07 实测）
2. dns.nameserver-policy 增加 *.fabu.ai / *.*.fabu.ai / *.*.*.fabu.ai -> 192.168.3.200 / 192.168.10.200
3. rules 顶部插入  DOMAIN-SUFFIX,fabu.ai,DIRECT（必须在 MATCH 兜底之前）
4. tun.route-exclude-address 增加内网网段（192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12）：
   部分内网服务（ones.fabu.ai 等）经 TUN+DIRECT 出站会被静默断开，绕过 TUN 直连才通。

用法:
  patch_vpn_rule.py <订阅yaml路径> [--out 输出路径] [--no-backup]
不指定 --out 时原地修改并生成 <路径>.bak-<时间戳> 备份。
退出码: 0 成功, 2 文件不存在/格式不对, 3 注入失败。
"""
import argparse
import re
import shutil
import sys
import time
from pathlib import Path

DNS_SERVERS = ["192.168.3.200", "192.168.10.200"]
FAKE_IP_ENTRY = "+.fabu.ai"
FAKE_IP_LEGACY = "DOMAIN-SUFFIX,fabu.ai,real-ip"  # 旧写法，内核不生效，检测到即迁移
DIRECT_RULE = "DOMAIN-SUFFIX,fabu.ai,DIRECT"
POLICY_KEYS = ["*.fabu.ai", "*.*.fabu.ai", "*.*.*.fabu.ai"]
LAN_CIDRS = ["192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12"]


def top_level_keys(text):
    """返回 {key: (起始行idx, 结束行idx)}，仅识别无缩进的顶层键。"""
    keys = {}
    order = []
    for i, line in enumerate(text.splitlines()):
        m = re.match(r"^([A-Za-z][A-Za-z0-9_-]*):", line)
        if m:
            order.append(m.group(1))
            keys[m.group(1)] = [i, None]
    for j, k in enumerate(order):
        keys[k][1] = keys[order[j + 1]][0] if j + 1 < len(order) else None
    return keys


def indent_of(lines, start, end):
    """返回该 block 内首个列表项/映射项的缩进；无内容则默认 2 空格。"""
    for i in range(start + 1, end if end is not None else len(lines)):
        if lines[i].strip() and not lines[i].lstrip().startswith("#"):
            return len(lines[i]) - len(lines[i].lstrip())
    return 2


def patch(text):
    lines = text.splitlines()
    keys = top_level_keys(text)

    if "dns" not in keys:
        raise ValueError("找不到顶层 dns: 段，疑似不是 Clash/Mihomo 配置")

    changed = []

    # ---- 1) fake-ip-filter ----
    fif_start = None
    for i in range(keys["dns"][0], keys["dns"][1] or len(lines)):
        if re.match(r"^\s+fake-ip-filter:", lines[i]):
            fif_start = i
            break
    if fif_start is None:
        # dns 段末尾追加整个 fake-ip-filter 块
        insert_at = (keys["dns"][1] or len(lines))
        block = ["  fake-ip-filter:", f"    - {FAKE_IP_ENTRY}"]
        lines[insert_at:insert_at] = block
        changed.append("新增 fake-ip-filter 段")
    else:
        fif_end = fif_start + 1
        while fif_end < len(lines):
            l = lines[fif_end]
            if l.strip() and not l.startswith(" ") and ":" in l:
                break
            if re.match(r"^\s+[A-Za-z_][A-Za-z0-9_-]*\s*:", l):
                break
            fif_end += 1
        ind = indent_of(lines, fif_start, fif_end)
        entry = " " * ind + f"- {FAKE_IP_ENTRY}"
        body = lines[fif_start + 1:fif_end]
        has_new = any(FAKE_IP_ENTRY in l for l in body)
        has_legacy = any(FAKE_IP_LEGACY in l for l in body)
        if has_legacy and not has_new:
            # 旧规则式写法内核不生效，原位替换为通配符写法
            for i in range(fif_start + 1, fif_end):
                if FAKE_IP_LEGACY in lines[i]:
                    lines[i] = lines[i].replace(FAKE_IP_LEGACY, FAKE_IP_ENTRY)
                    break
            changed.append("fake-ip-filter 旧写法迁移为 +.fabu.ai 通配符")
        elif not has_new:
            lines[fif_start + 1:fif_start + 1] = [entry]
            changed.append("fake-ip-filter 注入 +.fabu.ai")

    # ---- 2) nameserver-policy ----
    nsp_start = None
    for i in range(keys["dns"][0], keys["dns"][1] or len(lines)):
        if re.match(r"^\s+nameserver-policy:", lines[i]):
            nsp_start = i
            break
    policy_items = "\n".join(
        f"    '{k}':\n      - {DNS_SERVERS[0]}\n      - {DNS_SERVERS[1]}" for k in POLICY_KEYS
    )
    if nsp_start is None:
        insert_at = (keys["dns"][1] or len(lines))
        lines[insert_at:insert_at] = ["  nameserver-policy:"] + [
            f"    '{k}':" for k in POLICY_KEYS
        ] + [f"      - {s}" for s in DNS_SERVERS]
        changed.append("新增 nameserver-policy 段")
    else:
        nsp_end = nsp_start + 1
        while nsp_end < len(lines):
            l = lines[nsp_end]
            if re.match(r"^\s{0,1}[A-Za-z_][A-Za-z0-9_-]*\s*:", l):
                break
            if re.match(r"^\s{2}[A-Za-z_][A-Za-z0-9_-]*\s*:", l):
                break
            nsp_end += 1
        body = "\n".join(lines[nsp_start + 1:nsp_end])
        missing = [k for k in POLICY_KEYS if f"'{k}':" not in body]
        if missing:
            block = []
            for k in missing:
                block += [f"    '{k}':", f"      - {DNS_SERVERS[0]}", f"      - {DNS_SERVERS[1]}"]
            lines[nsp_end:nsp_end] = block
            changed.append(f"nameserver-policy 补充 {','.join(missing)}")

    # ---- 3) rules 顶部插入 DIRECT ----
    # 注意：前面步骤可能插入了行，必须重新计算顶层键行号
    keys = top_level_keys("\n".join(lines))
    if "rules" not in keys:
        raise ValueError("找不到顶层 rules: 段")
    r_start = keys["rules"][0]
    rules_decl = lines[r_start]
    if not re.match(r"^rules:\s*$", rules_decl):
        raise ValueError(f"rules 段不是独立列表（'{rules_decl}'），不支持行内语法")
    r_end = keys["rules"][1] or len(lines)
    # 收集 rules 段内的规则项
    item_idx = [i for i in range(r_start + 1, r_end) if re.match(r"^\s*-\s", lines[i])]
    items = [lines[i].strip() for i in item_idx]
    rule_line = "- " + DIRECT_RULE

    # 移除任何位置的旧 fabu.ai DIRECT，统一放顶部
    kept = [s for s in items if DIRECT_RULE not in s]
    kept.insert(0, rule_line)
    if kept != items:
        if DIRECT_RULE in items:
            changed.append("移除 rules 中错位的 fabu.ai DIRECT 并移到顶部")
        else:
            changed.append("rules 顶部插入 fabu.ai DIRECT")

    # 回写：替换第一条规则位置开始的整段
    if item_idx:
        first, last = item_idx[0], item_idx[-1]
        lines[first:last + 1] = kept
    else:
        pos = r_end
        lines[pos:pos] = kept

    # ---- 4) tun.route-exclude-address：内网网段绕过 TUN ----
    keys = top_level_keys("\n".join(lines))
    rea_start = None
    if "tun" in keys:
        tun_end = keys["tun"][1] or len(lines)
        for i in range(keys["tun"][0] + 1, tun_end):
            if re.match(r"^\s+route-exclude-address:", lines[i]):
                rea_start = i
                break
        if rea_start is not None:
            rea_end = rea_start + 1
            while rea_end < len(lines):
                l = lines[rea_end]
                if l.strip() and (":" in l.lstrip().rstrip(":") and not re.match(r"^\s+-\s", l)):
                    break
                rea_end += 1
            body = "\n".join(lines[rea_start + 1:rea_end])
            missing = [c for c in LAN_CIDRS if c not in body]
            if missing:
                ind = indent_of(lines, rea_start, rea_end)
                block = [" " * ind + f"- {c}" for c in missing]
                lines[rea_end:rea_end] = block
                changed.append(f"tun.route-exclude-address 补充内网网段 {','.join(missing)}")
        else:
            tun_ind = len(lines[keys["tun"][0]]) - len(lines[keys["tun"][0]].lstrip())
            ind = tun_ind + 2
            block = [" " * ind + "route-exclude-address:"] + [" " * (ind + 2) + f"- {c}" for c in LAN_CIDRS]
            lines[tun_end:tun_end] = block
            changed.append("tun 段新增 route-exclude-address 内网网段")
    # 无 tun: 段时不主动创建整个 TUN 配置（避免改变代理形态），仅在已有 tun 段时补充

    return "\n".join(lines) + "\n", changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-backup", action="store_true")
    ap.add_argument("--check", action="store_true", help="只报告是否已兼容，不修改")
    args = ap.parse_args()

    path = Path(args.target).expanduser()
    if not path.is_file():
        print(f"[error] 文件不存在: {path}", file=sys.stderr)
        return 2

    text = path.read_text(encoding="utf-8")
    if "dns:" not in text or "rules:" not in text:
        print("[error] 不是 Clash/Mihomo 配置（缺 dns:/rules: 段）", file=sys.stderr)
        return 2

    try:
        patched, changed = patch(text)
    except ValueError as e:
        print(f"[error] {e}", file=sys.stderr)
        return 2

    if args.check:
        if changed:
            print(f"[need-patch] 缺少: {'; '.join(changed)}")
            return 1
        print("[ok] 已包含公司内网兼容配置，无需修改")
        return 0

    if not changed:
        print("[ok] 无需修改，配置已兼容公司内网")
        return 0

    out = Path(args.out).expanduser() if args.out else path
    if out == path and not args.no_backup:
        bak = path.with_name(path.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(path, bak)
        print(f"[backup] {bak}")
    out.write_text(patched, encoding="utf-8")
    print(f"[patched] {out}")
    for c in changed:
        print(f"  - {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
