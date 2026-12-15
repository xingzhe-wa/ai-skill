#!/usr/bin/env python3
"""把内网兼容配置注入 Clash/Mihomo 订阅 yaml。

做五件事（全部幂等，已兼容则跳过；<domain_suffix> 等取值均来自环境实例层文件 env.local.yaml）：
1. dns.fake-ip-filter：注入 "+.<domain_suffix>"，并清理旧的无效条目 "DOMAIN-SUFFIX,<domain_suffix>,real-ip"
2. dns.nameserver-policy：注入 "+.<domain_suffix>" -> intranet_dns 列表
   （覆盖根域及任意层级子域名，并清理冗余的 *.<d> / *.*.<d> / *.*.*.<d> 旧键）
3. dns.direct-nameserver-follow-policy：若配置了 direct-nameserver，确保设为 true，
   避免经本地代理匹配 DIRECT 时跳过 nameserver-policy 去问公网 DNS
4. rules 顶部：确保 "DOMAIN-SUFFIX,<domain_suffix>,DIRECT" 位于规则列表第一位（保留原有缩进）
5. tun.route-exclude-address：注入 tun_exclude_cidrs 内网网段；
   若订阅缺少顶层 tun: 段，则补充仅含 route-exclude-address 的 tun: 段（不强行写 enable: true）

特性：
- 同时兼容 block-style 多行块与 flow-style（{...} / [...]）行内语法
- 仅局部改写目标键值，完整保留原有注释及 proxies/proxy-groups 等其余段格式
- 修改前后均用 PyYAML (yaml.safe_load) 解析校验，绝不输出损坏的 YAML

用法:
  patch_vpn_rule.py <订阅yaml路径> [--env 环境文件] [--out 输出路径] [--no-backup] [--check]
环境文件默认取 skill 根目录 env.local.yaml（由 detect_env.py 生成，必填项 domain_suffix/
intranet_dns/tun_exclude_cidrs）；--env 可指定其他环境文件。
不指定 --out 时原地修改并生成 <路径>.bak-<时间戳> 备份。
退出码: 0 成功/已兼容, 1 (--check 时)需要注入, 2 文件不存在/格式不对/环境文件缺失, 3 注入失败。
"""
import argparse
import re
import shutil
import sys
import time
from pathlib import Path

try:
    import yaml
except ImportError as exc:
    print(f"[error] 缺少 PyYAML 依赖（import yaml 失败）: {exc}", file=sys.stderr)
    sys.exit(2)

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_PATH = SCRIPT_DIR.parent / "env.local.yaml"

# 兼容参数（禁止在此硬编码任何具体环境值；由 load_env 从环境实例层文件加载后覆盖）
DNS_SERVERS: list[str] = []
FAKE_IP_ENTRY = ""
FAKE_IP_LEGACY = ""
DIRECT_RULE = ""
POLICY_KEY = ""
LEGACY_POLICY_KEYS: tuple[str, ...] = ()
LAN_CIDRS: list[str] = []


def load_env(env_path: str | None) -> Path:
    """从环境实例层文件加载兼容参数（唯一环境取值处，缺文件即退出走适配模式）。"""
    global DNS_SERVERS, FAKE_IP_ENTRY, FAKE_IP_LEGACY, DIRECT_RULE
    global POLICY_KEY, LEGACY_POLICY_KEYS, LAN_CIDRS
    path = Path(env_path).expanduser() if env_path else DEFAULT_ENV_PATH
    if not path.is_file():
        print(
            f"[error] 环境文件不存在: {path}\n"
            f"        陌生环境请先运行 scripts/detect_env.py 生成草稿并与用户确认必填项；"
            f"或用 --env 指定环境文件。",
            file=sys.stderr,
        )
        sys.exit(2)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        print(f"[error] 环境文件格式不对（顶层应为映射）: {path}", file=sys.stderr)
        sys.exit(2)
    domain = data.get("domain_suffix")
    dns = data.get("intranet_dns")
    cidrs = data.get("tun_exclude_cidrs")
    missing = [
        name for name, value in (
            ("domain_suffix", domain), ("intranet_dns", dns), ("tun_exclude_cidrs", cidrs)
        ) if not value
    ]
    if missing:
        print(f"[error] 环境文件缺少必填字段: {', '.join(missing)} ({path})", file=sys.stderr)
        sys.exit(2)
    DNS_SERVERS = [str(s) for s in dns]
    LAN_CIDRS = [str(c) for c in cidrs]
    FAKE_IP_ENTRY = f"+.{domain}"
    FAKE_IP_LEGACY = f"DOMAIN-SUFFIX,{domain},real-ip"
    DIRECT_RULE = f"DOMAIN-SUFFIX,{domain},DIRECT"
    POLICY_KEY = f"+.{domain}"
    LEGACY_POLICY_KEYS = tuple(f"{'*.' * n}{domain}" for n in (1, 2, 3))
    return path


