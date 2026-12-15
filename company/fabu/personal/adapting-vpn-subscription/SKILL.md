---
name: adapting-vpn-subscription
description: 把 Clash/Mihomo 系 VPN 订阅配置自动适配公司内网：注入 fake-ip-filter、nameserver-policy、DIRECT 规则与 TUN 路由排除，兼容项主防线是代理 GUI 的覆写脚本（磁盘注入仅为兜底，GUI 每次启动都会重新拉取订阅）。方法论层与环境实例层分离：陌生环境首次运行必须先走「适配模式」探测生成 env.local.yaml，再执行收敛。当用户更新 VPN 订阅、开关代理后打不开公司内网、要求适配/检查 Clash 订阅规则时使用。
---

# 内网订阅适配（通用方法论 + 环境实例层）

本 skill 解决一类通用问题：**用户靠 Clash/Mihomo 系代理访问公司内网，订阅更新会反复冲掉内网兼容配置**。skill 分两层：

- **方法论层（本文件正文）**：领域不变量——三条破坏线、兼容项五件套、覆写主防线、写者竞争分析、分层验收。任何环境通用，禁止修改为环境特定内容。
- **环境实例层（`env.local.yaml`，与本文件同目录）**：本机/本公司的全部环境取值——域名、内网 DNS、网段、认证网关、文件路径、端口。**本文件正文与 `scripts/*` 禁止硬编码任何环境值**，一律从 env 文件读取。

## 适用边界与适配模式（元规则，最高优先）

1. **适用范围**：Clash/Mihomo 系内核（FlClash、ClashX、Clash Verge、mihomo-party 等 GUI，或裸 mihomo/clash 进程）。识别特征：`/Applications` 下存在上述 GUI；数据目录含订阅 yaml（block-style，顶层有 `proxies:`/`rules:`/`dns:`）。
2. **适配模式（陌生环境首次运行必走）**：若 `env.local.yaml` 不存在，或其中必填项（`domain_suffix`/`intranet_dns`/`tun_exclude_cidrs`）缺失或含 `TODO`，**禁止直接执行任何探测/注入**。流程：
   - 运行 `python3 <skill目录>/scripts/detect_env.py` 自动探测（网络服务、DHCP DNS、GUI、订阅目录、内核 DNS 端口、fake-ip 网段）；
   - 无法自动探测的公司标识（`domain_suffix`、`auth_gateway_url`、`probe_domain`、`probe_ip`）**询问用户**后用 `--set k=v` 注入；
   - 生成 `env.local.yaml` 草稿并向用户展示，确认后落盘；
   - 必要时运行一次 `patch_vpn_rule.py --check` 验证环境文件可用（退出码 2 = 环境文件问题）。
3. **不适用声明**：非 Clash 系（Surge、Quantumult X、公司自带 VPN 客户端等）**本 skill 不覆盖**，如实告知用户需另行研究，禁止硬套方法论输出误导性结论。
4. 环境参数的「写者」只有两个：适配模式（生成/更新 env 文件）与用户手工编辑。日常收敛任务**不改写** env 文件。

## 环境实例层字段（env.local.yaml）

| 字段 | 含义 | 生成方式 |
|---|---|---|
| `domain_suffix` | 公司内网主域（兼容项以 `+.<domain_suffix>` 覆盖根域及任意层级子域） | 问用户 |
| `probe_domain` / `probe_ip` | 内网代表性域名与其 IP（解析/链路验证） | 问用户 |
| `auth_gateway_url` | 内网认证网关（端到端探测；HTTP 可达即算已通过验证，无需凭据） | 问用户 |
| `intranet_dns` | 内网 DNS 列表（通常 = DHCP 下发值） | 自动探测 |
| `tun_exclude_cidrs` | TUN 路由排除网段（通常 = RFC1918 三网段） | 默认 RFC1918 |
| `clash.profiles_dir` / `runtime_config` / `app_database` / `app_plist` | GUI 的订阅目录 / 运行时合并配置 / 元数据库 / 偏好 plist | 自动探测 |
| `clash.core_dns_port` | 内核 DNS 监听端口（运行时金标准探测用） | 自动探测（失败则问用户） |
| `clash.fakeip_prefix` | fake-ip（代理假 IP）网段前缀，用于判定「解析被内核接管」 | 自动探测 |
| `os.network_service` | `networksetup` 的网络服务名 | 自动探测 |

下文所有 `<角度>` 占位符在执行时由上述字段取值代入；示例值仅作展示。

## 领域不变量一：三条破坏线（写者竞争，任何环境都存在）

兼容配置反复失效的根因是**同一个系统状态位有多个写者**。任何 Clash 系 GUI 环境都会遇到以下三条，排查时逐条核实、分开修：

