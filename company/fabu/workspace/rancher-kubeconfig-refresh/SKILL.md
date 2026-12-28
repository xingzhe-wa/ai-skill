---
name: rancher-kubeconfig-refresh
description: 当部署或观测 K8s 遇到 Rancher kubeconfig Token 过期（HTTP 401 Unauthorized、HTTP 403 system:unauthenticated、clusters.management.cattle.io "c-m-22ckzxk2" is forbidden、rancher-k8s MCP / k8s_overview / k8s_rollout.py / GitLab CI deploy:k8s 报鉴权失败）时自动触发。通过内置浏览器引导用户登录 https://rancher.fabu.ai 下载最新 k8s-cluster-1.yaml，零回显校验 HTTP 200 并以 0600 原子同步到本机与 CI Runner（dev13/dev15/dev16），随后恢复 K8s 部署验收。
---

# Rancher Kubeconfig Token 过期自动刷新与多机同步 SOP

> 背景：Rancher（`https://rancher.fabu.ai`）签发的 `k8s-cluster-1.yaml` 默认带有限期（如 30 天），到期后本机 `rancher-k8s` MCP 与 GitLab CI Runner（`dev13`/`dev15`/`dev16`）会集中报 `401`/`403` 导致无法部署或查看 Pod 状态。遇到此类报错**立即触发本流程**。

---

## 一、识别与定界（零密钥检测）

以下任一信号即命中本 Skill：
- `rancher-k8s` MCP（`k8s_overview`、`k8s_pod_logs`、`k8s_apply_manifest` 等）报错：
  - `HTTP 401 Unauthorized`（直连 `192.168.3.170:6443` / `k8s-cluster-1-k8s-master-1`）
  - `HTTP 403 ... system:unauthenticated`（Rancher 代理 `https://rancher.fabu.ai/k8s/clusters/c-m-22ckzxk2`）
- GitLab CI `deploy:k8s:test` / `k8s/deploy.sh` / `k8s/k8s_rollout.py` 报错 `401` / `403`。

确认现状只看状态码，**严禁 `cat`、`grep` 或打印 `~/.kube/*.yaml` 内容**：

```bash
curl -s --noproxy '*' -m 5 http://192.168.3.170:30841/health | python3 -m json.tool | head -n 10
```

---

## 二、通过内置浏览器获取新 `k8s-cluster-1.yaml`

> **安全边界**：绝不将账号密码写进 `browser` 子代理 Prompt 或日志；遇到登录页直接停下提示用户在内置浏览器窗口内完成登录。

1. **首轮探测与跳转**：调用 `invoke_subagent(TypeName="browser", Model="flash", Role="Rancher Kubeconfig Retriever")`：
   - 打开 `https://rancher.fabu.ai`；
   - 若停在登录页（`/dashboard/auth/login`，含 OpenLDAP / Local user 选项），立即暂停并汇报当前 URL 与可见认证方式 → **由我用简洁中文提示用户在内置浏览器里登录 OpenLDAP 并回复「已登录」**；
   - 若已处于登录态（`/dashboard/home`），直接进入集群 `k8s-cluster-1`（`c-m-22ckzxk2`）点击 **Download KubeConfig** 并返回下载文件路径与字节数。

2. **续接下载（复用同一浏览器会话）**：
   - 用户确认「已登录」后，用 `send_message` 发给**同一个 `conversationId`**（切勿新建子代理）：
     - 前往 `/dashboard/c/c-m-22ckzxk2/explorer`（或点击 `k8s-cluster-1` 行的 Download KubeConfig）；
     - 确认文件落盘在 `<Artifact Directory>/browser_sandbox/downloads/k8s-cluster-1.yaml`；
     - **只返回文件绝对路径与字节数**，严禁读取或打印文件内 token。

---

## 三、零回显校验、0600 多机同步与沙盒清理

