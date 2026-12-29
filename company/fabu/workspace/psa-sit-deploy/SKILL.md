---
name: psa-sit-deploy
description: PSA 现场 SIT 环境（psa10 / test-fabu-fms）一站式 MCP 发布流程：/mcp/jumpserver-deploy 自动完成 Harbor 分支找包 → sa.fabu.ai Task 19 串行同步 → OpenShift 鉴权预检（失效则优雅断链并提示 oc login，登录后跳过同步直接续跑）→ global.yaml 改签 → fms-k8s.sh start → kubectl 轮询与镜像实证。触发词：「部署 SIT」「发布到 psa10」「更新 psa-sit」「fms-k8s 发布」。
---

# PSA-SIT 一站式部署（MCP 收敛 SOP）

> 目标机与命名空间白名单：`psa10`（`47.57.189.165`，`admin` 账号）`/home/admin/fms-k8s/global.yaml` -> OpenShift `test-fabu-fms`（`api-dsu-ocp-psa:6443`）。
> 统一 MCP 入口：`http://127.0.0.1:8890/mcp/jumpserver-deploy`（REST 镜像 `/api/v1/jumpserver-deploy/<tool>`）。

## 一、硬安全红线

1. **硬禁打错集群**：严禁触碰 `LIVE` / `prod` / `tll-fabu-fms`（TT3 集群，`api-ops9dsuf3ocp-dsu-tt3...`）。工具对 `target` / `confirm_target` / `current-context` / `values namespace` 全部 fail-closed 强校验。
2. **OpenShift 断链不绕过**：MCP **不内置也不尝试** `2.sh` / `openshift_token_crawler.sh` 自动登录；遇 `auth_ok: false` 必须停下引导同事人工 `oc login`，绝不死循环试错，也不把密码/`sha256~` Token 写进命令、日志或 Git。
3. **读写物理分离 + 密钥外置**：保持 `/mcp/jumpserver-ro` 纯只读；`sa.fabu.ai` 与 JumpServer 凭据只存 `~/.config/psa-mcp-archive/config.json`（`0600`、`sa_registry.username/password` 或 `auth_file`）。

## 二、前置配置一次检查

确认本地 Hub（`./scripts/run_local.sh`，默认 `:8890`）已启用且 `~/.config/psa-mcp-archive/config.json` 已填入：
- `jumpserver_cli.profiles.company-koko`（JumpServer 登录凭据）
- `sa_registry.username` & `sa_registry.password`（或指向 `0600` 外部 JSON 的 `sa_registry.auth_file`）

可通过 `GET /health` 确认 `upstreams.sa_registry.credentials_present: true`。

## 三、一站式标准发布流（A1 + A2 + A3）

### 方式 1：首选一站式调用（`jms_deploy_release`）

1. **（可选）只读找包核对**：调用 `jms_deploy_find_images(services=[...], branch="release-fms-1.14", tag_prefixes={"fms-routing": "release-v1.14"})` 检查 Harbor（`docker.fabu.ai:5000`）按构建时间倒序的最新候选 tag 与 OCI digest。
2. **（可选）Dry-Run 预览**：调用 `jms_deploy_release(target="psa10-sit", confirm_target="psa10-sit", ..., dry_run=true)`，一次性查看 Harbor 源校验、SA Task 19 队列状态、当前 `auth_ok` 与 `global.yaml` diff（零副作用）。
3. **正式一站式触发**：
   ```json
   {
     "target": "psa10-sit",
     "confirm_target": "psa10-sit",
     "services": ["fms-front", "fms-gateway", "fms-system", "fms-diagnostic", "fms-jobflow", "fms-recorder"],
     "branch": "release-fms-1.14",
     "tag_prefixes": {"fms-routing": "release-v1.14"}
   }
   ```
   也可直接传显式 `images: {"fms-front": "release-fms-1-14-xxxx", ...}`（支持短 tag、`docker.fabu.ai:5000/...` 或 `ocpfabudockervirtual.br.psa/...`）。
4. **内部执行顺序与 OpenShift 友好断链**：
   - 先完成 Harbor `HEAD` manifest 校验与 `sa.fabu.ai` Task `19`（`上传镜像到psa`）串行同步（内建实例锁 + 端口 `15000` 在途排空等待，单张失败即刻停步并脱敏返回 `sa_log_id` 与 `pending_images`）；
   - 再检查 `psa10` 上 `kubectl current-context` 与 OpenShift `auth_ok`；
   - **若 `paused_for_auth: true`（`stage: "openshift_auth"`）**：此时不会改脏 `global.yaml`，工具会直接返回 `auth_hint`（含 `oc login --server=https://api.dsu.ocp.psa:6443 --insecure-skip-tls-verify=true` 指引）、已完成同步的 `synced_target_images` 与开箱即用的 `resume_params`；
   - 待同事在 `psa10` 终端执行完 `oc login` 与 `oc project test-fabu-fms` 后，**原样透传 `resume_params`（含 `skip_sync: true`）再调一次 `jms_deploy_release`**，即跳过镜像同步直接原子改签 `global.yaml`（自动保留 `0600` `.bak`）、执行 `bash fms-k8s.sh start global.yaml` 并轮询 Pod 就绪！
   - 若遇到 `stage: "context_mismatch"`（例如当前 context 指着 `tll-fabu-fms`），先用 `jms_deploy_exec` 执行 `kubectl config use-context test-fabu-fms/api-dsu-ocp-psa:6443/<可用账号>`，再透传 `resume_params` 续跑。

### 方式 2：分步独立调用（需要精细控制或仅补传镜像时）

- 仅同步镜像：`jms_deploy_sync_images(target="psa10-sit", confirm_target="psa10-sit", images={...})`
- 仅查状态/轮询：`jms_deploy_status(target="psa10-sit", services=[...], watch_s=90, poll_interval_s=5)`（自动将已有同名新 Pod 就绪的历史 `ContainerStatusUnknown`/`Evicted` 孤儿 Pod 归入 `stale_pods`）
- 仅改配置 / 发布：`jms_deploy_set_images` -> `jms_deploy_apply`

## 四、发布后双证验收

1. 若 `jms_deploy_release` 返回 `stage: "rolling_out"`，追加 `jms_deploy_status(target="psa10-sit", services=[...], watch_s=90)` 等至 `target_all_running: true`。
2. 用 `jms_deploy_exec` 做最终版本双证（缺一不可）：
   ```bash
   helm list -n test-fabu-fms && \
   kubectl get po -n test-fabu-fms -o custom-columns=NAME:.metadata.name,STATUS:.status.phase,READY:.status.containerStatuses[*].ready,IMAGES:.spec.containers[*].image --no-headers
   ```
3. 确认全部目标 Pod 均为 `Running`、`true,true` 且容器镜像 tag 与同步清单一致，再提醒用户在浏览器登录 `https://fabu-fms.apps.dsu.ocp.psa/` 做页面终验（及同步更新 ONES Wiki 发布记录）。
