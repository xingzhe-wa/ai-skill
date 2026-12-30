#!/usr/bin/env python3
"""wuan-auto-dev 远程构镜像与 E2E 仿真验收确定性编排模块（纯 Python 3 标准库）。

解决手工拼脚本驱动 E2E 时的高频耗时阻塞：
1. remote-build：
   - 统一封装 dev13 远程构镜像（后端多模块单次 mvn package + 前端构建）；
   - 硬性注入 umask 0022、JDK 17 + Maven 3.9 + `-gs ci/settings.xml -s ci/settings.xml`、前端 `chmod -R a+rX dist` 与 `dist/index.html` 可读断言；
   - 构建前探测 Harbor tag，命中即秒级复用（支持 `--rebuild` 强制重打）；
   - 保留脏工作区硬禁 `--push` 红线，使用临时 detached worktree 并在 EXIT 自动清理。
2. e2e-plan：
   - 平台发现优先级：`~/.claude.json` → `config.json(e2e_platforms)` → 内置默认平台表（50.13/50.16/50.12），避免无 `~/.claude.json` 时空池报 `env-broken`；
   - 始终严格遵守 `env-rules.json` 硬禁 `reserved` 环境（multi-routing / obstacle-probe）；
   - 自动探测 `master` 兼容配套镜像（FMS_SCHEDULING_IMAGE / FMS_ROUTING_IMAGE：config → 6h 缓存 → `git archive` 读 `fabu-deploy/fms-k8s/global-fms.yaml` + Harbor 校验 → 平台 version-sets 兜底）；
   - 对 `testplan.json` 用例自动按 Tier 1（秒级纯后端/负向）→ Tier 2（轻量 UI）→ Tier 3（长行车 `jobFlow`/`go_to_park`）分层排序。
3. e2e-run：
   - 全流程 `try/finally` 托管租约：收尾前等待在途 run 终结再执行 `EnvLeaseManager.release(restore=True)`，消除归还竞态；
   - 覆盖前端镜像部署收敛后自动做 1 秒级 HTTP 200 探针，立即拦截 403/5xx；
   - 分层执行并支持 Tier 1/2 失败 Fast-Fail；自动重试拉取报告落盘，并映射规范 verdict（`"passed"`/`"failed"`/`"red-expected"`）写入 `verify-ledger.jsonl`。
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

SGT = timezone(timedelta(hours=8))

DEFAULT_REMOTE_HOST = "dev13"
DEFAULT_REMOTE_WORKSPACE_ROOT = "/home/portman/users/wuan/workspace/psa-ahtfms"
DEFAULT_DEV13_JDK = "/home/portman/.local/jdk/current"
DEFAULT_DEV13_MVN_BIN = "/home/portman/.local/maven/current/bin"
DEFAULT_DEV13_NODE_BIN = "/home/portman/.local/node/current/bin"
DEFAULT_DEV13_NPM_GLOBAL_BIN = "/home/portman/.npm-global/bin"
DEFAULT_REGISTRY = "docker.fabu.ai:5000"
DEFAULT_DEPLOY_REPO = "git@git.fabu.ai:wangjinyu/fabu-deploy.git"
DEFAULT_COMPAT_CACHE_PATH = Path.home() / ".local" / "state" / "wuan-auto-dev" / "master_compat_cache.json"
DEFAULT_COMPAT_CACHE_TTL_SEC = 6 * 3600

DEFAULT_PLATFORMS: dict[str, str] = {
    "fms-platform-13": "http://192.168.50.13:8100",
    "fms-platform-16": "http://192.168.50.16:8100",
    "fms-platform-12": "http://192.168.50.12:8100",
}

SERVER_MODULE_IMAGE_MAP: dict[str, tuple[str, str]] = {
    "fms-jobflow": ("FMS_JOBFLOW_IMAGE", "psa/fms-jobflow"),
    "fms-system": ("FMS_SYSTEM_IMAGE", "psa/fms-system"),
    "fms-gateway": ("FMS_GATEWAY_IMAGE", "psa/fms-gateway"),
    "fms-diagnostic": ("FMS_DIAGNOSTIC_IMAGE", "psa/fms-diagnostic"),
    "fms-recorder": ("FMS_RECORDER_IMAGE", "psa/fms-recorder"),
}

DISPLAY_IMAGE_ENV_KEY = "FMS_DISPLAY_IMAGE"
DISPLAY_IMAGE_REPO = "psa/fms-front"

LONG_FLOW_PATTERNS = (
    re.compile(r"^\s*(?:-\s*)?jobFlow\s*:", re.M),
    re.compile(r"^\s*(?:-\s*)?kind\s*:\s*jobFlow\b", re.M),
    re.compile(r"^\s*until\s*:\s*ARRIVED\b", re.I | re.M),
    re.compile(r"^\s*waitUntil\s*:\s*arrived\b", re.I | re.M),
    re.compile(r"^\s*timeout\s*:\s*(?:[3-9]\d{2}|[1-9]\d{3,})s\b", re.I | re.M),
    re.compile(r"\b(?:job-chg-prod|go_to_park|AHT_GO_TO_PRK|move_to_buffer)\b"),
)
UI_FLOW_PATTERNS = (
    re.compile(r"^\s*(?:-\s*)?browser\s*:", re.M),
    re.compile(r"^\s*-\s*kind\s*:\s*browser\b", re.I | re.M),
    re.compile(r"\bdata-testid\b", re.I),
)
SPECIAL_CHANNELS_EXCLUDED_BY_DEFAULT = ("tt3",)

_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

HEADLESS_DIR = Path(
    os.environ.get(
        "WUAN_COMMIT_RULES_DIR",
        "/Users/wa/fabu/code/psa-ahtfms/fms-server/.claude/skills/issue-workflow/scripts/headless",
    )
)


def _now_iso() -> str:
    return datetime.now(SGT).isoformat(timespec="seconds")


def _ensure_headless_importable() -> None:
    h = str(HEADLESS_DIR)
    if h not in sys.path:
        sys.path.insert(0, h)
    parent = str(HEADLESS_DIR.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)


def _load_headless_modules():
    _ensure_headless_importable()
    import envplan  # noqa: PLC0415
    import ledger  # noqa: PLC0415
    import plancheck  # noqa: PLC0415
    from e2e.client import E2EClient, PlatformDownError, ServerSpec  # noqa: PLC0415
    from e2e.leases import EnvLeaseManager  # noqa: PLC0415

    return envplan, ledger, plancheck, E2EClient, PlatformDownError, ServerSpec, EnvLeaseManager


def _http_get_text(url: str, *, timeout: float = 8.0) -> tuple[int, str]:
    req = urllib.request.Request(url, method="GET", headers={"Accept": "*/*"})
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return exc.code, body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, f"{type(exc).__name__}: {exc}"


# ---------------------------------------------------------------------------
# A. Image Tag / Harbor / Git Cleanliness / Remote Build
# ---------------------------------------------------------------------------


def slugify_branch(branch: str) -> str:
    """对齐 GitLab CI_COMMIT_REF_SLUG（小写，非 [a-z0-9] 转连字符，截断 63 位）。"""
    slug = re.sub(r"[^a-z0-9]+", "-", str(branch or "").strip().lower()).strip("-")
    return slug[:63].rstrip("-")


def compute_image_tag(branch: str, sha: str, *, dirty: bool = False) -> str:
    """计算与 fms-server/fms-display `ci/build-image.sh` 一致的镜像 tag。"""
    short_sha = str(sha or "").strip()[:8]
    if not short_sha:
        raise ValueError("sha 不能为空")
    br = str(branch or "").strip()
    if not br or br == "HEAD":
        raise ValueError("分离 HEAD 必须显式指定分支名（--ref）")
    tag = short_sha if br == "master" else f"{slugify_branch(br)}-{short_sha}"
    if dirty:
        tag = f"{tag}-dirty"
    return tag


def parse_image_ref(image_ref: str) -> tuple[str, str, str]:
    """解析 `registry/repo:tag` -> (registry, repo, tag)。"""
    raw = str(image_ref or "").strip()
    if "/" not in raw or ":" not in raw.rsplit("/", 1)[-1]:
        raise ValueError(f"非法镜像地址（需含 registry/repo:tag）: {image_ref!r}")
    registry, rest = raw.split("/", 1)
    repo, tag = rest.rsplit(":", 1)
    if not registry or not repo or not tag:
        raise ValueError(f"非法镜像地址: {image_ref!r}")
    return registry, repo, tag


def harbor_tag_exists(
    image_ref: str,
    *,
    http_get: Callable[..., tuple[int, str]] | None = None,
    timeout: float = 6.0,
) -> tuple[bool, str]:
    """查询私服 Harbor v2 API 确认镜像 tag 是否已存在。"""
    try:
        registry, repo, tag = parse_image_ref(image_ref)
    except ValueError as exc:
        return False, str(exc)
    url = f"http://{registry}/v2/{repo}/tags/list"
    getter = http_get or _http_get_text
    status, body = getter(url, timeout=timeout)
    if status != 200:
        return False, f"HTTP {status}: {body[:160]}"
    try:
        payload = json.loads(body) if body.strip() else {}
    except ValueError as exc:
        return False, f"JSON 解析失败: {exc}"
    tags = payload.get("tags") or []
    if tag in tags:
        return True, "exists"
    return False, "not_found"


def _run_git(repo_path: Path, args: list[str], *, timeout: float = 15.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_path), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def inspect_repo_build_state(
    repo_path: Path,
    *,
    repo_kind: str = "fms-server",
    ref_override: str = "",
) -> dict[str, Any]:
    """读取本地仓库（或 worktree）分支、SHA、脏工作区状态以及是否已推送到 origin/<branch>。"""
    rp = Path(repo_path).resolve()
    br_proc = _run_git(rp, ["rev-parse", "--abbrev-ref", "HEAD"])
    if br_proc.returncode != 0:
        raise RuntimeError(f"读取分支失败 ({rp}): {(br_proc.stderr or br_proc.stdout).strip()}")
    cur_branch = br_proc.stdout.strip()
    branch = ref_override.strip() or cur_branch
    if branch == "HEAD":
        raise RuntimeError(f"{rp} 处于分离 HEAD，必须传 --ref <分支名>")

    sha_proc = _run_git(rp, ["rev-parse", "HEAD"])
    if sha_proc.returncode != 0:
        raise RuntimeError(f"读取 HEAD SHA 失败 ({rp}): {(sha_proc.stderr or sha_proc.stdout).strip()}")
    full_sha = sha_proc.stdout.strip()

    dirty_items: list[str] = []
    tracked_proc = _run_git(rp, ["status", "--porcelain", "--untracked-files=no"])
    if tracked_proc.returncode == 0 and tracked_proc.stdout.strip():
        dirty_items.extend([ln for ln in tracked_proc.stdout.splitlines() if ln.strip()])

    untracked_pattern = "*/src/main/*" if repo_kind == "fms-server" else "src/*"
    untracked_proc = _run_git(rp, ["ls-files", "--others", "--exclude-standard", "--", untracked_pattern])
    if untracked_proc.returncode == 0 and untracked_proc.stdout.strip():
        dirty_items.extend([f"?? {ln}" for ln in untracked_proc.stdout.splitlines() if ln.strip()])

    # 检查远端 origin/<branch> 是否包含当前 HEAD（未推送则 dev13 无法拉到该 SHA）
    remote_has_sha = False
    remote_ref = f"refs/remotes/origin/{branch}"
    mb_proc = _run_git(rp, ["merge-base", "--is-ancestor", full_sha, remote_ref])
    if mb_proc.returncode == 0:
        remote_has_sha = True

    return {
        "repo": str(rp),
        "repo_kind": repo_kind,
        "branch": branch,
        "sha": full_sha,
        "short_sha": full_sha[:8],
        "dirty": bool(dirty_items),
        "dirty_items": dirty_items[:12],
        "remote_has_sha": remote_has_sha,
    }


def render_remote_server_build_script(
    *,
    remote_repo_dir: str,
    branch: str,
    sha: str,
    modules: list[str],
    image_map: dict[str, str],
    push: bool,
    jdk_home: str = DEFAULT_DEV13_JDK,
    mvn_bin: str = DEFAULT_DEV13_MVN_BIN,
) -> str:
    """生成 dev13 上构建并推送 fms-server 多模块的幂等自清理 bash 脚本。"""
    mod_csv = ",".join(modules)
    build_blocks: list[str] = []
    for mod in modules:
        img = image_map[mod]
        q_img = shlex.quote(img)
        q_mod = shlex.quote(mod)
        push_line = f'docker push {q_img}\n' if push else ""
        build_blocks.append(
            f'echo "==> docker build {mod} -> {img}"\n'
            f'DOCKER_BUILDKIT=0 docker build -t {q_img} {q_mod}\n'
            f'{push_line}'
            f'echo "BUILT_{mod.upper().replace("-", "_")}={img}"'
        )
    builds_str = "\n".join(build_blocks)
    return (
        "set -euo pipefail\n"
        "umask 0022\n"
        f"export JAVA_HOME={shlex.quote(jdk_home)}\n"
        f'export PATH={shlex.quote(mvn_bin)}:"$JAVA_HOME/bin:$PATH"\n'
        "export DOCKER_BUILDKIT=0\n"
        'MVN_VER="$(mvn -v | head -n 1)"\n'
        'echo "==> toolchain: $MVN_VER | umask=$(umask)"\n'
        'case "$MVN_VER" in *" 3.6."*) echo "ERROR: 命中不兼容 Maven 3.6，请检查 PATH" >&2; exit 2 ;; esac\n'
        f"cd {shlex.quote(remote_repo_dir)}\n"
        f"git fetch origin {shlex.quote(branch)} --prune -q || git fetch origin --prune -q\n"
        'WT="$(mktemp -d "${PWD}/.worktrees/auto-build-XXXXXX")"\n'
        'cleanup() { cd ' + shlex.quote(remote_repo_dir) + ' && git worktree remove --force "$WT" >/dev/null 2>&1 || rm -rf "$WT"; }\n'
        "trap cleanup EXIT\n"
        f'git worktree add --detach "$WT" {shlex.quote(sha)} >/dev/null\n'
        'cd "$WT"\n'
        f'echo "==> mvn package ({mod_csv}) @ {sha[:8]}"\n'
        f"mvn -gs ci/settings.xml -s ci/settings.xml -B -DskipTests clean package -pl {shlex.quote(mod_csv)} -am\n"
        f"{builds_str}\n"
    )


def render_remote_display_build_script(
    *,
    remote_repo_dir: str,
    branch: str,
    sha: str,
    image: str,
    push: bool,
    node_bin: str = DEFAULT_DEV13_NODE_BIN,
    npm_global_bin: str = DEFAULT_DEV13_NPM_GLOBAL_BIN,
) -> str:
    """生成 dev13 上构建并推送 fms-display 前端镜像的幂等自清理 bash 脚本（含 umask 0022 与 403 权限门禁）。"""
    q_img = shlex.quote(image)
    push_line = f"docker push {q_img}\n" if push else ""
    return (
        "set -euo pipefail\n"
        "umask 0022\n"
        f'export PATH={shlex.quote(node_bin)}:{shlex.quote(npm_global_bin)}:"$PATH"\n'
        "export DOCKER_BUILDKIT=0\n"
        "export HUSKY=0\n"
        'echo "==> toolchain: node=$(node -v) pnpm=$(pnpm -v) umask=$(umask)"\n'
        f"cd {shlex.quote(remote_repo_dir)}\n"
        f"git fetch origin {shlex.quote(branch)} --prune -q || git fetch origin --prune -q\n"
        'WT="$(mktemp -d "${PWD}/.worktrees/auto-build-XXXXXX")"\n'
        'cleanup() { cd ' + shlex.quote(remote_repo_dir) + ' && git worktree remove --force "$WT" >/dev/null 2>&1 || rm -rf "$WT"; }\n'
        "trap cleanup EXIT\n"
        f'git worktree add --detach "$WT" {shlex.quote(sha)} >/dev/null\n'
        'cd "$WT"\n'
        "pnpm install --frozen-lockfile\n"
        "pnpm build\n"
        "pnpm verify:gallery:excluded dist\n"
        "pnpm verify:test-bridge:excluded dist\n"
        "chmod -R a+rX dist ci/nginx-rootless.conf ci/key\n"
        'PERM="$(stat -c %a dist/index.html 2>/dev/null || stat -f %Lp dist/index.html)"\n'
        'echo "==> dist/index.html mode=$PERM"\n'
        'if [ $(( 8#$PERM & 4 )) -eq 0 ]; then echo "ERROR: dist/index.html 缺少 world-read 权限（nginx-rootless 会 403）" >&2; exit 3; fi\n'
        f"DOCKER_BUILDKIT=0 docker build -t {q_img} -f ci/Dockerfile.app .\n"
        f"{push_line}"
        f'echo "BUILT_FMS_DISPLAY={image}"\n'
    )


def build_remote_images(
    *,
    server_repo: Path | None = None,
    server_modules: list[str] | None = None,
    display_repo: Path | None = None,
    push: bool = False,
    allow_dirty: bool = False,
    rebuild: bool = False,
    dry_run: bool = False,
    ref_override: str = "",
    remote_host: str = DEFAULT_REMOTE_HOST,
    remote_workspace_root: str = DEFAULT_REMOTE_WORKSPACE_ROOT,
    registry: str = DEFAULT_REGISTRY,
    harbor_checker: Callable[[str], tuple[bool, str]] | None = None,
    ssh_runner: Callable[[list[str], str], subprocess.CompletedProcess[str]] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """远程（dev13）一键构建并可选推送 fms-server 多模块与 fms-display 镜像，命中 Harbor 则秒级复用。"""
    checker = harbor_checker or harbor_tag_exists
    mods = [m.strip() for m in (server_modules or []) if m.strip()]
    unknown_mods = [m for m in mods if m not in SERVER_MODULE_IMAGE_MAP]
    if unknown_mods:
        return False, {"ok": False, "error": f"不支持的后端模块: {unknown_mods}，可选: {sorted(SERVER_MODULE_IMAGE_MAP)}"}
    if not mods and display_repo is None:
        return False, {"ok": False, "error": "至少指定 --modules（后端）或 --display-repo（前端）之一"}

    result: dict[str, Any] = {
        "ok": True,
        "dry_run": bool(dry_run),
        "push": bool(push),
        "rebuild": bool(rebuild),
        "remote_host": remote_host,
        "images": {},
        "reused": [],
        "to_build": [],
        "built": [],
        "warnings": [],
        "scripts": {},
    }

    server_state: dict[str, Any] | None = None
    server_to_build: list[str] = []
    server_img_by_mod: dict[str, str] = {}

    if mods:
        if server_repo is None:
            return False, {"ok": False, "error": "指定了 --modules 但未提供 --server-repo"}
        server_state = inspect_repo_build_state(server_repo, repo_kind="fms-server", ref_override=ref_override)
        if server_state["dirty"]:
            if push:
                return False, {
                    **result,
                    "ok": False,
                    "error": "拒绝推送: fms-server 工作区有未提交改动（--allow-dirty 也不允许推共享私服）",
                    "dirty_items": server_state["dirty_items"],
                }
            if not allow_dirty:
                return False, {
                    **result,
                    "ok": False,
                    "error": "拒绝构建: fms-server 工作区有未提交改动（请先 commit，或显式传 --allow-dirty 仅本地试构）",
                    "dirty_items": server_state["dirty_items"],
                }
        if not server_state["remote_has_sha"]:
            result["warnings"].append(
                f"fms-server HEAD {server_state['short_sha']} 尚未在 origin/{server_state['branch']} 上，请先 push 开发分支再远程构建"
            )
            if not dry_run:
                return False, {**result, "ok": False, "error": result["warnings"][-1]}

        tag = compute_image_tag(server_state["branch"], server_state["sha"], dirty=server_state["dirty"])
        for mod in mods:
            env_key, repo_name = SERVER_MODULE_IMAGE_MAP[mod]
            img = f"{registry}/{repo_name}:{tag}"
            result["images"][env_key] = img
            server_img_by_mod[mod] = img
            exists, detail = (False, "forced_rebuild") if rebuild else checker(img)
            if exists:
                result["reused"].append({"module": mod, "env_key": env_key, "image": img, "detail": detail})
            else:
                server_to_build.append(mod)
                result["to_build"].append({"module": mod, "env_key": env_key, "image": img, "harbor_status": detail})

    display_state: dict[str, Any] | None = None
    display_image = ""
    build_display = False
    if display_repo is not None:
        display_state = inspect_repo_build_state(display_repo, repo_kind="fms-display", ref_override=ref_override)
        if display_state["dirty"]:
            if push:
                return False, {
                    **result,
                    "ok": False,
                    "error": "拒绝推送: fms-display 工作区有未提交改动（--allow-dirty 也不允许推共享私服）",
                    "dirty_items": display_state["dirty_items"],
                }
            if not allow_dirty:
                return False, {
                    **result,
                    "ok": False,
                    "error": "拒绝构建: fms-display 工作区有未提交改动（请先 commit，或显式传 --allow-dirty 仅本地试构）",
                    "dirty_items": display_state["dirty_items"],
                }
        if not display_state["remote_has_sha"]:
            result["warnings"].append(
                f"fms-display HEAD {display_state['short_sha']} 尚未在 origin/{display_state['branch']} 上，请先 push 开发分支再远程构建"
            )
            if not dry_run:
                return False, {**result, "ok": False, "error": result["warnings"][-1]}

        dtag = compute_image_tag(display_state["branch"], display_state["sha"], dirty=display_state["dirty"])
        display_image = f"{registry}/{DISPLAY_IMAGE_REPO}:{dtag}"
        result["images"][DISPLAY_IMAGE_ENV_KEY] = display_image
        exists, detail = (False, "forced_rebuild") if rebuild else checker(display_image)
        if exists:
            result["reused"].append(
                {"module": "fms-front", "env_key": DISPLAY_IMAGE_ENV_KEY, "image": display_image, "detail": detail}
            )
        else:
            build_display = True
            result["to_build"].append(
                {"module": "fms-front", "env_key": DISPLAY_IMAGE_ENV_KEY, "image": display_image, "harbor_status": detail}
            )

    if server_to_build and server_state is not None:
        result["scripts"]["fms-server"] = render_remote_server_build_script(
            remote_repo_dir=f"{remote_workspace_root.rstrip('/')}/fms-server",
            branch=server_state["branch"],
            sha=server_state["sha"],
            modules=server_to_build,
            image_map=server_img_by_mod,
            push=push,
        )
    if build_display and display_state is not None:
        result["scripts"]["fms-display"] = render_remote_display_build_script(
            remote_repo_dir=f"{remote_workspace_root.rstrip('/')}/fms-display",
            branch=display_state["branch"],
            sha=display_state["sha"],
            image=display_image,
            push=push,
        )

    if dry_run or not result["scripts"]:
        return True, result

    def _default_ssh(cmd: list[str], script: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(cmd, input=script, text=True, capture_output=True, timeout=1200)

    runner = ssh_runner or _default_ssh
    for target_name, script in result["scripts"].items():
        ssh_cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", remote_host, "bash -s"]
        proc = runner(ssh_cmd, script)
        if proc.returncode != 0:
            result["ok"] = False
            result["failed_target"] = target_name
            result["returncode"] = proc.returncode
            result["stderr_tail"] = (proc.stderr or "")[-1500:]
            result["stdout_tail"] = (proc.stdout or "")[-1500:]
            return False, result
        if target_name == "fms-server":
            for mod in server_to_build:
                env_key = SERVER_MODULE_IMAGE_MAP[mod][0]
                result["built"].append({"module": mod, "env_key": env_key, "image": server_img_by_mod[mod]})
        else:
            result["built"].append({"module": "fms-front", "env_key": DISPLAY_IMAGE_ENV_KEY, "image": display_image})

    return True, result


# ---------------------------------------------------------------------------
# B. Platform Discovery & Master Compat Image Resolution
# ---------------------------------------------------------------------------


def discover_e2e_servers(
    config: dict[str, Any] | None = None,
    *,
    claude_cfg_path: str | None = None,
) -> tuple[dict[str, Any], str]:
    """发现 E2E 平台列表（~/.claude.json → config.json e2e_platforms → 内置默认平台表）。"""
    envplan, _, _, _, _, ServerSpec, _ = _load_headless_modules()
    found: dict[str, Any] = {}
    sources: list[str] = []

    for spec in envplan.discover_platform_servers(claude_cfg_path=claude_cfg_path):
        found[spec.name] = spec
    if found:
        sources.append("claude_json")

    cfg_platforms = (config or {}).get("e2e_platforms")
    if isinstance(cfg_platforms, dict):
        for name, val in cfg_platforms.items():
            if isinstance(val, str) and val.strip():
                found[str(name)] = ServerSpec(str(name), val.strip())
            elif isinstance(val, dict) and val.get("url"):
                found[str(name)] = ServerSpec(str(name), str(val["url"]).strip(), val.get("headers") or {})
        if cfg_platforms:
            sources.append("config")
    elif isinstance(cfg_platforms, list):
        for item in cfg_platforms:
            if isinstance(item, dict) and item.get("name") and item.get("url"):
                found[str(item["name"])] = ServerSpec(
                    str(item["name"]), str(item["url"]).strip(), item.get("headers") or {}
                )
        if cfg_platforms:
            sources.append("config")

    if not found:
        for name, url in DEFAULT_PLATFORMS.items():
            found[name] = ServerSpec(name, url)
        sources.append("builtin_default")

    return found, "+".join(sources)


def parse_global_fms_compat_yaml(yaml_text: str) -> dict[str, str]:
    """从 fabu-deploy `fms-k8s/global-fms.yaml` 解析 master 对应的 scheduling 与 routing 镜像。"""
    out: dict[str, str] = {}
    cur_svc = ""
    for raw_line in str(yaml_text or "").splitlines():
        line = raw_line.rstrip()
        m_svc = re.match(r"^\s{2,8}(fms-scheduling|fms-routing)\s*:\s*$", line)
        if m_svc:
            cur_svc = m_svc.group(1)
            continue
        if cur_svc:
            m_other = re.match(r"^\s{2,8}([a-zA-Z0-9_-]+)\s*:\s*$", line)
            if m_other and m_other.group(1) not in ("image", "resources"):
                cur_svc = ""
                continue
            m_img = re.match(r"^\s+image\s*:\s*([^\s#]+)", line)
            if m_img:
                key = "FMS_SCHEDULING_IMAGE" if cur_svc == "fms-scheduling" else "FMS_ROUTING_IMAGE"
                out[key] = m_img.group(1).strip().strip("'\"")
                cur_svc = ""
    return out


def fetch_global_fms_compat_from_git(
    deploy_repo: str = DEFAULT_DEPLOY_REPO,
    *,
    timeout: float = 15.0,
) -> tuple[dict[str, str], str]:
    """零克隆通过 `git archive --remote` 拉取 `fms-k8s/global-fms.yaml` 并解析兼容镜像。"""
    proc = subprocess.run(
        ["git", "archive", f"--remote={deploy_repo}", "master", "fms-k8s/global-fms.yaml"],
        capture_output=True,
        timeout=timeout,
    )
    if proc.returncode != 0 or not proc.stdout:
        err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        return {}, f"git archive 失败: {err[:200]}"
    try:
        with tarfile.open(fileobj=BytesIO(proc.stdout), mode="r:*") as tf:
            member = tf.getmember("fms-k8s/global-fms.yaml")
            fobj = tf.extractfile(member)
            if fobj is None:
                return {}, "归档中缺少 fms-k8s/global-fms.yaml"
            text = fobj.read().decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        return {}, f"解包 global-fms.yaml 失败: {exc}"
    imgs = parse_global_fms_compat_yaml(text)
    if not imgs:
        return {}, "未能从 global-fms.yaml 解析出 fms-scheduling / fms-routing 镜像"
    return imgs, "fabu_deploy_global_fms"


def is_master_based_branch(branch: str) -> bool:
    """判断 fms-server 待测分支是否基于 master（非 release / release-fms-*）。"""
    b = str(branch or "").strip().lower()
    if not b:
        return True
    if b == "release" or b.startswith("release-") or b.startswith("release_") or b.startswith("test-release-"):
        return False
    return True


def is_legacy_release_channel(channel: str) -> bool:
    """判断 E2E 环境当前 channel 是否属于旧 release/版本通道（如 v1.14 / release / stable）。"""
    c = str(channel or "").strip().lower()
    if not c:
        return False
    return c != "master"


def resolve_master_compat_images(
    *,
    base_branch: str,
    env_channel: str,
    auto_compat: bool = True,
    config: dict[str, Any] | None = None,
    cache_path: Path = DEFAULT_COMPAT_CACHE_PATH,
    cache_ttl_sec: int = DEFAULT_COMPAT_CACHE_TTL_SEC,
    git_fetcher: Callable[[], tuple[dict[str, str], str]] | None = None,
    harbor_checker: Callable[[str], tuple[bool, str]] | None = None,
    platform_version_sets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """当 fms-server 基线为 master 且环境为旧通道时，自动解析配套 scheduling/routing 镜像。"""
    if not auto_compat:
        return {"needed": False, "source": "disabled", "images": {}, "verified": {}}
    if not is_master_based_branch(base_branch) or not is_legacy_release_channel(env_channel):
        return {
            "needed": False,
            "source": "not_required",
            "reason": f"base_branch={base_branch or 'master'}, env_channel={env_channel}",
            "images": {},
            "verified": {},
        }

    checker = harbor_checker or harbor_tag_exists
    # 1. config.json 显式配置优先
    cfg_imgs = (config or {}).get("master_compat_images")
    if isinstance(cfg_imgs, dict) and cfg_imgs:
        selected = {str(k): str(v) for k, v in cfg_imgs.items() if k and v}
        verified = {k: checker(v)[0] for k, v in selected.items()}
        return {"needed": True, "source": "config", "images": selected, "verified": verified}

    # 2. 本地缓存（TTL 内）
    cp = Path(cache_path)
    if cp.is_file():
        try:
            cached = json.loads(cp.read_text(encoding="utf-8"))
            age = time.time() - float(cached.get("fetched_at_ts") or 0)
            cimgs = cached.get("images") or {}
            if 0 <= age <= cache_ttl_sec and isinstance(cimgs, dict) and cimgs:
                verified = {k: checker(v)[0] for k, v in cimgs.items()}
                if all(verified.values()):
                    return {"needed": True, "source": "cache", "images": cimgs, "verified": verified}
        except Exception:  # noqa: BLE001
            pass

    # 3. 零克隆探测 fabu-deploy global-fms.yaml
    fetcher = git_fetcher or fetch_global_fms_compat_from_git
    fetched_imgs, src_or_err = fetcher()
    if fetched_imgs:
        verified = {k: checker(v)[0] for k, v in fetched_imgs.items()}
        valid_imgs = {k: v for k, v in fetched_imgs.items() if verified.get(k)}
        if valid_imgs:
            try:
                cp.parent.mkdir(parents=True, exist_ok=True)
                cp.write_text(
                    json.dumps(
                        {"fetched_at": _now_iso(), "fetched_at_ts": time.time(), "source": src_or_err, "images": valid_imgs},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass
            return {"needed": True, "source": src_or_err, "images": valid_imgs, "verified": verified}

    # 4. 兜底：查平台 version-sets 是否有 master 集合
    for vs in platform_version_sets or []:
        if isinstance(vs, dict) and str(vs.get("name") or "").lower() == "master":
            vimgs = vs.get("images") or {}
            picked = {k: vimgs[k] for k in ("FMS_SCHEDULING_IMAGE", "FMS_ROUTING_IMAGE") if vimgs.get(k)}
            if picked:
                verified = {k: checker(v)[0] for k, v in picked.items()}
                return {"needed": True, "source": "platform_version_set_master", "images": picked, "verified": verified}

    return {
        "needed": True,
        "source": "unresolved",
        "warning": f"未能自动获取 master 兼容 scheduling/routing 镜像（{src_or_err}），请通过 --extra-image 或 config.json master_compat_images 显式指定",
        "images": {},
        "verified": {},
    }


# ---------------------------------------------------------------------------
# C. Fast-Fail Case Tiering & Ledger Verdict Normalization
# ---------------------------------------------------------------------------


def classify_case_tier(case_entry: dict[str, Any], yaml_text: str = "") -> tuple[int, str]:
    """把单条 E2E 用例分入 Fast-Fail 层级：
    - Tier 1（秒级纯接口/负向）：不含 jobFlow/行车、不含 browser UI；
    - Tier 2（轻量 UI 断言）：含 browser UI，但不含 jobFlow/长行车；
    - Tier 3（全周期长行车）：含 jobFlow / go_to_park / move_to_buffer 等长耗时步骤。
    """
    explicit = case_entry.get("tier")
    if isinstance(explicit, int) and explicit in (1, 2, 3):
        return explicit, f"explicit_tier_{explicit}"

    # 仅扫描有效 YAML 行（剔除整行注释与 expectLogs 段落，避免 `service: jobflow` 误判成长行车用例）
    body_lines: list[str] = []
    in_expect_logs = False
    for raw_ln in str(yaml_text or "").splitlines():
        stripped = raw_ln.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.match(r"^\s*expectLogs\s*:", raw_ln):
            in_expect_logs = True
            continue
        if in_expect_logs and re.match(r"^\s{0,2}[a-zA-Z_][a-zA-Z0-9_]*\s*:", raw_ln):
            in_expect_logs = False
        if not in_expect_logs:
            body_lines.append(raw_ln)

    combined = "\n".join(
        [
            str(case_entry.get("id") or ""),
            str(case_entry.get("case") or case_entry.get("file") or ""),
            *body_lines,
        ]
    )
    for pat in LONG_FLOW_PATTERNS:
        if pat.search(combined):
            return 3, f"long_driving({pat.pattern})"
    for pat in UI_FLOW_PATTERNS:
        if pat.search(combined):
            return 2, "fast_ui"
    return 1, "fast_api_or_negative"


def order_testplan_cases(
    issue_dir: Path,
    *,
    plan: dict[str, Any] | None = None,
    only_ids: list[str] | None = None,
    enable_tier_sort: bool = True,
) -> list[dict[str, Any]]:
    """读取 testplan.json 并按 Tier 1 → Tier 2 → Tier 3 稳定排序（保留同层原顺序）。"""
    idir = Path(issue_dir)
    if plan is None:
        tp_path = idir / "notes" / "testplan.json"
        if not tp_path.is_file():
            return []
        plan = json.loads(tp_path.read_text(encoding="utf-8"))

    only_set = {s.strip() for s in (only_ids or []) if s.strip()}
    rows: list[tuple[int, int, dict[str, Any]]] = []
    for idx, raw in enumerate(plan.get("cases") or []):
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "case")
        status = str(raw.get("status") or "planned")
        if kind == "unit" or status == "skipped":
            continue
        cid = str(raw.get("id") or f"slot-{idx + 1}")
        if only_set and cid not in only_set:
            continue
        rel_file = str(raw.get("case") or raw.get("file") or "")
        yaml_text = ""
        abs_file = ""
        if rel_file:
            p = Path(rel_file) if os.path.isabs(rel_file) else (idir / rel_file)
            if p.is_file():
                abs_file = str(p)
                yaml_text = p.read_text(encoding="utf-8", errors="replace")
        tier, reason = classify_case_tier(raw, yaml_text)
        item = {
            "id": cid,
            "kind": kind,
            "phase": str(raw.get("phase") or "after"),
            "file": rel_file,
            "abs_file": abs_file,
            "tier": tier,
            "tier_reason": reason,
            "purpose": str(raw.get("purpose") or ""),
            "is_adhoc": cid.startswith("adhoc.") or bool(abs_file),
        }
        rows.append((tier if enable_tier_sort else 0, idx, item))

    rows.sort(key=lambda x: (x[0], x[1]))
    return [r[2] for r in rows]


def normalize_ledger_verdict(report_class: str, *, phase: str = "after") -> str:
    """将平台报告 class 统一映射为 `headless/ledger.py` 认定的合法 verdict（绝不写 `green`）。"""
    c = str(report_class or "").strip().upper()
    if c in ("PASS", "PASSED", "OK"):
        return "passed"
    if str(phase or "").strip().lower() == "before" and c in ("FAIL", "FAILED"):
        return "red-expected"
    return "failed"


def probe_front_http_200(
    env_detail: dict[str, Any],
    *,
    http_get: Callable[..., tuple[int, str]] | None = None,
    timeout: float = 6.0,
) -> dict[str, Any]:
    """部署收敛后对前端入口做 1 秒级 HTTP 200 快检，拦截 `umask 0077 -> 403` 空跑。"""
    url = ""
    live = env_detail.get("liveFront")
    if isinstance(live, str) and live.startswith("http"):
        url = live
    elif isinstance(live, dict) and str(live.get("url") or "").startswith("http"):
        url = str(live["url"])
    if not url:
        links = env_detail.get("links") or {}
        if isinstance(links, dict):
            for k in ("front", "liveFront", "display", "ui"):
                val = links.get(k)
                if isinstance(val, str) and val.startswith("http"):
                    url = val
                    break
    if not url:
        return {"checked": False, "ok": True, "reason": "环境响应未提供 liveFront URL，跳过前端快检"}

    getter = http_get or _http_get_text
    status, body = getter(url, timeout=timeout)
    if status == 200:
        return {"checked": True, "ok": True, "url": url, "status": 200}
    hint = "（疑似前端 dist/ 权限不足或 umask 0077 导致 nginx-rootless 403）" if status == 403 else ""
    return {
        "checked": True,
        "ok": False,
        "url": url,
        "status": status,
        "error": f"前端快检失败 HTTP {status}{hint}: {body[:160]}",
    }


# ---------------------------------------------------------------------------
# D. e2e-plan & e2e-run Orchestration
# ---------------------------------------------------------------------------


def plan_e2e(
    issue_dir: Path,
    *,
    config: dict[str, Any] | None = None,
    holder: str = "wuan-auto-dev",
    base_branch: str = "master",
    scene: str = "tuas",
    servers_filter: list[str] | None = None,
    auto_compat: bool = True,
    client_override: Any = None,
    claude_cfg_path: str | None = None,
    compat_resolver: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """一键规划 E2E 环境池 + master 兼容配套镜像 + Fast-Fail 分层用例序列（纯只读）。"""
    envplan, _, _, E2EClient, _, _, _ = _load_headless_modules()
    idir = Path(issue_dir).resolve()
    servers, source = discover_e2e_servers(config=config, claude_cfg_path=claude_cfg_path)
    if servers_filter:
        allow = {s.strip() for s in servers_filter if s.strip()}
        servers = {k: v for k, v in servers.items() if k in allow}

    client = client_override or E2EClient(servers)
    raw_plan = envplan.plan_environments(
        str(idir),
        client,
        holder=holder,
        base_branch=base_branch,
        servers=sorted(servers.keys()),
    )

    # 若指定 scene（默认 tuas），仅保留同 scene 且默认排除专用异构地图通道（如 tt3）
    eligible = list(raw_plan.get("eligible") or [])
    if scene:
        scene_map: dict[str, str] = {}
        for srv in sorted(servers.keys()):
            try:
                for e in client.list_environments(srv) or []:
                    if isinstance(e, dict) and e.get("name"):
                        scene_map[f"{e['name']}@{srv}"] = str(e.get("sceneId") or "")
            except Exception:  # noqa: BLE001
                continue
        eligible = [e for e in eligible if scene_map.get(e.get("key"), scene) == scene]

    if str(base_branch or "").strip().lower() not in SPECIAL_CHANNELS_EXCLUDED_BY_DEFAULT:
        non_special = [
            e for e in eligible
            if not any(
                str(e.get("channel") or "").lower() == sp or str(e.get("channel") or "").lower().startswith(sp + "-")
                for sp in SPECIAL_CHANNELS_EXCLUDED_BY_DEFAULT
            )
        ]
        if non_special:
            eligible = non_special

    recommended = eligible[0] if eligible else None
    rec_channel = str((recommended or {}).get("channel") or "v1.14")

    resolver = compat_resolver or resolve_master_compat_images
    compat = resolver(
        base_branch=base_branch,
        env_channel=rec_channel,
        auto_compat=auto_compat,
        config=config,
    )

    ordered_cases = order_testplan_cases(idir)
    return {
        "ok": bool(eligible),
        "servers_source": source,
        "servers": {k: getattr(v, "base_url", str(v)) for k, v in servers.items()},
        "scene": scene,
        "recommended_env": recommended,
        "eligible": eligible,
        "rejected": raw_plan.get("rejected") or [],
        "reserved_skipped": raw_plan.get("reserved_skipped") or [],
        "compat_images": compat,
        "ordered_cases": ordered_cases,
        "stop_kind": "" if eligible else (raw_plan.get("stop_kind") or "env-broken"),
        "stop_reason": "" if eligible else (raw_plan.get("stop_reason") or "无可用环境"),
    }


def _wait_for_active_runs_clear(
    client: Any,
    server: str,
    env: str,
    *,
    timeout_sec: float = 45.0,
    poll_sec: float = 3.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    """在归还/还原环境前确认没有正在收尾的 run，避免 set_versions 竞态冲突。"""
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            runs = client.list_runs(server, env=env, limit=5)
            items = runs if isinstance(runs, list) else (runs.get("runs") or runs.get("items") or [])
            active = [
                r for r in items
                if isinstance(r, dict) and str(r.get("status") or "").lower() in ("running", "queued", "pending")
            ]
            if not active:
                return True
        except Exception:  # noqa: BLE001
            return True
        sleep_fn(poll_sec)
    return False


def _wait_env_healthy(
    client: Any,
    server: str,
    env: str,
    *,
    timeout_sec: float = 480.0,
    poll_sec: float = 5.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bool, dict[str, Any]]:
    deadline = time.time() + timeout_sec
    last_detail: dict[str, Any] = {}
    while time.time() < deadline:
        try:
            deps = client.list_deployments(server, env, limit=1)
            dep_list = deps if isinstance(deps, list) else (deps.get("deployments") or [])
            dep_st = str((dep_list[0] if dep_list else {}).get("status") or "succeeded").lower()
            detail = client.get_environment(server, env)
            last_detail = detail if isinstance(detail, dict) else {}
        except Exception as exc:  # noqa: BLE001
            last_detail = {"error": str(exc)}
            sleep_fn(poll_sec)
            continue

        e = last_detail.get("environment") or {}
        st = str(e.get("status") or "").lower()
        h = last_detail.get("health") or {}
        c_st = str((h.get("container") or {}).get("status") or "").lower()
        s_st = str((h.get("service") or {}).get("status") or "").lower()
        if dep_st in ("failed", "error"):
            return False, {"error": f"部署失败 deploy={dep_st}", "detail": last_detail}
        if dep_st in ("succeeded", "done", "none") and st == "ready" and c_st == "healthy" and s_st == "healthy":
            return True, last_detail
        sleep_fn(poll_sec)
    return False, {"error": f"等待 {env}@{server} 就绪超时（>{int(timeout_sec)}s）", "detail": last_detail}


def _fetch_report_with_retry(
    client: Any,
    server: str,
    run_id: int,
    case_id: str,
    *,
    retries: int = 3,
    backoff_sec: float = 2.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            return client.get_case_report(server, run_id, case_id)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt + 1 < retries:
                sleep_fn(backoff_sec)
    return {"caseId": case_id, "class": "ERROR", "error": f"get_case_report 失败: {last_exc}"}


def run_e2e_suite(
    issue_dir: Path,
    *,
    env_key: str = "",
    images: dict[str, str] | None = None,
    server_repo: Path | None = None,
    base_branch: str = "master",
    holder: str = "wuan-auto-dev",
    only_ids: list[str] | None = None,
    auto_compat: bool = True,
    tier_sort: bool = True,
    fast_fail: bool = True,
    keep_lease: bool = False,
    dry_run: bool = False,
    config: dict[str, Any] | None = None,
    client_override: Any = None,
    compat_resolver: Callable[..., dict[str, Any]] | None = None,
    front_probe_fn: Callable[..., dict[str, Any]] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bool, dict[str, Any]]:
    """端到端驱动 E2E 验收：选环境 → 租约留底 → 校验用例 → 覆盖部署 → 前端 HTTP 200 快检 → 分层执行/写台账 → finally 防竞态还原归还。"""
    envplan, ledger, plancheck, E2EClient, _, _, EnvLeaseManager = _load_headless_modules()
    idir = Path(issue_dir).resolve()

    plan_file = idir / "notes" / "testplan.json"
    plan_data: dict[str, Any] = {}
    if plan_file.is_file():
        plan_data = json.loads(plan_file.read_text(encoding="utf-8"))
        pc = ledger.validate_testplan_full(str(idir))
        if not pc.get("ok"):
            return False, {"ok": False, "stage": "plancheck", "problems": pc.get("problems") or [pc]}

    ordered_cases = order_testplan_cases(idir, plan=plan_data, only_ids=only_ids, enable_tier_sort=tier_sort)
    if not ordered_cases:
        return False, {"ok": False, "stage": "cases", "error": "testplan.json 中没有可执行的 E2E 用例"}

    servers, servers_source = discover_e2e_servers(config=config)
    client = client_override or E2EClient(servers)

    # 选择环境（未指定则自动规划）
    chosen_env_key = env_key.strip()
    env_channel = "v1.14"
    if not chosen_env_key:
        plan_res = plan_e2e(
            idir,
            config=config,
            holder=holder,
            base_branch=base_branch,
            auto_compat=auto_compat,
            client_override=client,
            compat_resolver=compat_resolver,
        )
        rec = plan_res.get("recommended_env")
        if not rec:
            return False, {"ok": False, "stage": "env_plan", "plan": plan_res}
        chosen_env_key = str(rec["key"])
        env_channel = str(rec.get("channel") or "v1.14")
    else:
        env_name_tmp, srv_tmp = envplan.parse_env_key(chosen_env_key)
        # 硬门禁：严禁对 reserved 环境执行任何操作
        why_reserved = envplan.is_reserved_env(srv_tmp, env_name_tmp)
        if why_reserved:
            return False, {
                "ok": False,
                "stage": "reserved_guard",
                "error": f"硬禁占用保留环境 {chosen_env_key}: {why_reserved}",
            }
        try:
            detail0 = client.get_environment(srv_tmp, env_name_tmp)
            env_channel = str(((detail0 or {}).get("environment") or {}).get("channel") or "v1.14")
        except Exception:  # noqa: BLE001
            env_channel = "v1.14"

    env_name, server = envplan.parse_env_key(chosen_env_key)
    why_reserved = envplan.is_reserved_env(server, env_name)
    if why_reserved:
        return False, {"ok": False, "stage": "reserved_guard", "error": f"硬禁占用保留环境 {chosen_env_key}: {why_reserved}"}

    # 合并镜像覆盖：auto-compat < testplan extra_images < 显式 --image
    resolver = compat_resolver or resolve_master_compat_images
    compat = resolver(
        base_branch=base_branch,
        env_channel=env_channel,
        auto_compat=auto_compat,
        config=config,
    )
    final_overrides: dict[str, str] = {}
    final_overrides.update(compat.get("images") or {})
    if isinstance(plan_data.get("extra_images"), dict):
        for k, v in plan_data["extra_images"].items():
            if k and v:
                final_overrides[str(k)] = str(v)
    for k, v in (images or {}).items():
        if k and v:
            final_overrides[str(k)] = str(v)

    summary: dict[str, Any] = {
        "ok": True,
        "dry_run": bool(dry_run),
        "env": chosen_env_key,
        "env_channel": env_channel,
        "servers_source": servers_source,
        "compat": compat,
        "overrides": final_overrides,
        "ordered_cases": ordered_cases,
        "front_smoke": None,
        "runs": [],
        "stopped_early": False,
        "release": None,
    }
    if dry_run:
        return True, summary

    restore_path = envplan.restore_file_path(str(idir))
    lease = EnvLeaseManager(client, restore_path, holder=holder, ttl_min=60)
    acquired = False
    code_fp = ledger.compute_code_fp(str(server_repo)) if server_repo else ""

    try:
        acq = lease.acquire(chosen_env_key, note=f"wuan-auto-dev E2E ({idir.name})")
        if not acq.get("ok"):
            summary["ok"] = False
            summary["stage"] = "acquire"
            summary["acquire"] = acq
            return False, summary
        acquired = True

        # 记录基线快照
        env_before = client.get_environment(server, env_name)
        env_obj = (env_before or {}).get("environment") or {}
        orig_channel = env_obj.get("channel") or env_channel
        orig_overrides = dict(env_obj.get("overrides") or {})
        lease.record_snapshot_if_absent(chosen_env_key, orig_channel, orig_overrides, by="wuan-auto-dev")

        # 部署覆盖镜像（如果与当前已就绪覆盖一致则直接跳过，省 3-5 分钟）
        cur_health = (env_before or {}).get("health") or {}
        already_same = (
            orig_overrides == final_overrides
            and str(env_obj.get("status") or "").lower() == "ready"
            and str((cur_health.get("container") or {}).get("status") or "").lower() == "healthy"
            and str((cur_health.get("service") or {}).get("status") or "").lower() == "healthy"
        )
        if final_overrides and not already_same:
            client.set_versions(server, env_name, channel=orig_channel, overrides=final_overrides, holder=holder)
            ok_h, env_detail = _wait_env_healthy(client, server, env_name, sleep_fn=sleep_fn)
            if not ok_h:
                summary["ok"] = False
                summary["stage"] = "deploy_wait"
                summary["error"] = env_detail.get("error")
                return False, summary
        else:
            env_detail = env_before or {}

        # 若覆盖了前端镜像，先做 1 秒级 HTTP 200 快检（防 403 空跑）
        if DISPLAY_IMAGE_ENV_KEY in final_overrides:
            prober = front_probe_fn or probe_front_http_200
            smoke = prober(env_detail)
            summary["front_smoke"] = smoke
            if not smoke.get("ok"):
                summary["ok"] = False
                summary["stage"] = "front_http_smoke"
                summary["error"] = smoke.get("error")
                return False, summary

        # 提交并校验 adhoc 用例
        adhoc_case_files: dict[str, str] = {}
        for c in ordered_cases:
            if c["is_adhoc"] and c["abs_file"]:
                yaml_text = Path(c["abs_file"]).read_text(encoding="utf-8")
                sub = client.submit_adhoc_case(server, env_name, yaml_text, note=f"wuan-auto-dev {c['id']}", holder=holder)
                case_file = (sub or {}).get("caseFile") or f"adhoc/{c['id']}/case.yaml"
                val = client.validate_adhoc_case(server, env_name, c["id"])
                if not (val or {}).get("ok"):
                    summary["ok"] = False
                    summary["stage"] = "validate_adhoc"
                    summary["error"] = f"用例 {c['id']} 校验失败: {val}"
                    return False, summary
                adhoc_case_files[c["id"]] = case_file

        # 按 Fast-Fail 层级串行执行
        notes_dir = idir / "notes"
        notes_dir.mkdir(parents=True, exist_ok=True)
        for c in ordered_cases:
            cid = c["id"]
            arg = adhoc_case_files.get(cid) or c["file"] or cid
            trig = client.trigger_run(server, env_name, "scenario", arg=arg, holder=holder)
            run_id = int((trig or {}).get("id") or ((trig or {}).get("run") or {}).get("id") or 0)
            if not run_id:
                summary["ok"] = False
                summary["stage"] = "trigger_run"
                summary["error"] = f"触发 {cid} 未返回 run_id: {trig}"
                return False, summary

            # 轮询直至终态
            run_status = "running"
            run_deadline = time.time() + 900
            while time.time() < run_deadline:
                ro = (client.get_run(server, run_id) or {}).get("run") or {}
                run_status = str(ro.get("status") or "").lower()
                if run_status in ("done", "failed", "canceled", "error"):
                    break
                sleep_fn(5.0)

            rep = _fetch_report_with_retry(client, server, run_id, cid, sleep_fn=sleep_fn)
            rep_path = notes_dir / f"run_{run_id}_report.json"
            rep_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")

            rep_class = str(rep.get("class") or ("FAIL" if run_status != "done" else "PASS")).upper()
            verdict = normalize_ledger_verdict(rep_class, phase=c["phase"])
            case_fp = ledger.compute_case_fp(str(idir), c["file"]) if c["file"] else ""
            ledger.record_ledger(
                str(idir),
                cid,
                verdict=verdict,
                run_id=run_id,
                env_key=chosen_env_key,
                case_fp=case_fp,
                code_fp=code_fp,
                note=f"tier={c['tier']} class={rep_class} status={run_status}",
            )

            run_rec = {
                "id": cid,
                "tier": c["tier"],
                "run_id": run_id,
                "status": run_status,
                "class": rep_class,
                "verdict": verdict,
                "report": str(rep_path),
            }
            summary["runs"].append(run_rec)

            passed = verdict in ("passed", "red-expected")
            if not passed:
                summary["ok"] = False
                if fast_fail and c["tier"] in (1, 2):
                    summary["stopped_early"] = True
                    summary["stop_reason"] = f"Fast-Fail：Tier {c['tier']} 用例 {cid}（run {run_id}）失败（{rep_class}），跳过后续长用例"
                    break

        return bool(summary["ok"]), summary
    finally:
        if acquired and not keep_lease:
            _wait_for_active_runs_clear(client, server, env_name, sleep_fn=sleep_fn)
            rel = lease.release(chosen_env_key, restore=True, reason="wuan-auto-dev 收尾自动还原释放")
            if not rel.get("ok"):
                # 若首次释放与刚结束的 run 竞态，重新续租后重试一次还原释放
                sleep_fn(3.0)
                lease.acquire(chosen_env_key, note="wuan-auto-dev 还原重试")
                _wait_for_active_runs_clear(client, server, env_name, timeout_sec=20.0, sleep_fn=sleep_fn)
                rel = lease.release(chosen_env_key, restore=True, reason="wuan-auto-dev 还原重试释放")
            summary["release"] = rel
            summary["pending_restores"] = envplan.pending_restores(str(idir))