1. **订阅自动更新**：GUI 按订阅的 auto-update 设置定时重新拉取，覆盖磁盘订阅文件。对策：提醒用户在 GUI 关闭该订阅的自动更新（自动任务只读检查、禁止写 GUI 数据库）。
2. **GUI 运行时写者覆盖系统级设置**：GUI 每次启动/开关虚拟网卡/重开系统代理时，用它自己存储的偏好（macOS 上是 plist）覆盖系统 DNS 与代理绕过列表。对策：让用户在 GUI 设置中关闭「自动设置系统 DNS」类选项；收敛任务每日修复系统设置漂移。
3. **GUI 启动即重新拉取订阅**（无开关可关）：磁盘注入必被冲。**因此兼容项主防线是 GUI 的覆写机制**（见下），磁盘注入（`--check`）只是兜底；磁盘 `--check=1` 属常态，不是紧急事件。

## 领域不变量二：内网兼容五件套（方法论）

对订阅 yaml（以及覆写脚本）注入/确保：

1. `dns.fake-ip-filter` 含 `+.<domain_suffix>`（并清理旧的无效写法 `DOMAIN-SUFFIX,<domain_suffix>,real-ip`）；
2. `dns.nameserver-policy` 的 `+.<domain_suffix>` → `<intranet_dns>` 列表（清理旧的一至三级静态键 `*.<d>`/`*.*.<d>`/`*.*.*.<d>`）；
3. 订阅配置了 `direct-nameserver` 时，`dns.direct-nameserver-follow-policy` 必须为 `true`（防止 DIRECT 流量跳过 nameserver-policy 去问公网 DNS）；
4. `rules` 顶部第一条为 `DOMAIN-SUFFIX,<domain_suffix>,DIRECT`（保留原缩进）；
5. `tun.route-exclude-address` 含 `<tun_exclude_cidrs>`（让内网网段绕过虚拟网卡直连物理网卡；订阅无 `tun:` 段时补最小段，不强行写 `enable: true`）。

## 领域不变量三：覆写脚本（兼容项主防线）

GUI 的覆写（Override）在「每次拉取后生成运行时配置」时执行，**天然免疫破坏线 3**。引导用户在 GUI 覆写功能中添加 JS 脚本（以下为模板，`<domain_suffix>`/`<intranet_dns>`/`<tun_exclude_cidrs>` 按 env 代入），并对每个订阅启用：

```javascript
function main(config) {
  config.rules = ["DOMAIN-SUFFIX,<domain_suffix>,DIRECT", ...(config.rules || [])];
  const dns = (config.dns = config.dns || {});
  dns["fake-ip-filter"] = [...new Set([...(dns["fake-ip-filter"] || []), "+.<domain_suffix>"])];
  dns["nameserver-policy"] = Object.assign({}, dns["nameserver-policy"], {
    "+.<domain_suffix>": <intranet_dns>
  });
  dns["direct-nameserver-follow-policy"] = true;
  const tun = (config.tun = config.tun || {});
  tun["route-exclude-address"] = [...new Set([...(tun["route-exclude-address"] || []),
    ...<tun_exclude_cidrs>])];
  return config;
}
```

**覆写生效金标准**：GUI 重启后，`dig +short @127.0.0.1 -p <core_dns_port> <probe_domain>` 返回 `<probe_ip>`（真实内网 IP）。返回 fake-ip 前缀地址 = 覆写未装/未启用/内核未重载。

## 日常操作流程（每日收敛任务按此执行）

脚本：`scripts/patch_vpn_rule.py "<profiles_dir>/<订阅>.yaml" --check`（退出码 0=已兼容；1=需注入；2=文件/环境/格式问题）。注入自动生成 `.bak-<时间戳>` 备份并经 PyYAML 校验。

**先盘点状态位，再分流，不盲目注入**（各命令的取值一律读 env 文件代入）：

| # | 状态位 | 期望 | 典型写者 | 检查/修复 |
|---|---|---|---|---|
| 1 | 系统 DNS | 空 = 跟随 DHCP（即内网 DNS） | GUI 的「自动设置系统 DNS」；用户手动 | `networksetup -getdnsservers "<network_service>"`；为公网 IP 则 `networksetup -setdnsservers "<network_service>" "empty"` 修复复验 |
| 2 | 系统代理绕过域名 | 含 `*.<domain_suffix>` | GUI 重开系统代理时按其 plist 覆盖 | `networksetup -getproxybypassdomains "<network_service>"`；缺则保留原列表追加 |
| 3 | 订阅五件套（磁盘兜底） | 全部注入 | 订阅刷新 / GUI 启动拉取（破坏线 3） | `patch_vpn_rule.py --check`；`=1` 时注入并复检 |
| 4 | TUN 路由排除 | 到 `probe_ip` 走物理网卡 | 订阅被覆盖后未重载 | `route -n get <probe_ip> | grep interface` |
| 5 | 内网 DNS 存活 | `intranet_dns[0]` 可解析 `probe_domain` | DNS 服务器自身故障 | `dig +short @<intranet_dns[0]> <probe_domain>`；不通时如实汇报，不乱修本机 |
| 6 | 订阅自动更新开关 | 全部关闭 | 用户添加订阅时被 GUI 默认勾选 | 只读查 GUI 数据库/设置；开启时仅提醒用户去 GUI 关闭，**禁止直接写 GUI 数据库/偏好文件**（运行中写入会被内存态回写覆盖） |
| 7 | 覆写脚本生效（运行时金标准·主防线） | 内核 DNS 对 `probe_domain` 返回 `probe_ip` | 仅用户在 GUI 覆写功能中配置 | 状态位 7 金标准命令；返回 fake-ip = 覆写未装/未启用/内核未重载 |

