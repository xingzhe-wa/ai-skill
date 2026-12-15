#!/usr/bin/env python3
"""探测当前环境，生成 env.local.yaml 草稿（适配模式第一步）。

自动探测：网络服务名、DHCP 下发 DNS、Clash 系 GUI 与订阅目录、内核 DNS 端口、
fake-ip 网段。无法自动探测的公司标识（主域/认证网关/代表域名与 IP）以 --set
传入或以 TODO 占位输出，由使用者（agent/人）与用户确认后补齐。

用法:
  detect_env.py                      # 探测并把草稿打印到 stdout
  detect_env.py --set k=v [--set ...]  # 注入人工确认项（可重复）
  detect_env.py --out <路径> [--force] # 写入文件（目标已存在时需 --force）
退出码: 0 草稿完整；1 草稿含 TODO（需人工补齐）；2 探测失败/参数错误。
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

RFC1918 = ["192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12"]

# Clash 系 GUI 与其常见安装/数据目录特征（产品名清单属于通用知识，非本机环境值）
CLASH_APPS = ["FlClash", "ClashX", "ClashX Pro", "Clash Verge", "Clash Nyanpasu", "mihomo-party"]
SUPPORT_DIRS = [
    "~/Library/Application Support/com.follow.clash",      # FlClash
    "~/Library/Application Support/io.github.clash-verge-rev.clash-verge-rev",  # Clash Verge
    "~/Library/Application Support/com.west2online.ClashX",  # ClashX
    "~/.config/mihomo", "~/.config/clash",
]


def run(cmd: str) -> str:
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10).stdout
    except (subprocess.TimeoutExpired, OSError):
        return ""


def probe_network_service() -> tuple[str, list[str]]:
    """返回 (默认路由接口, 网络服务名候选列表)。"""
    out = run("route -n get default 2>/dev/null | grep interface")
    m = re.search(r"interface:\s*(\S+)", out)
    iface = m.group(1) if m else "en0"
    ports = run("networksetup -listallhardwareports")
    service = ""
    block_iface = None
    for line in ports.splitlines():
        if line.startswith("Hardware Port:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Device:"):
            block_iface = line.split(":", 1)[1].strip()
            if block_iface == iface:
                service = name
                break
    services = run("networksetup -listallnetworkservices").splitlines()[1:]
    services = [s for s in services if "denied" not in s.lower()]
    return iface, ([service] if service else []) + [s for s in services if s != service]


def probe_dhcp_dns(iface: str) -> list[str]:
    out = run(f"ipconfig getpacket {iface} 2>/dev/null")
    m = re.search(r"domain_name_server.*?\{([^}]*)\}", out)
    if not m:
        m = re.search(r"domain_name_server.*?:\s*([\d.]+)", out)
        return [m.group(1)] if m else []
    return re.findall(r"\d+\.\d+\.\d+\.\d+", m.group(1))


def probe_clash_dirs() -> tuple[str, str, str, str]:
    """返回 (support_dir, profiles_dir, runtime_config, database)。均可能为空串。"""
    home = Path.home()
    for raw in SUPPORT_DIRS:
        d = Path(raw).expanduser()
        if not d.is_dir():
            continue
        profiles = d / "profiles"
        profiles = profiles if profiles.is_dir() else ""
        runtime = d / "config.yaml"
        runtime = str(runtime) if runtime.is_file() else ""
        db = next((str(p) for p in d.glob("*.sqlite*") if p.is_file()), "")
        return str(d), (str(profiles) if profiles else ""), runtime, db
    return "", "", "", ""


def probe_core_dns_port(runtime_config: str) -> str:
    if runtime_config:
        out = run(rf"grep -E '^\s*listen:' \"{runtime_config}\" 2>/dev/null | head -1")
        m = re.search(r":(\d{2,5})", out)
        if m:
            return m.group(1)
    return ""  # 无法自动探测，留 TODO


def probe_fakeip_prefix(runtime_config: str) -> str:
    if runtime_config:
        out = run(f"grep 'fake-ip-range' \"{runtime_config}\" 2>/dev/null | head -1")
        m = re.search(r"(\d+\.\d+\.\d+\.)/\d+", out)
        if m:
            return m.group(1)
    return "198.18."


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", action="append", default=[], metavar="k=v",
                    help="人工确认项，可重复，如 --set domain_suffix=corp.example.com")
    ap.add_argument("--out", default=None, help="写入目标路径（默认仅打印草稿）")
    ap.add_argument("--force", action="store_true", help="目标已存在时覆盖")
    args = ap.parse_args()

    manual = {}
    for item in args.set:
        if "=" not in item:
            print(f"[error] --set 需要 k=v 形式: {item}", file=sys.stderr)
            return 2
        k, v = item.split("=", 1)
        manual[k.strip()] = v.strip()

    iface, services = probe_network_service()
    dhcp_dns = probe_dhcp_dns(iface)
    support, profiles_dir, runtime_cfg, database = probe_clash_dirs()
    apps = [a for a in CLASH_APPS if run(f"ls -d /Applications/{a}.app 2>/dev/null").strip()]
    gui_app = apps[0] if apps else "TODO_CLASH_GUI_APP"
    dns_port = probe_core_dns_port(runtime_cfg) or "TODO_CORE_DNS_PORT"
    fakeip = probe_fakeip_prefix(runtime_cfg)

    env = {
        "domain_suffix": manual.get("domain_suffix", "TODO_COMPANY_DOMAIN"),
        "probe_domain": manual.get("probe_domain", f"TODO_PROBE_DOMAIN"),
        "probe_ip": manual.get("probe_ip", "TODO_PROBE_IP"),
        "auth_gateway_url": manual.get("auth_gateway_url", "TODO_AUTH_GATEWAY_URL"),
        "intranet_dns": manual.get("intranet_dns", dhcp_dns if dhcp_dns else "TODO_INTRANET_DNS"),
        "tun_exclude_cidrs": RFC1918,
        "clash": {
            "gui_app": gui_app,
            "profiles_dir": profiles_dir or "TODO_PROFILES_DIR",
            "runtime_config": runtime_cfg or "TODO_RUNTIME_CONFIG",
            "app_database": database or "TODO_APP_DATABASE",
            "app_plist": manual.get("app_plist", f"~/Library/Preferences/{gui_app.lower().replace(' ', '')}.plist"),
            "core_dns_port": dns_port,
            "fakeip_prefix": fakeip,
        },
        "os": {"network_service": manual.get("network_service", services[0] if services else "TODO_NETWORK_SERVICE")},
    }

    def dump(obj, indent=0) -> str:
        pad = "  " * indent
        lines = []
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(v, dict):
                    lines.append(f"{pad}{k}:")
                    lines += dump(v, indent + 1)
                elif isinstance(v, list):
                    lines.append(f"{pad}{k}: " + json.dumps(v, ensure_ascii=False))
                else:
                    lines.append(f"{pad}{k}: {v}")
        return lines

    text = (
        "# 环境实例层参数草稿（由 detect_env.py 生成）\n"
        "# TODO 项必须人工确认补齐后才能被 patch_vpn_rule.py / SKILL.md 使用。\n"
        + "\n".join(dump(env)) + "\n"
    )
    has_todo = "TODO" in text

    if args.out:
        out = Path(args.out).expanduser()
        if out.exists() and not args.force:
            print(f"[error] 目标已存在: {out}（覆盖请加 --force）", file=sys.stderr)
            return 2
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"[written] {out}")
    else:
        print(text, end="")

    if has_todo:
        print("[warn] 草稿含 TODO 占位，请与用户确认后补齐必填项再使用", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
