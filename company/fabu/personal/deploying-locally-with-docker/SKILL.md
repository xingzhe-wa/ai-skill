---
name: deploying-locally-with-docker
description: Use when a project under /Users/wa/fabu/code must be built into a Docker image and run on a local/self-test machine (often a Windows box with Docker Desktop + WSL2) so another machine can connect to it — including writing or refreshing the step-by-step deployment guide, and when the user reports "connection timed out", "找不到脚本", "数据改了没生效", "invalid ELF header" during such a setup.
---

# 本地 Docker 部署自测（跨工程通用）

## Overview

不同工程的 Dockerfile、构建脚本、数据文件位置都不一样，但**本地部署自测的流程是固定的六个阶段**：
环境准备 → 拉取代码 → 准备数据与依赖 → 构建镜像 → 运行容器 → 打通访问。
本 skill 做两件事：(1) 先按固定清单侦察目标工程，填出"工程画像"；(2) 用画像填模板，产出一份**自包含、按阶段、每步带验证**的部署手册，并按手册陪用户走通。

## When to use

- 用户要在本机/第二台机器（B 机）用 Docker 跑某个工程，供另一台机器（A 机）的服务连接。
- 用户要一份"每一步都搞明白"的部署文档，或旧文档要重写。
- 部署过程中报错：连接超时、脚本找不到、镜像里数据没更新、LFS 指针、CRLF、OOM、镜像仓库 HTTPS 错误。

不适用：生产/K8s 发布（走各工程 CI 与 fabu-deploy），只改代码不涉及镜像。

## 流程

### 第 1 步：侦察工程，填"工程画像"

按 [references/project-recon.md](references/project-recon.md) 的清单读 Dockerfile、构建脚本、Makefile、CI、运行配置，填出画像表（构建入口、烧进镜像的数据、运行时路径、端口、环境变量、配置注入方式、外部中间件、多模块/多镜像、健康检查、构建期网络依赖、LFS/子模块、镜像命名）。
**规则**：每一项都要有 `文件:行` 证据；查不到写"未找到"，不猜。可派只读子代理做，但画像表由你复核。
已有画像直接复用：[references/hdmap_service.md](references/hdmap_service.md)（数据烧进镜像型，已实测）、[references/fms-server.md](references/fms-server.md)（Java 宿主编译 + `.env` 注入 + 多模块型，侦察初版）。

### 第 2 步：确认部署拓扑

问清或从上下文确认：B 机操作系统（Windows 走 [references/windows-docker-desktop.md](references/windows-docker-desktop.md)）、A 机是谁连、走哪个端口、A 侧要改哪个配置项指向 B。
- 多模块仓：只为 A 机要连的服务写手册，其余服务一张表带过。
- 服务依赖 DB/Redis/MQ/配置中心：先定"B 机直连现有环境"还是"B 机另起"，写进阶段 3；直连的要在阶段 3 加可达性验证命令。

### 第 3 步：用模板写手册

复制 [templates/deploy-guide.md](templates/deploy-guide.md)，把画像填进去。手册硬性要求：
- **自包含**：不引用其他文档、不带其他文件的路径依赖。
- **只写六阶段要用的命令**，每条命令后写"应该看到什么"；不写原理科普、不写无关的诊断命令。
- 数据烧进镜像的工程，必须在"日常更新流程"里写清：数据变了 → 重建镜像 → 删容器重建；配置走宿主 `.env`/挂载的工程，写清改配置只需重启容器。
- 宿主机先编译再 COPY 的工程（Java 等），阶段 4 先写编译命令再写 `docker build`。
- 图用 mermaid（总览、结构、更新流程、超时排查）；不要引入额外绘图工具链。
- 中文；命令、路径、标识符原样。
- 手册放在 `/Users/wa/fabu/code/change-summaries/<改动集>/` 下，命名 `<改动集>-docker-deploy-guide.md`，不新建分支、不提交。

### 第 4 步：陪用户走通，按阶段定位问题

每个阶段只认该阶段的验证命令输出。用户报错时先判断落在哪个阶段（见模板故障对照表），不要跨阶段猜。
连接超时永远按"B 本机 → 防火墙 → IP → 同网段"顺序，从 B 侧由内向外。

## 硬性约束

- 不在用户机器上执行部署命令（B 机不在本机），只给命令和预期输出；本机能做的只有：探测端口、生成文件、核对 md5。
- 用户说"同一需求"就不新开分支；文档并入原改动集目录。
- 涉及安装本机工具（brew 等）先说明再装。

## 常见坑速查（跨工程通用）

| 现象 | 根因 | 处置 |
|---|---|---|
| A 连 B 超时，B 本机 `Test-NetConnection localhost` 也 False | 容器没起 / 跑在 WSL 内原生 docker 上，端口没发布到 Windows | 只保留 Docker Desktop 引擎，卸载 apt 装的 docker，重建容器 |
| B 本机 True，A 超时 | Windows 防火墙静默丢包 / IP 变了 / 不在同一网段 | 防火墙规则带 `-Profile Any`；`ipconfig` 对 IP；A 关 VPN |
| 数据改了，前端没变化 | 数据烧在镜像里，只重启了容器 | 重建镜像 → `docker rm -f` → `docker run`；进容器 `md5sum` 核对 |
| `invalid ELF header` | LFS 指针文件 | `git lfs pull`，`file` 看到 `ELF 64-bit` |
| `$'\r': command not found` | CRLF | `core.autocrlf false`，`sed -i 's/\r$//'` |
| `Killed` / exit 137 | WSL 内存 | `.wslconfig` 调 memory |
| 域名解析成 `198.18.x.x` | 代理 fake-ip | Windows hosts 写死内网域名 |
| `HTTP response to HTTPS client` | 私有镜像仓无 HTTPS | Docker Engine `insecure-registries` |
| Windows 里找不到脚本 | 仓库在 WSL 文件系统 | `\\wsl$\<发行版>\home\<用户>\...` |
