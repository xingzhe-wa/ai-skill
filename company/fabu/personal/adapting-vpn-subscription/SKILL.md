---
name: adapting-vpn-subscription
description: 把新的 VPN/Clash 订阅配置自动适配公司内网（飞步 fabu.ai）：注入 fake-ip-filter、nameserver-policy 与 fabu.ai DIRECT 规则，保证订阅更新后内网域名仍可直连。当用户更新 VPN 订阅、FlClash 配置打不开公司内网、或要求适配/检查 Clash 订阅规则时使用。
---

# 适配 VPN 订阅到公司内网（fabu.ai 直连）

用户使用 FlClash (Mihomo) + Railgun 订阅。订阅每次更新都会覆盖配置，丢失公司内网兼容项。
本 skill 用确定性脚本完成注入，不做任何创造性改动。

## 目标文件（2026-12-07 实测修正）

**注入目标是 `profiles/` 下的订阅源文件，不是 `config.yaml`！**
`/Users/wa/Library/Application Support/com.follow.clash/config.yaml` 是 FlClash 每次启动/重载/同步时重新生成的运行时合并配置，改它必被冲掉；用户在 FlClash 编辑页看到并编辑的是 `profiles/*.yaml`。

当前机器的两个订阅源（订阅同步会覆盖它们，注入会随源文件进入运行时配置）：
- `/Users/wa/Library/Application Support/com.follow.clash/profiles/353018180295200768.yaml`（railgun.full/wuan1998666@gmail.com）
- `/Users/wa/Library/Application Support/com.follow.clash/profiles/386123452144160768.yaml`（另一订阅）

## 公司内网兼容四件套（demo 来源：`/Users/wa/fabu/flash vpn rule`；2026-12-07 实测修订）

1. `dns.fake-ip-filter` 增加：`+.fabu.ai`
   ⚠️ 必须用通配符写法。本机 Mihomo 对 `DOMAIN-SUFFIX,fabu.ai,real-ip` 规则式条目**不生效**（域名仍解析成 fake-ip 198.18.x.x），脚本会自动把旧写法迁移成通配符。
2. `dns.nameserver-policy` 增加（内网 DNS `192.168.3.200` / `192.168.10.200`）：
   - `'*.fabu.ai'`、`'*.*.fabu.ai'`、`'*.*.*.fabu.ai'` → 上述两个内网 DNS
3. `rules` 顶部（必须位于 `MATCH` 兜底与 `GEOIP` 之前）插入：`DOMAIN-SUFFIX,fabu.ai,DIRECT`
4. `tun.route-exclude-address` 增加 `192.168.0.0/16`、`10.0.0.0/8`、`172.16.0.0/12`：
   部分内网服务（如 `ones.fabu.ai` = 192.168.3.168）经 TUN+DIRECT 出站会被服务端**静默断开**（TCP 建联但无响应），物理网卡 en0 直连才通；必须让内网网段绕过 TUN。无 `tun:` 段的订阅脚本会跳过此项。
5. 另需系统代理跳过列表包含 `*.fabu.ai` / `192.168.*`（浏览器走系统代理 7890 时请求仍会进内核）；本机 Wi-Fi 已用 `networksetup -setproxybypassdomains` 设置，订阅更新不影响它，无需脚本维护。

## 验证手段（比 grep 更可靠）

```bash
# fake-ip 是否解决：必须返回真实内网 IP（192.168.x.x），不能是 198.18.x.x
dig +short @127.0.0.1 -p 23453 ones.fabu.ai
# 路由是否绕过 TUN：interface 应为 en0 而非 utun*
route -n get 192.168.3.168 | grep interface
# HTTP 连通
curl -s -o /dev/null -w "%{http_code}\n" --max-time 8 http://ones.fabu.ai/
```
注意 `ones.fabu.ai` 只有 http（80），443 无监听；`https://` 打不开不是故障。

## 正确顺序（重要）

同步订阅与注入的顺序必须是：**同步 → 注入 → 重载**。
FlClash 的「同步/刷新」（配置页右上角刷新按钮）会重新拉取订阅并用远端内容**整个覆盖**本地文件，先注入必被冲掉；重载（点一下配置卡片重新选中，或重启 FlClash）只是让内核重读磁盘文件，不会冲掉注入。

- 用户手动同步订阅后：立即重跑注入脚本（不带 `--check`），再让用户重载配置。
- 注入脚本幂等，对已注入文件重复执行是无害 no-op；定时检查按 `--check` → 退出码 1 才注入 的流程即可。

## 操作步骤

1. 对目标配置运行检查：
   ```bash
   python3 ~/.claude/skills/adapting-vpn-subscription/scripts/patch_vpn_rule.py "<订阅yaml路径>" --check
   ```
   退出码 0 = 已兼容无需处理；1 = 需要注入；2 = 文件不存在或不是 Clash 配置（先和用户确认路径）。
2. 需要注入时（默认原地修改，自动生成 `.bak-<时间戳>` 备份）：
   ```bash
   python3 ~/.claude/skills/adapting-vpn-subscription/scripts/patch_vpn_rule.py "<订阅yaml路径>"
   ```
3. 注入后自检：`grep -n "fabu.ai" "<路径>"`，确认三件套各就各位、DIRECT 规则在 `MATCH` 之前。
4. 向用户说明：改完后需让 FlClash 内核重新加载——**点配置卡片重新选中，或退出重开 FlClash（右下角 ▶ 按钮启动代理）**；订阅下次更新后需再跑一次本 skill（或等待定时任务）。NCloud 订阅开了每日自动更新（86400000ms），railgun.full 关了自动更新，手动同步后会覆盖。

## 注意

- 脚本幂等：重复执行不会产生重复条目。
- 不要手改节点（proxies/proxy-groups）部分；订阅更新的就是那部分。
- 路径含空格时必须加引号（demo 文件路径就含空格）。
- 定时任务交付到本会话时，直接按上述步骤处理 `/Users/wa/fabu/flash vpn rule`（或用户当时指定的订阅文件）。
