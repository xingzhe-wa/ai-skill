# 工程画像：psa-ahtfms/fms-server（2026-09-17，侦察初版，未实测部署）

> 由 skill 侦察流程产出，证据列为 `文件:行`；标"未找到/待确认"的项在动手前必须补查。以 fms-system 为样本，其余模块 Dockerfile 结构相同。


> 本次侦察范围：只读，未执行 docker / git checkout。用时/工具调用数在 skill 要求的预算内（约 10 分钟、26 次工具调用）。
> 本工程是**多模块 Spring Cloud 单体仓**，`pom.xml` 的 `<module>` 实际只有 7 个：`fms-common fms-core fms-gateway fms-diagnostic fms-system fms-recorder fms-jobflow`（`fms-data` 目录下也有 Dockerfile，但未出现在根 `pom.xml` 的 `<modules>` 里，独立于主构建，本次未深入）。6 个模块各自有 `Dockerfile`（`fms-common`/`fms-core` 无主类不打镜像）。
> 下面的"工程画像"以 **`fms-system`**（端口 17003，核心业务服务）为侦察样本代表，其余 `fms-gateway`（17001）/`fms-diagnostic`（17004）/`fms-jobflow`（17005 + gRPC 30202）/`fms-recorder` 的 `Dockerfile` 结构与 `fms-system` **完全一致**（同一基础镜像、同样的多阶段 COPY、同样的 ENTRYPOINT 模板），只是模块名/端口/是否连 ClickHouse 不同——若要单独给某个服务写完整手册，重复本画像的侦察方法即可，不必重新摸索构建方式。

## 工程画像表（照抄 project-recon.md 填写，样本模块：fms-system）