def line_indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def is_blank_or_comment(line: str) -> bool:
    s = line.strip()
    return not s or s.startswith("#")


def strip_inline_comment(text: str) -> str:
    """去掉引号外的 # 行尾注释。"""
    in_quote = None
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote == '"':
            escaped = True
            continue
        if ch in ("'", '"'):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
        elif ch == "#" and in_quote is None:
            if idx == 0 or text[idx - 1].isspace():
                return text[:idx].rstrip()
    return text.rstrip()


def flow_bracket_delta(text: str) -> int:
    """计算引号外 [] 和 {} 的净增量，用于定位跨行 flow-style 结束位置。"""
    in_quote = None
    escaped = False
    delta = 0
    for ch in text:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote == '"':
            escaped = True
            continue
        if ch in ("'", '"'):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
        elif in_quote is None:
            if ch in ("[", "{"):
                delta += 1
            elif ch in ("]", "}"):
                delta -= 1
    return delta


def top_level_spans(lines: list[str]) -> dict[str, tuple[int, int]]:
    """返回顶层键名到 [start, end) 行号区间的映射。"""
    entries: list[tuple[str, int]] = []
    for i, line in enumerate(lines):
        if is_blank_or_comment(line):
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:", line)
        if m:
            entries.append((m.group(1), i))
    spans: dict[str, tuple[int, int]] = {}
    for idx, (name, start) in enumerate(entries):
        end = entries[idx + 1][1] if idx + 1 < len(entries) else len(lines)
        spans[name] = (start, end)
    return spans


def find_child_span(lines: list[str], p_start: int, p_end: int, key: str):
    """在父段 (p_start, p_end) 内精确定位子键 Span，不越界出父段。

    返回 (k_start, k_end, is_flow, k_indent) 或 None。
    """
    p_indent = line_indent(lines[p_start])
    pattern = re.compile(rf"^(\s*){re.escape(key)}\s*:(.*)$")
    child_indent = None
    for i in range(p_start + 1, p_end):
        line = lines[i]
        if is_blank_or_comment(line):
            continue
        ind = line_indent(line)
        if ind <= p_indent:
            break
        if child_indent is None:
            child_indent = ind
        m = pattern.match(line)
        if m and ind == child_indent:
            after = strip_inline_comment(m.group(2)).strip()
            if after and not after.startswith(("|", ">")):
                # flow-style 或单行标量
                depth = flow_bracket_delta(after)
                end = i + 1
                while depth > 0 and end < p_end:
                    depth += flow_bracket_delta(strip_inline_comment(lines[end]))
                    end += 1
                return i, end, True, ind
            # block-style：严格限制在 p_end 内，遇到 <= ind 的非空非注释行结束
            end = i + 1
            while end < p_end:
                cur = lines[end]
                if not is_blank_or_comment(cur) and line_indent(cur) <= ind:
                    break
                end += 1
            # 收回末尾属于下一兄弟块的空行/注释行
            while end > i + 1 and is_blank_or_comment(lines[end - 1]):
                end -= 1
            return i, end, False, ind
    return None


def block_child_indent(lines: list[str], start: int, end: int, default_parent_indent: int) -> int:
    for i in range(start + 1, end):
        if not is_blank_or_comment(lines[i]):
            return line_indent(lines[i])
    return default_parent_indent + 2


def effective_block_end(lines: list[str], start: int, end: int) -> int:
    while end > start + 1 and is_blank_or_comment(lines[end - 1]):
        end -= 1
    return end


def dump_flow(value) -> str:
    return yaml.safe_dump(
        value,
        default_flow_style=True,
        allow_unicode=True,
        width=10**9,
        sort_keys=False,
    ).strip()


def dump_scalar_key(key: str) -> str:
    # 保证像 +.fabu.ai / *.fabu.ai 在 YAML 键位上的引号安全
    if any(ch in key for ch in "*?[]{},&!|>'\"%@`"):
        return f"'{key}'"
    return f"'{key}'"


