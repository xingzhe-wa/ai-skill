---
name: adapting-vpn-subscription
description: 把新的 VPN/Clash 订阅配置自动适配公司内网（飞步 fabu.ai）：兼容项主防线是 FlClash 覆写脚本（订阅五件套的磁盘注入仅为兜底，FlClash 每次启动都会重新拉取订阅）；每日自动任务做 7 个状态位收敛（系统 DNS/代理绕过/订阅五件套/TUN 路由/内网 DNS 存活/订阅自动更新开关/覆写脚本生效）+ 内网验证 HTTP 探测（net.fabu.ai:8887）+ 分层验收。当用户更新 VPN 订阅、FlClash 配置打不开公司内网、关闭 VPN 后打不开内网、或要求适配/检查 Clash 订阅规则时使用。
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

## 全状态位收敛与分层验收（每日自动任务必做）

内网验证网关：`http://net.fabu.ai:8887/`。**HTTP 探测即算验证通过**（返回正常状态码即视为已验证），无需带凭据自动登录。每日自动任务先盘点状态位再分流，不盲目注入。

### 需收敛的状态位（期望值 / 谁会改写它）

| # | 状态位 | 期望值 | 写者（会改它的东西） | 检查/修复 |
|---|---|---|---|---|
| 1 | 系统 DNS（Wi-Fi） | 空 = 跟随 DHCP（内网 DNS `192.168.3.200/10.200`） | **FlClash `autoSetSystemDns`（每次启动/开 TUN 重写为 `223.5.5.5`）**、用户手动 | `networksetup -getdnsservers "Wi-Fi"`；发现为公网 IP 立即 `networksetup -setdnsservers "Wi-Fi" "empty"` 修复并复验 |
| 2 | 系统代理绕过域名 | 含 `*.fabu.ai` | FlClash 重开系统代理时按 plist `networkProps.bypassDomain` 覆盖 | `networksetup -getproxybypassdomains "Wi-Fi"`；缺则保留原列表追加 |
| 3 | 订阅兼容五件套（磁盘兜底） | 全部注入 | 上游订阅刷新；FlClash `auto_update`（状态位 6）每 24h 拉取；**FlClash 每次启动都会重新拉取订阅（`auto_update=0` 挡不住，2026-12-15 实证）** | `patch_vpn_rule.py --check`；`=1` 时注入并复检；运行时兼容由状态位 7 覆写保障 |
| 4 | TUN 路由排除 | 到内网走 `en0` | 订阅被覆盖后未重载 | `route -n get 192.168.3.168 \| grep interface` |
| 5 | 内网 DNS 存活 | `192.168.3.200` 可解析（`192.168.10.200` 曾故障，仅备用） | 服务器自身故障 | `dig +short @192.168.3.200 ones.fabu.ai` |
| 6 | 订阅自动更新开关 | 全部为 `0`（由本任务兜底） | 用户添加/编辑订阅时被 FlClash 默认勾选 | `sqlite3 "/Users/wa/Library/Application Support/com.follow.clash/database.sqlite" "SELECT id,label,auto_update FROM profiles;"`；发现 `=1` **只提醒用户去 FlClash GUI 关闭，禁止直接写该数据库**（运行中写入会被内存态回写覆盖） |
| 7 | FlClash 覆写脚本（兼容项主防线） | 已配置 JS 覆写且两个 profile 均启用 | 仅用户在 FlClash GUI「工具 → 覆写」添加/修改 | 运行时金标准：`dig +short @127.0.0.1 -p 23453 ones.fabu.ai` 应返回 `192.168.x.x`；返回 `198.18.x.x` = 覆写未装/未启用/内核未重载，提醒用户检查覆写并重选配置卡片 |

### 覆写方案（兼容项主防线，一次性 GUI 配置）

三条破坏线（2026-12-15 实证）：①订阅 `auto_update` 定时拉取（已在 GUI 关闭）；②FlClash `autoSetSystemDns` 每次启动/开 TUN 重写系统 DNS（已在 GUI 关闭，金标准通过：重启后 DNS 保持 DHCP）；③**FlClash 每次启动自动重新拉取订阅，无开关可关，磁盘注入必被冲**。因此磁盘注入（`--check`）只是兜底，**兼容项主防线是 FlClash 覆写脚本**——它在每次拉取后生成运行时配置时自动执行：

