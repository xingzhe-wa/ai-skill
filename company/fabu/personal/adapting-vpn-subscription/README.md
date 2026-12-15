# adapting-vpn-subscription — Clash 系 VPN 订阅内网适配 Skill

把 Clash/Mihomo 系代理的订阅配置自动适配公司内网:注入 fake-ip-filter、nameserver-policy、
DIRECT 规则与 TUN 路由排除,兼容项主防线是代理 GUI 的**覆写脚本**(磁盘注入仅为兜底——
GUI 每次启动都会重新拉取订阅,磁盘注入必被冲)。

## 适用范围

- ✅ Clash/Mihomo 系内核:FlClash、ClashX、Clash Verge、mihomo-party、裸 mihomo 等,macOS
- ❌ 非 Clash 系(Surge、Quantumult X、公司自带 VPN 客户端)不覆盖,请勿硬套

## 安装

把整个 `adapting-vpn-subscription/` 目录放进你的 agent 的 skills 目录(不同 agent 目录不同:
`~/.claude/skills/`、`~/.gemini/config/skills/`、`~/.dsh/skills/`、`~/.codex/skills/` 等),
然后对 agent 说一句:

> 把我的 VPN 订阅适配公司内网(走 adapting-vpn-subscription skill)

也可以不安装,直接让 agent 读本目录的 `SKILL.md` 按文档执行。

依赖:Python 3.10+ 与 PyYAML(`pip install pyyaml`)。macOS(用到 networksetup/ipconfig/route)。

## 首次使用:适配模式(重要)

本 skill **不含任何公司环境值**。新环境首次运行时,agent 会自动走「适配模式」:

1. 运行 `scripts/detect_env.py` 自动探测(网络服务、DHCP DNS、GUI 应用、订阅目录、
   内核 DNS 端口、fake-ip 网段);
2. **询问你三个公司标识**:公司内网主域(如 `corp.example.com`)、内网认证网关地址
   (如 `http://net.corp.example.com:8887/`)、一个内网代表域名及其 IP;
3. 生成 `env.local.yaml` 并与你确认后落盘;
4. 之后所有检查/注入/验收都从该文件取值。

`env.local.yaml` 属于你的机器环境,请勿外传;分享或备份本 skill 时只带走
`SKILL.md`、`scripts/` 与 `env.example.yaml`。

## 首次配置完成后,建议做两件事(一次性)

1. **在代理 GUI 的「覆写」功能中添加脚本并启用**(主防线):让兼容项在每次订阅拉取后
   自动存在。脚本模板见 `SKILL.md` 的「领域不变量三:覆写脚本」,把占位符替换为
   `env.local.yaml` 中的值即可;
2. **关闭 GUI 的「自动设置系统 DNS」类选项**与订阅的「自动更新」(三条破坏线之二)。

## 三条破坏线(为什么你的内网会「时好时坏」)

同一个系统状态位被多个程序写(写者竞争),任何 Clash 系 GUI 环境都存在:

1. 订阅「自动更新」定时拉取 → 冲掉磁盘订阅文件里的兼容项;
2. GUI 每次启动/开关虚拟网卡 → 重写系统 DNS、按自己的列表覆盖系统代理绕过域名;
3. GUI **每次启动都重新拉取订阅**(无开关可关)→ 磁盘注入必被冲 → 所以主防线是覆写脚本。

## 文件清单

| 文件 | 说明 |
|---|---|
| `SKILL.md` | 方法论层(通用,零硬编码):适配模式元规则、三条破坏线、五件套、覆写模板、状态位收敛、分层验收 |
| `env.example.yaml` | 环境实例层模板(复制为 `env.local.yaml` 使用) |
| `scripts/detect_env.py` | 适配模式探测,生成 env.local.yaml 草稿 |
| `scripts/patch_vpn_rule.py` | 五件套幂等注入与检查(`--check`),从 env.local.yaml 取值 |