def parse_yaml_dict(text: str) -> dict:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML 语法解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("不是有效的 Clash/Mihomo 配置（顶层不是映射）")
    if not isinstance(data.get("dns"), dict):
        raise ValueError("找不到有效的顶层 dns: 配置段")
    if not isinstance(data.get("rules"), list):
        raise ValueError("找不到有效的顶层 rules: 列表段")
    return data


def patch_fake_ip_filter(lines: list[str], data: dict, changed: list[str]) -> list[str]:
    dns_data = data["dns"]
    cur_list = dns_data.get("fake-ip-filter")
    has_new = isinstance(cur_list, list) and FAKE_IP_ENTRY in cur_list
    has_legacy = isinstance(cur_list, list) and FAKE_IP_LEGACY in cur_list
    if has_new and not has_legacy:
        return lines

    spans = top_level_spans(lines)
    d_start, d_end = spans["dns"]
    cspan = find_child_span(lines, d_start, d_end, "fake-ip-filter")
    if cspan is None:
        ind = block_child_indent(lines, d_start, d_end, 0)
        ins = effective_block_end(lines, d_start, d_end)
        lines[ins:ins] = [
            " " * ind + "fake-ip-filter:",
            " " * (ind + 2) + f"- {FAKE_IP_ENTRY}",
        ]
        changed.append(f"新增 fake-ip-filter 段 ({FAKE_IP_ENTRY})")
        return lines

    k_start, k_end, is_flow, k_ind = cspan
    if is_flow:
        new_list = [x for x in (cur_list or []) if x != FAKE_IP_LEGACY]
        if FAKE_IP_ENTRY not in new_list:
            new_list.append(FAKE_IP_ENTRY)
        lines[k_start:k_end] = [" " * k_ind + f"fake-ip-filter: {dump_flow(new_list)}"]
    else:
        item_ind = block_child_indent(lines, k_start, k_end, k_ind)
        kept = []
        replaced_legacy = False
        for i in range(k_start + 1, k_end):
            line = lines[i]
            if not is_blank_or_comment(line) and re.match(r"^\s*-\s+", line):
                try:
                    parsed = yaml.safe_load(line.lstrip()[1:].strip())
                except yaml.YAMLError:
                    parsed = None
                if parsed == FAKE_IP_LEGACY:
                    if not has_new and not replaced_legacy:
                        kept.append(" " * item_ind + f"- {FAKE_IP_ENTRY}")
                        replaced_legacy = True
                    continue
            kept.append(line)
        if not has_new and not replaced_legacy:
            kept.insert(0, " " * item_ind + f"- {FAKE_IP_ENTRY}")
        lines[k_start + 1:k_end] = kept

    if has_legacy and not has_new:
        changed.append(f"fake-ip-filter 旧写法迁移为 {FAKE_IP_ENTRY}")
    elif has_legacy and has_new:
        changed.append(f"fake-ip-filter 清理旧写法 {FAKE_IP_LEGACY}")
    else:
        changed.append(f"fake-ip-filter 注入 {FAKE_IP_ENTRY}")
    return lines