FlClash → 工具 → 覆写 → 添加 → 类型「脚本(JavaScript)」，粘贴：

```javascript
function main(config) {
  config.rules = ["DOMAIN-SUFFIX,fabu.ai,DIRECT", ...(config.rules || [])];
  const dns = (config.dns = config.dns || {});
  dns["fake-ip-filter"] = [...new Set([...(dns["fake-ip-filter"] || []), "+.fabu.ai"])];
  dns["nameserver-policy"] = Object.assign({}, dns["nameserver-policy"], {
    "+.fabu.ai": ["192.168.3.200", "192.168.10.200"]
  });
  dns["direct-nameserver-follow-policy"] = true;
  const tun = (config.tun = config.tun || {});
  tun["route-exclude-address"] = [...new Set([...(tun["route-exclude-address"] || []),
    "192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12"])];
  return config;
}
```

保存后对两个配置卡片都启用覆写，重选卡片生效。生效金标准：重启 FlClash 后 `dig +short @127.0.0.1 -p 23453 ones.fabu.ai` 返回 `192.168.3.168`（真实内网 IP，非 `198.18.x.x` 假 IP）。2026-12-15 用户已配置并验证有效。

```bash
# A. 端到端探测：内网验证网关是否可达
curl -s -o /dev/null -w "%{http_code}\n" --max-time 8 http://net.fabu.ai:8887/
# B. DNS fake-ip 检查：应返回 192.168.x.x；198.18.x.x = fake-ip 兼容项未生效
dig +short @127.0.0.1 -p 23453 ones.fabu.ai
# C. 路由检查：应为 en0；utun* = TUN 排除网段未生效
route -n get 192.168.3.168 | grep interface
```

分流表（结合状态位判定，只修对应层）：

| 现象 | 判定 | 动作 |
|---|---|---|
| `--check=1` | 上游订阅更新覆盖了兼容项 | 注入 + 提醒重载（**唯一允许修改配置文件的情况**） |
| `--check=0`，但 B 返回 `198.18.x.x` 或 C 走 `utun*` | 配置已兼容，运行时未重载 | **不要重复注入**，只提醒用户在 FlClash 重选配置卡片（或重开 FlClash） |
| `--check=0`、B/C 均正常，但 A 探测不通 | 配置与路由正常，内网认证/网关问题 | **不要动任何配置**，提示用户手动完成内网验证登录 |
| d2/B 返回 `198.18.x.x` 且 `--check=0` | 内核未重载，或覆写未配置/未启用 | 提醒用户检查 FlClash「工具 → 覆写」并在配置卡片启用后重选生效；磁盘注入照常兜底 |

### 分层验收与人话汇报

- 分层通过表（自底向上，坏哪层修哪层，禁止跳层下结论）：链路（`curl --noproxy "*" http://192.168.3.168/`）→ 解析（系统 `dig ones.fabu.ai`）→ 代理/路由（状态位 2/4）→ 认证（网关 200）。每层留证据。
- 命令行 `curl 200` 只是诊断通过，**最终验收以用户浏览器为准**：汇报末尾固定提醒「浏览器请用无痕窗口复核；若命令行通而浏览器不通，排查浏览器缓存与『安全 DNS』设置」。
- 汇报第一行必须是 `[OK] …` 或 `[故障] 能/不能用 + 一句话人话原因 + 用户需做的一个动作`；TUN（虚拟网卡抓包）/fake-ip（VPN 假 IP）/直连等黑话首次出现带括号解释。

**因果红线**：
- 「A 能通」≠「订阅兼容」：在公司物理内网里不经 VPN 也可能通，不能因此跳过 `--check`。
- 「A 不通」≠「需要注入」：可能是认证过期、VPN 未连接、节点故障，注入解决不了。
- 注入唯一能修的是「订阅更新覆盖兼容项」，这件事只由 `--check` 退出码判定。
- **两条独立破坏线，分开修**：①订阅被覆盖（状态位 3/6，订阅自动更新或手动刷新导致）；②系统 DNS 被写坏（状态位 1，FlClash 每次启动/开 TUN 都会发生，**与订阅是否自动更新无关**）。
- **验收重心在运行时不在磁盘**：FlClash 启动即拉取订阅使磁盘 `--check=1` 成为常态（兜底注入即可），真正判定兼容性的是状态位 7 的运行时金标准（d2 返回真实内网 IP）与实际连通。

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