| 项 | 内容 | 证据 |
|---|---|---|
| 构建入口 | 两步：① `mvn clean package -pl fms-system -am -DskipTests` 先在**本机**（不是容器内）产出 `fms-system/target/fms-system.jar`；② `docker build`（或等价的 `mvn docker:build`）用 `fms-system/Dockerfile`，**直接 COPY 这个已构建好的 jar**，不在 Dockerfile 内部编译源码。即 Docker 构建强依赖"先在宿主机装好 JDK17+Maven 并能访问私服"这一步 | `fms-system/Dockerfile:5`（`COPY ./target/fms-system.jar app.jar`）；`fms-system/pom.xml:112-126`（docker-maven-plugin resources 指向 `${project.build.directory}/${project.build.finalName}.jar`） |
| 备用构建入口（CI 用，本地不适用） | `ci/Dockerfile` 只是"能跑 maven+docker CLI 的 CI 构建镜像"本身，不是给 fms-system 用的应用 Dockerfile；`scripts/build-docker.sh` 硬编码只处理 `fms-system` 一个模块，走 `mvn clean package docker:build -pl fms-system` + `mvn docker:push` | `ci/Dockerfile:1-6`；`scripts/build-docker.sh:1-25` |
| 镜像命名规则 | `${docker.registry.url}:5000/psa/${project.artifactId}:${docker.image.tag}`，即本地示例 `docker.fabu.ai:5000/psa/fms-system:<8位commitID或自定>` | `pom.xml:53-56`（父 POM 属性）；`fms-system/pom.xml:115` |
| 烧进镜像的目录 | `builder` 阶段只做一件事：把宿主机已产出的 fat jar 用 `layertools` 拆成 4 层；最终镜像 `COPY --from=builder` 4 层（dependencies / spring-boot-loader / snapshot-dependencies / application）到容器根目录 `/`。**没有数据文件被烧进镜像**，只有代码/依赖 jar | `fms-system/Dockerfile:1-16` |
| 运行时是否可挂载覆盖数据 | 无数据卷；配置来自根目录 `.env`（宿主机文件，容器内 main() 用 `dotenv-java` 读取并 `System.setProperty` 注入），本地自测必须把 `.env` 一起交给容器，未找到官方"挂载 `.env` 到容器"的现成 `docker run -v` 示例——需自行加 `-v <本机.env路径>:/.env`（**不确定容器内工作目录是否为 `/`，需要在阶段5验证时确认 dotenv 是否真的读到**） | CLAUDE.md（工程自带说明）"所有业务服务的 main() 会在启动时读取项目根目录下的 `.env`" |
| 运行时数据路径 | 日志写 `/logs`（已在 Dockerfile 里建好目录并 `chown 2001:2001`） | `fms-system/Dockerfile:18` |
| 端口 | `server.port: 17003`；`management.endpoints.web.exposure.include: "*"`，**没有单独的 management.server.port**，即 actuator 健康检查也在 17003 上；Dockerfile 里**没有 `EXPOSE`** 指令 | `fms-system/src/main/resources/application.yml:1-12` |
| 环境变量 | 运行期通过 `.env`（未 `docker run -e`，而是宿主 `.env` 文件）注入：`ORACLE_URL/ORACLE_USERNAME/ORACLE_PASSWORD`、`CLICKHOUSE_URL/...`、`REDIS_CLUSTER_NODES/REDIS_PASSWORD`、`SOLACE_HTMS_*`、`SOLACE_NS_*`、`GRPC_HDMAP_URL/GRPC_ROUTING_URL/GRPC_SCHEDULE_URL`、`FEIGN_JOBFLOW_URL`、`LDAP_URL/LDAP_USERNAME/LDAP_PASSWORD/LDAP_BASE/LDAP_TYPE`，以及大量 `SOLACE_TOPIC_*`（约 30+ 个）；Dockerfile 内唯一 `ENV` 是 `HOME=/tmp`；启动命令里引用了 `$PARAMS`（JVM 参数），**本仓库内未找到 `PARAMS` 的赋值来源**（大概率来自 k8s Deployment 的 env，本地 `docker run` 需自行给一个，可留空） | `.env:4-79`（变量名列表，值已脱敏）；`fms-system/Dockerfile:22` |
| 启动命令 | `/bin/sh -c "exec java $PARAMS org.springframework.boot.loader.launch.JarLauncher"`（Spring Boot 3.2+ 的 layertools 启动方式） | `fms-system/Dockerfile:22` |
| 健康检查 | 镜像内**无 `HEALTHCHECK`**；等价探测：`curl -f http://localhost:17003/actuator/health`（`show-details: always`） | `fms-system/Dockerfile`（全文无 HEALTHCHECK）；`application.yml:1-9` |
| 构建期网络依赖 | ① 基础镜像 `docker.fabu.ai:5000/alpine-java:openjdk17_cn_slim_arthas`——私有仓库、**端口 5000、大概率是 HTTP 非 HTTPS**（与已有画像 hdmap_service 同一仓库同一模式），Docker Engine 需加 `insecure-registries`；② `mvn package` 阶段需要访问公司内网私服 `http://192.168.3.110:8081`（`fabu_snapshots` / `fabu_group`）拉取 `fms-protocol:1.0.2-SNAPSHOT` 等依赖，**这是本地构建能否成功的关键前提**，B 机若不在公司内网/VPN 则 `mvn package` 会直接失败 | `fms-system/Dockerfile:3,8`；`pom.xml:362-376` |
| 大文件/LFS/子模块 | 未找到：根目录无 `.gitattributes`、无 `.gitmodules` | 命令核查：`.gitattributes`、`.gitmodules` 均不存在/为空 |
| 平台约束 | 只能 Linux（Spring Boot layertools 启动脚本、Alpine 基础镜像）；构建脚本是 bash（`scripts/build-docker.sh` 第一行 `#!/bin/bash`），Windows 上必须在 WSL 内跑 | `scripts/build-docker.sh:1` |
| 场景/实例选择 | 不适用（本工程无"场景"概念，是按**模块**区分镜像，不是按场景/地图） | — |
| 首启耗时与内存 | 未找到实测数据；需要连 Oracle 19c + Redis Cluster + Solace(htms/ns 两个 VPN) + LDAP，**任一连不上大概率导致启动期异常或健康检查长期不 Up**，本地自测前必须先确认这些中间件在 B 机能访问到（多半是复用公司现有测试环境的 Oracle/Redis/Solace，而不是在 B 机本地起一套） | CLAUDE.md"基础设施依赖"一节 |
| 自证命令 | 构建后核对镜像内容示例：`docker run --rm --entrypoint sh <IMG> -c 'ls /; java -version'`（因为没有数据文件烧入，主要核对 4 层 COPY 是否都进去了、jar 是否存在） | 按 Dockerfile 结构推导，未在仓库内找到现成自证脚本 |
| **未找到项汇总** | Nacos 连接地址（`spring.cloud.nacos.discovery.server-addr`）：翻了 `application.yml` 全文 238 行，未见 `nacos`/`discovery`/`server-addr` 关键字，也没有 `bootstrap.yml`，与 CLAUDE.md 所说"gateway/system/jobflow 通过 `@EnableDiscoveryClient` 注册 Nacos"不完全对得上——**需要用户确认 Nacos 地址配置在哪（可能在未检查的其它 profile 文件或外部挂载配置里）**；`$PARAMS` 的默认值；容器内 dotenv 读取 `.env` 的确切工作目录 | 已在上面各行标注 |

## 部署手册大纲（六阶段，仅纲要，非成稿）