def patch_nameserver_policy(lines: list[str], data: dict, changed: list[str]) -> list[str]:
    dns_data = data["dns"]
    cur_policy = dns_data.get("nameserver-policy")
    has_policy_key = (
        isinstance(cur_policy, dict)
        and cur_policy.get(POLICY_KEY) == DNS_SERVERS
    )
    has_legacy_keys = isinstance(cur_policy, dict) and any(
        k in cur_policy for k in LEGACY_POLICY_KEYS
    )
    if has_policy_key and not has_legacy_keys:
        return lines

    spans = top_level_spans(lines)
    d_start, d_end = spans["dns"]
    cspan = find_child_span(lines, d_start, d_end, "nameserver-policy")
    if cspan is None:
        ind = block_child_indent(lines, d_start, d_end, 0)
        ins = effective_block_end(lines, d_start, d_end)
        block = [
            " " * ind + "nameserver-policy:",
            " " * (ind + 2) + f"{dump_scalar_key(POLICY_KEY)}:",
        ] + [" " * (ind + 4) + f"- {s}" for s in DNS_SERVERS]
        lines[ins:ins] = block
        changed.append(f"新增 nameserver-policy 段 ({POLICY_KEY})")
        return lines

    k_start, k_end, is_flow, k_ind = cspan
    if is_flow:
        new_policy = {
            k: v for k, v in (cur_policy or {}).items()
            if k not in LEGACY_POLICY_KEYS
        }
        new_policy[POLICY_KEY] = list(DNS_SERVERS)
        lines[k_start:k_end] = [
            " " * k_ind + f"nameserver-policy: {dump_flow(new_policy)}"
        ]
    else:
        sub_ind = block_child_indent(lines, k_start, k_end, k_ind)
        val_ind = sub_ind + 2
        # 移除旧的三级静态键或旧版 +.fabu.ai 块，然后统一追加干净的 +.fabu.ai
        remove_keys = set(LEGACY_POLICY_KEYS) | {POLICY_KEY}
        new_body = []
        i = k_start + 1
        while i < k_end:
            line = lines[i]
            matched_key = None
            if not is_blank_or_comment(line) and line_indent(line) == sub_ind:
                km = re.match(r"^\s*('[^']*'|\"[^\"]*\"|[^:\s][^:]*?)\s*:(.*)$", line)
                if km:
                    raw_k, raw_after = km.group(1), km.group(2)
                    try:
                        parsed_k = yaml.safe_load(raw_k)
                    except yaml.YAMLError:
                        parsed_k = raw_k
                    if parsed_k in remove_keys:
                        matched_key = (parsed_k, raw_after)
            if matched_key is not None:
                # 跳过该子键的值块（支持单行 flow 或多行 block）
                after = strip_inline_comment(matched_key[1]).strip()
                if after:
                    depth = flow_bracket_delta(after)
                    i += 1
                    while depth > 0 and i < k_end:
                        depth += flow_bracket_delta(strip_inline_comment(lines[i]))
                        i += 1
                else:
                    i += 1
                    while i < k_end and (is_blank_or_comment(lines[i]) or line_indent(lines[i]) > sub_ind):
                        i += 1
                continue
            new_body.append(line)
            i += 1
        new_body += [
            " " * sub_ind + f"{dump_scalar_key(POLICY_KEY)}:",
        ] + [" " * val_ind + f"- {s}" for s in DNS_SERVERS]
        lines[k_start + 1:k_end] = new_body

    if has_legacy_keys:
        changed.append(f"nameserver-policy 升级为 {POLICY_KEY} 并清理旧分级键")
    else:
        changed.append(f"nameserver-policy 补充 {POLICY_KEY}")
    return lines


def patch_direct_nameserver_policy(lines: list[str], data: dict, changed: list[str]) -> list[str]:
    dns_data = data["dns"]
    if not dns_data.get("direct-nameserver"):
        return lines
    if dns_data.get("direct-nameserver-follow-policy") is True:
        return lines

    spans = top_level_spans(lines)
    d_start, d_end = spans["dns"]
    cspan = find_child_span(lines, d_start, d_end, "direct-nameserver-follow-policy")
    if cspan is not None:
        k_start, k_end, _, k_ind = cspan
        lines[k_start:k_end] = [" " * k_ind + "direct-nameserver-follow-policy: true"]
        changed.append("direct-nameserver-follow-policy 设为 true")
    else:
        ind = block_child_indent(lines, d_start, d_end, 0)
        dns_span = find_child_span(lines, d_start, d_end, "direct-nameserver")
        ins = dns_span[1] if dns_span is not None else effective_block_end(lines, d_start, d_end)
        lines[ins:ins] = [" " * ind + "direct-nameserver-follow-policy: true"]
        changed.append("新增 direct-nameserver-follow-policy: true")
    return lines


def patch_rules_top(lines: list[str], data: dict, changed: list[str]) -> list[str]:
    rules_data = data["rules"]
    if rules_data and rules_data[0] == DIRECT_RULE:
        return lines

    spans = top_level_spans(lines)
    r_start, r_end = spans["rules"]
    after = strip_inline_comment(lines[r_start].split(":", 1)[1]).strip()
    if after:
        # flow-style rules: [...]
        new_rules = [r for r in rules_data if r != DIRECT_RULE]
        new_rules.insert(0, DIRECT_RULE)
        lines[r_start:r_end] = [f"rules: {dump_flow(new_rules)}"]
    else:
        item_indices = [
            i for i in range(r_start + 1, r_end)
            if not is_blank_or_comment(lines[i]) and re.match(r"^\s*-\s+", lines[i])
        ]
        item_ind = line_indent(lines[item_indices[0]]) if item_indices else 0
        rule_line = " " * item_ind + f"- {DIRECT_RULE}"

        # 精确过滤掉原 rules 中的 DIRECT_RULE（按解析后字符串相等判断）
        to_delete = []
        for idx in item_indices:
            try:
                val = yaml.safe_load(lines[idx].lstrip()[1:].strip())
            except yaml.YAMLError:
                val = None
            if val == DIRECT_RULE:
                to_delete.append(idx)

        insert_pos = item_indices[0] if item_indices else effective_block_end(lines, r_start, r_end)
        for idx in reversed(to_delete):
            del lines[idx]
            if idx < insert_pos:
                insert_pos -= 1
        lines.insert(insert_pos, rule_line)

    if DIRECT_RULE in rules_data:
        changed.append(f"将 rules 中的 {DIRECT_RULE} 移至顶部")
    else:
        changed.append(f"rules 顶部插入 {DIRECT_RULE}")
    return lines