拿到下载路径 `SRC` 后，在主控终端按顺序一次性完成 **先验可用 → 全端 `0600` 原子覆盖 → 指纹核对 → 删沙盒临时文件**：

```bash
set -euo pipefail
SRC="<浏览器返回的新 k8s-cluster-1.yaml 绝对路径>"
test -s "${SRC}"

# 1. 先验双 context 均返回 HTTP 200（仅输出 sha256[:8] 指纹与在线镜像）
python3 - "${SRC}" <<'PY'
import hashlib, pathlib, sys
sys.path.insert(0, "/Users/wa/fabu/code/psa-pipeline/k8s")
import k8s_rollout

src = pathlib.Path(sys.argv[1])
print("new_sha256[:8]:", hashlib.sha256(src.read_bytes()).hexdigest()[:8], "bytes:", src.stat().st_size)
for ctx in ("k8s-cluster-1-k8s-master-1", "k8s-cluster-1"):
    cli = k8s_rollout.KubeClient(src, ctx)
    code, dep = cli.request("/apis/apps/v1/namespaces/fms-diagnose/deployments/psa-pipeline-test")
    print(f"ctx={ctx} -> HTTP {code}, image={dep['spec']['template']['spec']['containers'][0]['image']}, ready={dep.get('status', {}).get('readyReplicas')}")
PY

# 2. 本机 0600 落盘 + 分发至 Runner/执行节点 dev13/dev15/dev16 + 核对指纹一致
mkdir -p ~/.kube && chmod 700 ~/.kube
install -m 600 "${SRC}" ~/.kube/k8s-cluster-1.yaml
for host in dev13 dev15 dev16; do
  ssh -o ConnectTimeout=5 "${host}" 'umask 077 && mkdir -p ~/.kube && cat > ~/.kube/k8s-cluster-1.yaml.tmp && chmod 600 ~/.kube/k8s-cluster-1.yaml.tmp && mv -f ~/.kube/k8s-cluster-1.yaml.tmp ~/.kube/k8s-cluster-1.yaml && sha256sum ~/.kube/k8s-cluster-1.yaml | cut -c1-8' < ~/.kube/k8s-cluster-1.yaml
done

# 3. 清理浏览器下载沙盒临时文件
rm -f "${SRC}"
```

> 若其中某台节点仅用于跑 GitLab CI Runner（当前 `psa-pipeline-deploy` 为 `dev15` + `dev16`，`dev13` 为备机/同步机），**必须三台一起同步**，避免下一次推送刚好被调度到未更新的那台 Runner 再次报 `401`。

---

## 四、恢复 K8s 观测与部署闭环

1. 调用 `rancher-k8s` MCP `k8s_overview(namespace="fms-diagnose", filter="psa-pipeline")` 验证 MCP 恢复正常并确认线上当前镜像（如之前推送因 token 过期未滚动，此时可立刻看出线上仍停留在旧 `<sha8>`）。
2. 若前序版本尚未滚动上去（且无新代码改动时可直接推进发布，或按版本号规范提交推送新版 `VERSION`），继续触发并监听 K8s 滚动更新直至：
   - Deployment 镜像切至目标 `:<sha8>`；
   - Pod 达到 `1/1 Ready`；
   - NodePort `/health` 返回匹配的 `version` 与 `web` 入口哈希。

---

## 五、防踩坑红线

1. **绝不把账号密码传给 `browser` 子代理、终端命令参数或日志**；遇到登录表单或验证码一律交还用户直接在浏览器完成。
2. **先校验 `HTTP 200` 再覆盖 `~/.kube/k8s-cluster-1.yaml`**，避免下载空文件或错误 HTML 覆写破坏现场。
3. **权限严格锁定目录 `700`、文件 `600`**，且用 `sha256[:8]` 验证多机一致性，**严禁回显 token 原文**。
4. **同步后必须清理 `browser_sandbox/downloads/k8s-cluster-1.yaml`**，不在临时目录留存明文凭据。
