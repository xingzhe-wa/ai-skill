---
name: jumpserver-cli
description: 通用 JumpServer 命令行只读接入与服务器排查技能（覆盖 KoKo 交互选资产 `p`、直连格式 direct_ssh、ProxyJump 跳板 `jump_ssh` 与 PTY 原生回退）。用于替代慢速 JumpServer Web Terminal / computer use；当需要通过堡垒机登录 `dev1`/`dev2`/`gpu1`/`np-*`/`psa*` 或其他 JumpServer 纳管主机查日志、看容器、核对 `dev2:/psa` 归档时启用。
---

# JumpServer 命令行快速通道（通用）

通过本地常驻 `psa-mcp-archive` Hub 的 **`/mcp/jumpserver-ro`**（兼容别名 `/mcp/koko-ro`）经命令行进入 JumpServer 再连目标资源服务器；长连接 PTY 会话按 `profile + asset + account` 池化复用，首连 ~3–9s，**后续复用命令 ~50ms**。

## 一、凭据与只读安全红线

- **严禁把密码、Key Secret 写进命令参数、环境变量、仓库代码、Skill 或日志**；运行态凭据统一放在仓外 `0600` 文件 `~/.config/psa-mcp-archive/config.json`（`jumpserver_cli.profiles.<name>.password` 或兼容键 `koko_ssh.password`）。
- 仅暴露物理只读工具（`readOnlyHint=True`）：fail-closed 命令白名单禁止写命令、重定向 `>`/`<`、命令替换 `$(...)`/`` ` ``、`-f` 持续跟踪、`docker exec`/`kubectl get secret`/无参 `printenv`，并硬禁读取 `passwd-ossfs`/私钥/配置文件路径；输出自动经过 `redact_secrets` 脱敏。

## 二、支持的三种 JumpServer 网关模式（`profile`）

| 模式 | 典型场景 | 命令行进 JumpServer → 目标机流程 |
|---|---|---|
| **`koko_menu`**（默认 `company-koko`） | `jumpserver.ssh.fabu.ai:31454` 等带交互菜单的 KoKo SSH | `ssh -tt` 认证 → 进入 `Opt>` → `p` 获取/缓存资产表 → 匹配资产 ID → 登录目标 shell（必要时 `ID>` 选账号） |
| **`direct_ssh`**（`jms-direct` 等） | 支持 SSH 直连格式的 JumpServer 网关（如 `jms.fabu.ai:32222`） | 按 `target_format`（默认 `{username}@{account}@{asset}@{host}`）直连目标资产，认证后直达 shell |
| **`jump_ssh`** | 标准 SSH 跳板机 / 跨网段 Linux BastionHost | `ssh -tt -J {username}@{host}:{port} {account}@{asset}` 跳板登录目标机 |

新增堡垒机网关只需在 `~/.config/psa-mcp-archive/config.json` 的 `jumpserver_cli.profiles` 中追加一项并重启 `./scripts/run_local.sh`，无需改代码。

## 三、首选调用方式：`/mcp/jumpserver-ro` MCP / REST

本地 Hub：`http://127.0.0.1:8890`（`~/.gemini/config/mcp_config.json` 已注册 `psa-hub-jumpserver-ro`）：

1. **查看可用网关**：`jms_profiles()` —— 确认各 Profile 模式、主机、端口与就绪状态。
2. **列可连资源**：`jms_assets(profile?, filter?, refresh?)` —— 在 `koko_menu` 模式下执行 `p` 分页抓取并缓存全部可达资产；`direct_ssh`/`jump_ssh` 可直接按资产名/IP 执行后续工具。
3. **列目录（免转义）**：`jms_list_dir(asset, path="~", sort_by="name|mtime", limit=100, profile?, account?)`
4. **读文件切片或检索（自动兼容 `.gz`）**：`jms_read_file(asset, path, start_line=1, end_line=120, pattern?, max_lines=120, profile?, account?)`
5. **执行单行只读命令**：`jms_exec(asset, command, profile?, timeout_s=25, account?)`
6. **排查会话池**：`jms_pool_status()`

> 旧入口 `/mcp/koko-ro`（`koko_assets`、`koko_exec`、`koko_list_dir`、`koko_read_file`、`koko_pool_status`）保留兼容。

## 四、无 Hub 时的 PTY CLI 兜底要领

若脚本直接拉起 `ssh` 进程连 JumpServer，务必满足 4 点：
1. **controlling TTY**：`pty.openpty()` 后在子进程 `preexec_fn` 执行 `os.setsid()` + `fcntl.ioctl(slave, termios.TIOCSCTTY, 0)`，否则 OpenSSH 不会从管道读取交互式密码。
2. **窗口大小**：`TIOCSWINSZ` 设为大尺寸（如 `60x180`），避免 KoKo `p` 列表每页仅输出 1 行。
3. **KoKo 交互**：`Opt>` 下发 `p\n` 进 `[Host]>`，分页发 `n\n`，二级过滤 `//关键字`。
4. **防回显误判**：PTY 会回显输入行，命令结束哨兵用拆分拼接 `printf "__K""BEGIN__\n"; <cmd>; printf "\n__K""END__:%s\n" "$?"`。

## 五、常用资产速查：`dev2` (`192.168.3.52`) `/psa` 现场归档

- `/psa` 通过 `mount.ossfs2` 挂载现场每日回传数据，含 `tuasigv3001`–`tuasigv3006`、`3013`–`3018`、`3025`、`3026`。
- 同车同时存在两类日期目录（查询时需兼容）：
  - `YYYYMMDD/0000/*.msg`：分钟切分 `.msg` 录制包（约 `55–85 MB`/个）
  - `YYYY-MM-DD/`：车端各模块原始 glog/bin/压缩日志（`active_safety`、`antenna`、`auxiliary_sensors_driver`、`beiyun.*.bin`、`camera_driver*`、`control`、`device`、`esb_bridge*.gz`、`fusion_localization`、`gnss_delay_sampler*` 等）
- `/psa` 为远程 OSS 挂载，避免全盘 `find /psa`；按车号与日期目录分步列举更快。
