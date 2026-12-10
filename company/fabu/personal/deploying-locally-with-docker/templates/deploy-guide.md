# <工程名> 本地 Docker 部署手册（机器 B：<操作系统>）

目标：在机器 B 上用 Docker 跑 <工程名> 的 <场景/实例>，端口 <端口>，供机器 A 上的 <消费者> 通过内网访问。
本文自包含。Linux 命令在 <WSL 的 Ubuntu 终端 / 终端> 执行，<PowerShell> 命令单独标注。

---

## 总览：六个阶段

```mermaid
flowchart LR
    S1["阶段 1 环境准备<br/><在哪做>：<要装什么>"]
    S2["阶段 2 拉取代码<br/>git clone (+ git lfs pull / submodule)<br/>→ <仓库路径>"]
    S3["阶段 3 准备数据与依赖<br/><数据文件 / .env / 中间件可达>"]
    S4["阶段 4 构建镜像<br/><构建命令><br/>→ <镜像名>"]
    S5["阶段 5 运行容器<br/>docker run -p <端口>:<端口><br/>→ 容器 <容器名>"]
    S6["阶段 6 打通访问<br/>B：防火墙 + IP；A：<配置项> 指向 B"]
    S1 --> S2 --> S3 --> S4 --> S5 --> S6
```
一次性阶段：1、3。每次代码/数据更新重做：2 → 4 → 5。

```mermaid
flowchart TB
    subgraph A["机器 A"]
        C["<消费者><br/><配置项>=&lt;B_IP&gt;:<端口>"]
    end
    subgraph B["机器 B"]
        NIC["网卡 IP 192.168.x.x"] --> FW["防火墙 入站 <端口>"] --> PF["Docker 端口转发"]
        subgraph CT["容器 <容器名>（镜像 <镜像名>）"]
            BIN["<启动进程> 监听 0.0.0.0:<端口>"]
            DATA["<容器内数据路径>"]
        end
        SRC["<仓库路径><br/>源码 + 数据"] -- "docker build 烧进镜像" --> DATA
        PF --> BIN
    end
    C -- "<协议>" --> NIC
```

铁律：
1. <数据烧进镜像 → 数据变了必须重建镜像并重建容器 / 数据通过 volume 挂载 → 改文件后重启容器即可>
2. A 连的是 B 的 <网卡 IP>，不是 WSL/容器的 172.x。

---

## 阶段 1：环境准备（一次性）
<按 B 机操作系统写；Windows 直接套 references/windows-docker-desktop.md 的必做设置，每项：命令 + 应看到什么>

## 阶段 2：拉取代码
### 2.1 首次 clone
```bash
git clone -b <分支> <仓库地址> <仓库路径>
cd <仓库路径> && <git lfs pull / git submodule update --init --recursive>
```
验证：`git log --oneline -1`；<LFS：file <某 .so> 含 ELF>；`md5sum <关键数据文件>` 与 A 侧一致。
### 2.2 更新后同步
```bash
git fetch origin && git checkout <分支> && git reset --hard origin/<分支> && <lfs/submodule>
```
之后必须重做阶段 4、5。
### 2.3 只替换一个数据文件（未推送时）
`cp <A 传来的文件> <仓库内路径>` → `md5sum` 一致 → 阶段 4、5。

## 阶段 3：准备数据与依赖（一次性）
<按工程三选填，不适用的删掉>
- 数据文件：
```bash
<下载命令>
md5sum <文件>      # 应为 <md5>
```
- 配置文件（`.env` 等，不入库/不进镜像）：放到 `<路径>`，来源 <A 机拷贝/模板填写>；密钥不写进手册。
- 外部中间件（DB/Redis/MQ/配置中心）：<直连现有环境 → 从 B 机验证可达：`nc -zv <host> <port>` 或 `curl`；/ B 机另起 → docker compose 命令>。

## 阶段 4：构建镜像
### 4.1 构建
```bash
<编译命令（宿主机先出 jar/二进制的工程才有，如 mvn -pl <模块> -am package -DskipTests）>
<构建命令>
```
脚本做的事：<3–4 条，对照日志>。镜像名：`<镜像名>`。耗时：<首次/增量>。
### 4.2 验证镜像内容
```bash
docker images <镜像仓库名>
docker run --rm --entrypoint sh <镜像名> -c '<md5sum 数据文件; ls 数据目录; env | grep <关键 ENV>>'
```
应看到：<md5 一致、文件存在、ENV 正确>。

## 阶段 5：运行容器
### 5.1 创建并启动
```bash
docker rm -f <容器名> 2>/dev/null
docker run -d --name <容器名> --restart unless-stopped -p <端口>:<端口> <-e ...> <镜像名>
```
| 参数 | 作用 |
|---|---|
| ... | ... |
镜像重建后容器不会自动更新，必须重新执行上面两条。
### 5.2 验证
```bash
docker ps --filter name=<容器名>          # PORTS 0.0.0.0:<端口>->...，STATUS Up
docker logs <容器名> 2>&1 | tail -20      # 无 Traceback/Error
docker exec <容器名> <健康检查命令>       # <预期输出>
```
### 5.3 日常命令
`docker ps -a` / `docker logs --since 10m` / `docker stop|start` / `docker exec <容器名> md5sum <数据文件>`

## 阶段 6：打通访问
### 6.1 B 放行端口
<Windows：New-NetFirewallRule ... -Profile Any / Linux：ufw>
### 6.2 B 本机验证
<Test-NetConnection localhost -Port <端口> True；规则存在；ipconfig 取 IPv4>
### 6.3 A 侧连接
```bash
python3 -c 'import socket;s=socket.socket();s.settimeout(3);s.connect(("<B_IP>",<端口>));print("ok")'
```
改 <A 侧配置文件> 的 `<配置项>=<B_IP>:<端口>`，重启 <A 侧服务>。

---

## 日常更新流程
```mermaid
flowchart TB
    Q{什么变了？}
    Q -- "代码/数据（已推送）" --> A1["2.2"] --> B1["4.1"]
    Q -- "单个数据文件" --> A2["2.3"] --> B1
    Q -- "<外部数据>版本" --> A3["3"] --> B1
    Q -- "B 的 IP" --> A4["6.2 → 6.3"]
    Q -- "B 开机" --> A5["无需操作"]
    B1 --> B2["4.2"] --> B3["5.1"] --> B4["5.2"]
```

## 故障排查
### A 报连接超时
```mermaid
flowchart TB
    S["A 连 &lt;B_IP&gt;:<端口> 超时"] --> T1{"B 本机 Test-NetConnection localhost True？"}
    T1 -- False --> T2{"docker ps 容器 Up？"}
    T2 -- 否 --> F1["5.1 重新 run，看 logs"]
    T2 -- 是 --> T3{"docker info = Docker Desktop？"}
    T3 -- 否 --> F2["卸载原生 docker，重建"]
    T3 -- 是 --> F3["重启 Docker Desktop"]
    T1 -- True --> T4{"防火墙规则存在且 Enabled？"}
    T4 -- 否 --> F4["6.1 重建规则"]
    T4 -- 是 --> T5{"ipconfig IP 与 A 配置一致？"}
    T5 -- 否 --> F5["6.3 改配置"]
    T5 -- 是 --> F6["不在同一内网：A 关 VPN"]
```
### 故障对照表
| 现象 | 阶段 | 处理 |
|---|---|---|
| <从 SKILL.md 常见坑速查里挑适用的，加工程特有的> | | |
