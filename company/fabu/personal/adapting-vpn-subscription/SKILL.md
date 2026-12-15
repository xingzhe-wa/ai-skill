---
name: adapting-vpn-subscription
description: 把新的 VPN/Clash 订阅配置自动适配公司内网（飞步 fabu.ai）：注入 fake-ip-filter、nameserver-policy、direct-nameserver-follow-policy、fabu.ai DIRECT 规则与 tun.route-exclude-address，保证订阅更新后内网域名仍可直连；每日自动任务先做内网验证 HTTP 探测（net.fabu.ai:8887）与运行时分流，再决定是否注入。当用户更新 VPN 订阅、FlClash 配置打不开公司内网、或要求适配/检查 Clash 订阅规则时使用。
---

# 适配 VPN 订阅到公司内网（fabu.ai 直连）

用户使用 FlClash (Mihomo) + 订阅配置。订阅每次更新都会覆盖本地配置文件，丢失公司内网兼容项。
本 skill 使用确定性脚本完成校验与注入（同时兼容 block-style 与 flow-style `{...}`/`[...]` YAML 语法，写盘前经 `PyYAML` 校验），不做任何破坏原有格式的改动。

## 目标文件

**注入目标是 `profiles/` 下的订阅源文件，不是 `config.yaml`！**
`/Users/wa/Library/Application Support/com.follow.clash/config.yaml` 是 FlClash 每次启动/重载/同步时重新生成的运行时合并配置，直接改它会被冲掉；用户在 FlClash 编辑页看到并编辑的是 `profiles/*.yaml`。

当前机器的两个订阅源：
- `/Users/wa/Library/Application Support/com.follow.clash/profiles/353018180295200768.yaml`（railgun.full/wuan1998666@gmail.com）
- `/Users/wa/Library/Application Support/com.follow.clash/profiles/386123452144160768.yaml`（NCloud）

## 公司内网兼容五件套（demo 来源：`/Users/wa/fabu/flash vpn rule`）

1. `dns.fake-ip-filter` 确保包含 `+.fabu.ai`（并自动清理旧的无效规则式写法 `DOMAIN-SUFFIX,fabu.ai,real-ip`）。
2. `dns.nameserver-policy` 注入 `'+.fabu.ai': ['192.168.3.200', '192.168.10.200']`：
   使用 `+.fabu.ai` 覆盖根域及任意层级子域名（含 4 级及以上云控域名），同时清理旧的 1–3 级静态键 `*.fabu.ai` / `*.*.fabu.ai` / `*.*.*.fabu.ai`。
3. `dns.direct-nameserver-follow-policy`：当订阅配置了 `direct-nameserver` 时，强制设为 `true`，防止经本地代理端口匹配 `DIRECT` 时跳过 `nameserver-policy` 去问公网 DNS。
4. `rules` 顶部（位于 `MATCH` / `GEOIP` 之前）确保第一条为：`DOMAIN-SUFFIX,fabu.ai,DIRECT`（保留原缩进）。
5. `tun.route-exclude-address` 补充内网网段 `192.168.0.0/16`、`10.0.0.0/8`、`172.16.0.0/12`：
   部分内网服务（如 `ones.fabu.ai` = `192.168.3.168` 及云控/FMS 跨子网服务）经 TUN+DIRECT 出站会被服务端静默断开，必须让内网网段绕过 TUN 直连物理网卡 `en0`。若订阅本身没有 `tun:` 段（如 NCloud），脚本会补充仅含 `route-exclude-address` 的最小 `tun:` 段（不强行写 `enable: true`），以便 FlClash 全局开启 TUN 时一并生效。
6. **系统代理绕过域名**：FlClash 开关/重载系统代理时，会用 `~/Library/Preferences/com.follow.clash.plist` 中的 `networkProps.bypassDomain` 覆盖 macOS `ExceptionsList`。建议在 FlClash 设置 -> 网络 -> **绕过域名** 中保留 `*.fabu.ai`（`networksetup -setproxybypassdomains "Wi-Fi"` 仅在下次重开系统代理前临时有效）。

## 验证手段