### 端到端探测

```bash
# A. 内网认证网关可达性（HTTP 探测即算已通过内网验证）
curl -s -o /dev/null -w "%{http_code}\n" --max-time 8 <auth_gateway_url>
# B. 内核 DNS 是否返回真实内网 IP（fake-ip 前缀地址 = 兼容项未生效）
dig +short @127.0.0.1 -p <core_dns_port> <probe_domain>
# C. 路由是否绕过虚拟网卡（应为物理网卡接口，非 utun*）
route -n get <probe_ip> | grep interface
```

### 分流表（结合状态位判定，只修对应层）

| 现象 | 判定 | 动作 |
|---|---|---|
| `--check=1` | 订阅被拉取覆盖（**常态**） | 兜底注入 + 复检；运行时兼容看状态位 7 |
| 状态位 7 返回 fake-ip | 覆写未装/未启用/内核未重载 | 提醒检查 GUI 覆写并重选配置卡片；磁盘注入照常兜底 |
| `--check=0` 但 C 走 `utun*` | 配置已兼容、运行时未重载 | **不要重复注入**，只提醒重选配置卡片/重启 GUI |
| 各状态位正常但 A 不通 | 内网认证/网关问题 | **不要动任何配置**，提示用户手动完成内网验证登录 |
| 状态位 1 被写坏且已修复 | GUI 写者覆盖系统 DNS | 汇报「GUI 重启写坏了系统 DNS，已恢复 DHCP」，这不是订阅问题 |

### 因果红线

- 「认证网关 A 能通」≠「订阅兼容」：物理内网里不经代理也可能通，不能因此跳过 `--check`。
- 「A 不通」≠「需要注入」：可能是认证过期、代理未连接、节点故障，注入解决不了。
- 注入唯一能修的是「订阅更新覆盖兼容项」，这件事只由 `--check` 退出码判定。
- **验收重心在运行时不在磁盘**：GUI 启动即拉取订阅使磁盘 `--check=1` 成为常态（兜底注入即可），真正判定兼容性的是状态位 7 运行时金标准（内核 DNS 返回真实内网 IP）与实际连通。

### 分层验收与人话汇报

- 分层通过表（自底向上，坏哪层修哪层，禁止跳层下结论）：链路（`curl --noproxy "*" http://<probe_ip>/`）→ 解析（系统 `dig <probe_domain>`）→ 代理/路由（状态位 2/4）→ 认证（A 探测 200）。每层留证据。
- 命令行 200 只是诊断通过，**最终验收以用户浏览器为准**：汇报末尾固定提醒「浏览器请用无痕窗口复核；若命令行通而浏览器不通，排查浏览器缓存与『安全 DNS』设置」。
- 汇报第一行必须是 `[OK] …` 或 `[故障] 能/不能用 + 一句话人话原因 + 用户需做的一个动作`；黑话（TUN/虚拟网卡抓包、fake-ip/代理假 IP、直连、覆写）首次出现带括号解释。

### 正确顺序（重要）

**同步 → 注入 → 重载**。GUI 的「同步/刷新」会整个覆盖订阅文件，先注入必被冲；重载（重选配置卡片或重启 GUI）让内核重读磁盘文件，不会冲掉注入。新环境建议直接装覆写脚本，使「同步后」兼容项自动存在。

## 注意

- `patch_vpn_rule.py` 幂等：重复执行不产生重复条目，写盘前强制 PyYAML 校验并核对 `proxies` 数量不变。
- 不要手改订阅的 `proxies` / `proxy-groups` 段——订阅更新冲掉的就是那部分，也不是兼容项所在。
- 路径含空格必须加双引号。
- **禁止硬编码环境值**：SKILL.md 与 scripts/* 出现的具体域名/IP/端口只能以示例或 env 占位形式存在；新增环境相关能力时，一律先扩展 env.local.yaml 字段。