def patch_tun_exclude(lines: list[str], data: dict, changed: list[str]) -> list[str]:
    tun_data = data.get("tun")
    cur_exclude = tun_data.get("route-exclude-address") if isinstance(tun_data, dict) else None
    missing = [c for c in LAN_CIDRS if not isinstance(cur_exclude, list) or c not in cur_exclude]
    if not missing:
        return lines

    spans = top_level_spans(lines)
    if "tun" not in spans:
        # 订阅无 tun 段时，补充仅含 route-exclude-address 的最小段，不强行开启 enable
        dns_start = spans["dns"][0]
        block = [
            "tun:",
            "  route-exclude-address:",
        ] + [f"    - {c}" for c in LAN_CIDRS]
        lines[dns_start:dns_start] = block
        changed.append("新增 tun.route-exclude-address 内网绕过网段")
        return lines

    t_start, t_end = spans["tun"]
    cspan = find_child_span(lines, t_start, t_end, "route-exclude-address")
    if cspan is None:
        ind = block_child_indent(lines, t_start, t_end, 0)
        ins = effective_block_end(lines, t_start, t_end)
        block = [" " * ind + "route-exclude-address:"] + [
            " " * (ind + 2) + f"- {c}" for c in LAN_CIDRS
        ]
        lines[ins:ins] = block
        changed.append("tun 段新增 route-exclude-address 内网网段")
        return lines

    k_start, k_end, is_flow, k_ind = cspan
    if is_flow:
        new_list = list(cur_exclude or []) + missing
        lines[k_start:k_end] = [
            " " * k_ind + f"route-exclude-address: {dump_flow(new_list)}"
        ]
    else:
        item_ind = block_child_indent(lines, k_start, k_end, k_ind)
        ins = effective_block_end(lines, k_start, k_end)
        lines[ins:ins] = [" " * item_ind + f"- {c}" for c in missing]
    changed.append(f"tun.route-exclude-address 补充内网网段 {','.join(missing)}")
    return lines


def patch(text: str) -> tuple[str, list[str]]:
    data = parse_yaml_dict(text)
    lines = text.splitlines()
    changed: list[str] = []

    lines = patch_fake_ip_filter(lines, data, changed)
    lines = patch_nameserver_policy(lines, data, changed)
    lines = patch_direct_nameserver_policy(lines, data, changed)
    lines = patch_rules_top(lines, data, changed)
    lines = patch_tun_exclude(lines, data, changed)

    result = "\n".join(lines) + "\n"
    if changed:
        # 写入前强制再次全量解析校验，确保结构零破坏
        after_data = parse_yaml_dict(result)
        orig_proxies = len(data.get("proxies") or [])
        new_proxies = len(after_data.get("proxies") or [])
        if orig_proxies != new_proxies:
            raise ValueError(f"proxies 数量异常变化 ({orig_proxies} -> {new_proxies})，中止写入")
    return result, changed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--env", default=None, help="环境实例层文件（默认 skill 根目录 env.local.yaml）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-backup", action="store_true")
    ap.add_argument("--check", action="store_true", help="只报告是否已兼容，不修改")
    args = ap.parse_args()

    load_env(args.env)

    path = Path(args.target).expanduser()
    if not path.is_file():
        print(f"[error] 文件不存在: {path}", file=sys.stderr)
        return 2

    text = path.read_text(encoding="utf-8")
    try:
        patched, changed = patch(text)
    except ValueError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 2

    if args.check:
        if changed:
            print(f"[need-patch] 缺少/待修复: {'; '.join(changed)}")
            return 1
        print("[ok] 已包含内网兼容配置，无需修改")
        return 0

    if not changed:
        print("[ok] 无需修改，配置已兼容内网")
        return 0

    out = Path(args.out).expanduser() if args.out else path
    if out == path and not args.no_backup:
        bak = path.with_name(path.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(path, bak)
        print(f"[backup] {bak}")
    out.write_text(patched, encoding="utf-8")
    print(f"[patched] {out}")
    for item in changed:
        print(f"  - {item}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