```bash
# 1. fake-ip 是否解决：必须返回真实内网 IP（192.168.x.x），不能是 198.18.x.x
dig +short @127.0.0.1 -p 23453 ones.fabu.ai
# 2. 路由是否绕过 TUN：interface 应为 en0 而非 utun*
route -n get 192.168.3.168 | grep interface
# 3. HTTP 连通（注意 ones.fabu.ai 只有 80，无 443）
curl -s -o /dev/null -w "%{http_code}\n" --max-time 8 http://ones.fabu.ai/
```

## 运行时健康探测与故障分流（每日自动任务必做）

内网验证网关：`http://net.fabu.ai:8887/`。**HTTP 探测即算验证通过**（返回正常状态码即视为已验证），无需带凭据自动登录。每日自动任务先探测再分流，不要盲目注入：

```bash
# A. 端到端探测：内网验证网关是否可达
curl -s -o /dev/null -w "%{http_code}\n" --max-time 8 http://net.fabu.ai:8887/
# B. DNS fake-ip 检查：应返回 192.168.x.x；198.18.x.x = fake-ip 兼容项未生效
dig +short @127.0.0.1 -p 23453 ones.fabu.ai
# C. 路由检查：应为 en0；utun* = TUN 排除网段未生效
route -n get 192.168.3.168 | grep interface
```

分流表（结合 `--check` 结果判定，只修对应层）：

| 现象 | 判定 | 动作 |
|---|---|---|
| `--check=1` | 上游订阅更新覆盖了兼容项 | 注入 + 提醒重载（**唯一允许修改配置文件的情况**） |
| `--check=0`，但 B 返回 `198.18.x.x` 或 C 走 `utun*` | 配置已兼容，运行时未重载 | **不要重复注入**，只提醒用户在 FlClash 重选配置卡片（或重开 FlClash） |
| `--check=0`、B/C 均正常，但 A 探测不通 | 配置与路由正常，内网认证/网关问题 | **不要动任何配置**，提示用户手动完成内网验证登录 |

**因果红线**：
- 「A 能通」≠「订阅兼容」：在公司物理内网里不经 VPN 也可能通，不能因此跳过 `--check`。
- 「A 不通」≠「需要注入」：可能是认证过期、VPN 未连接、节点故障，注入解决不了。
- 注入唯一能修的是「订阅更新覆盖兼容项」，这件事只由 `--check` 退出码判定。

## 正确顺序（重要）

同步订阅与注入的顺序必须是：**同步 → 注入 → 重载**。
FlClash 的「同步/刷新」会重新拉取远端订阅并整个覆盖本地文件，先注入必被冲掉；重载（在 FlClash 配置页重新选中配置卡片，或重启 FlClash）会让内核重读磁盘文件，不会冲掉注入。

## 操作步骤

脚本路径（优先取当前环境存在者，三者指向同一目录）：
`~/.agents/skills/adapting-vpn-subscription/scripts/patch_vpn_rule.py`（或 `~/.gemini/config/skills/adapting-vpn-subscription/scripts/patch_vpn_rule.py`、`~/.claude/skills/adapting-vpn-subscription/scripts/patch_vpn_rule.py`）

1. 检查目标配置：
   ```bash
   python3 ~/.agents/skills/adapting-vpn-subscription/scripts/patch_vpn_rule.py "<订阅yaml路径>" --check
   ```
   退出码 `0` = 已兼容；`1` = 需要注入；`2` = 文件不存在或 YAML 校验失败。
2. 注入（默认原地修改并生成 `.bak-<时间戳>` 备份）：
   ```bash
   python3 ~/.agents/skills/adapting-vpn-subscription/scripts/patch_vpn_rule.py "<订阅yaml路径>"
   ```
3. 注入后自检：再跑一次 `--check` 确认返回 `0`，并用 `python3 -c 'import yaml,sys; yaml.safe_load(open(sys.argv[1]))' "<路径>"` 确认 YAML 合法。
4. 提示用户在 FlClash 中**点击配置卡片重新选中（或退出重开 FlClash）**以重新生成运行时 `config.yaml`，随后用上述验证命令确认 `route -n get` 与 `curl` 均正常。

## 注意

- 脚本幂等：重复执行不会产生重复条目，且写盘前强制通过 `PyYAML` 校验（并核对 `proxies` 数量不变）。
- 不要手改 `proxies` / `proxy-groups` 部分；订阅更新的就是那部分。
- 路径含空格时必须加引号（如 `"/Users/wa/fabu/flash vpn rule"`）。