> 拓扑前提（需与用户确认，未定先按 skill 默认假设写）：B 机 = Windows 11 + Docker Desktop(WSL2)；A 机 = Mac，通过内网访问 B 机 Windows 网卡 IP:17003；Oracle/Redis/Solace/LDAP/Nacos **不在 B 机本地起**，`.env` 指向公司现有测试环境。此假设务必让用户确认，否则阶段 3 范围会完全不同（如果要在 B 机本地起 Oracle/Redis/Solace，工作量和步骤数会数倍增加，本大纲未覆盖这种情况）。

1. **阶段1 环境准备（一次性）**
   - 命令要点：`references/windows-docker-desktop.md` 整套必做设置（WSL2+Ubuntu、`.wslconfig` 内存、Docker Desktop WSL2 引擎、`insecure-registries` 加 `docker.fabu.ai:5000`、卸载 WSL 内原生 docker、hosts 写死 `docker.fabu.ai`/`192.168.3.110`/Oracle/Redis/Solace 域名防代理 fake-ip、防火墙放行 17003、WSL 内装 JDK17 + Maven 3.6+）。
   - 验证：`docker info | grep "Operating System"` = `Docker Desktop`；`java -version` 17；`mvn -v`；`getent hosts docker.fabu.ai` 不是 `198.18.x.x`。

2. **阶段2 拉取代码**
   - 命令要点：`git clone` 到 WSL 文件系统（不放 `/mnt/c`）；无 LFS、无子模块，跳过对应步骤。
   - 验证：`git log --oneline -1`；确认 `.env` 文件存在（不入库，需要用户单独从可信渠道拷进仓库根目录，**不能凭空生成**，里面是真实中间件密码）。

3. **阶段3 准备数据/依赖确认（一次性，本大纲假设不在 B 机本地起中间件）**
   - 命令要点：核对 `.env` 里 `ORACLE_URL/REDIS_CLUSTER_NODES/SOLACE_HTMS_HOST/SOLACE_NS_HOST/LDAP_URL` 等指向的地址，从 B 机 WSL 里逐一 `nc -zv`/`telnet` 测通；核对 Nacos 地址（**待用户/进一步查代码确认配置来源后再补**）。
   - 验证：每个中间件端口从 B 机可达；缺一个都可能导致阶段5启动失败或健康检查不过。

4. **阶段4 构建镜像**
   - 命令要点：`mvn clean package -pl fms-protocol... ` 先确认能访问 `192.168.3.110:8081`（否则先在阶段1排查内网/VPN）→ `mvn clean package -pl fms-system -am -DskipTests` → `docker build -t docker.fabu.ai:5000/psa/fms-system:local -f fms-system/Dockerfile fms-system`（等价于 `mvn docker:build -pl fms-system -Ddocker.host=unix:///var/run/docker.sock`）。
   - 验证：`docker images | grep fms-system`；`docker run --rm --entrypoint sh <镜像> -c 'ls /'` 能看到 4 层 COPY 的产物（`BOOT-INF` 等）。

5. **阶段5 运行容器**
   - 命令要点：`docker rm -f fms-system 2>/dev/null; docker run -d --name fms-system --restart unless-stopped -p 17003:17003 -v <绝对路径>/.env:/.env -e PARAMS="" docker.fabu.ai:5000/psa/fms-system:local`（`.env` 挂载路径**待阶段5实测确认**，本次侦察未能验证 dotenv 读取的相对/绝对路径）。
   - 验证：`docker ps --filter name=fms-system` Up、PORTS `0.0.0.0:17003->17003`；`docker logs fms-system --tail 50` 无 `Traceback`/连接异常；`docker exec fms-system` 或 B 机内 `curl http://localhost:17003/actuator/health` 返回 `UP`。

6. **阶段6 打通访问**
   - 命令要点：Windows 防火墙 `New-NetFirewallRule ... -LocalPort 17003 -Profile Any`；B 机 `Test-NetConnection localhost -Port 17003`；`ipconfig` 取网卡 IP；A 机（Mac）`python3 -c 'socket connect'` 验证。
   - 验证：A 机连通后，按 A 侧实际客户端配置项把地址指向 `<B_IP>:17003`（**A 侧具体改哪个配置文件/配置项，本次未侦察 A 侧工程，需另行确认**）。

日常更新：代码/`.env` 改了 → 重做阶段4、5（无数据烧入镜像，只有代码层变化才需要重建镜像；只改 `.env` 理论上只需重启容器，但因 `.env` 是挂载而非烧入，**这一点需要在阶段5实测验证挂载方式后才能定论**）。

---

## 备注（写给复核者）

- 本文件是**大纲**，不是可直接执行的成稿手册；按 skill 要求，成稿手册应放 `/Users/wa/fabu/code/change-summaries/<改动集>/`，本次按用户指令只落在 scratchpad，不建目录、不建分支、不提交。
- 表格与大纲中标注"未找到"/"待确认"/"待实测"的项，是本次 10 分钟/30 次工具调用预算内确实没有查到证据的地方，没有猜测填充。
