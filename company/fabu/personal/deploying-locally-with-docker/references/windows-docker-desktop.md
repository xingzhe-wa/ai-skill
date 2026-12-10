# B 机为 Windows 时的环境事实（跨工程通用）

## 分层

```
A 机 ──▶ Windows 网卡 IP（192.168.x.x，ipconfig）──▶ Windows 防火墙 ──▶ Docker Desktop 端口转发
      ──▶ WSL2 虚拟机（Ubuntu，172.x）──▶ Docker 引擎（Desktop 提供）──▶ 容器（172.17.x）
```
- A 机只连 **Windows 网卡 IP**；WSL 的 172.x 与容器的 172.17.x 都不可达。
- `-p <端口>:<端口>` 由 Docker Desktop 发布到 Windows 的 `0.0.0.0`，前提是容器跑在 **Desktop 的引擎**上。
- Windows 防火墙对未放行端口**静默丢包**，A 侧永远是 `connection timed out`，与"容器没起"表现相同 → 先在 B 本机 `Test-NetConnection localhost -Port <端口>`。

## 必做设置

| 项 | 命令/位置 | 目的 |
|---|---|---|
| WSL2 + Ubuntu | `wsl --install -d Ubuntu-22.04`；`wsl --set-default-version 2`；`wsl -l -v` VERSION=2 | 跑 bash 脚本与 Linux 工具链 |
| WSL 内存 | `C:\Users\<你>\.wslconfig`：`[wsl2] memory=12GB swap=8GB`，`wsl --shutdown` | 构建不被 OOM kill |
| Docker Desktop | General: WSL2 engine；Resources → WSL integration 打开该发行版；Docker Engine 加 `insecure-registries` | Ubuntu 里有 docker 命令；能拉私有 HTTP 仓库 |
| 单一引擎 | `docker info | grep "Operating System"` = `Docker Desktop`；`dpkg -l | grep -E "^ii +(docker|containerd|runc)"` 无输出 | 避免 WSL 内原生 docker 抢 socket、端口不发布 |
| hosts | `C:\Windows\System32\drivers\etc\hosts` 写内网域名；`wsl --shutdown` 后 `getent hosts <域名>` | 代理软件 fake-ip（198.18.x.x）会劫持内网域名 |
| git | `git lfs install`；`core.autocrlf false`；`core.eol lf`；仓库放 `~/`，不放 `/mnt/c` | LFS 二进制、行尾、速度 |
| 防火墙 | `New-NetFirewallRule -DisplayName "<名>" -Direction Inbound -Protocol TCP -LocalPort <端口> -Action Allow -Profile Any` | `-Profile Any` 必带（公司网可能是 Public） |
| 找文件 | 资源管理器 `\\wsl$\Ubuntu-22.04\home\<用户>\<仓库>` | 仓库不在 C 盘普通目录 |

## 卸载 WSL 内原生 docker（只保留 Desktop）

```bash
sudo systemctl disable --now docker docker.socket containerd
sudo apt-get purge -y docker.io docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin docker-compose runc
sudo apt-get autoremove -y
sudo rm -rf /var/lib/docker /var/lib/containerd /etc/docker /etc/apt/sources.list.d/docker.list
```
然后 `wsl --shutdown`，重启 Docker Desktop，确认 WSL integration 仍打开。原生引擎里的镜像/容器随之丢失，需重建。

## 超时排查顺序（B 由内向外）

1. Ubuntu：`docker ps --filter name=<容器>` Up 且 PORTS 为 `0.0.0.0:<端口>->...`
2. Ubuntu：`docker exec <容器> <健康检查命令>`
3. PowerShell：`Test-NetConnection localhost -Port <端口>` True
4. PowerShell：`Get-NetFirewallRule -DisplayName "<名>"` 存在且 Enabled
5. PowerShell：`ipconfig` 的 IPv4 与 A 侧配置一致
6. A 机：`python3 -c 'import socket;s=socket.socket();s.settimeout(3);s.connect(("<B_IP>",<端口>));print("ok")'`（Mac 的 `nc -z` 有误报）
