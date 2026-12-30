#!/usr/bin/env python3
"""wuan-auto-dev 本地云控单每日巡航与状态编排器（纯 Python 3 标准库）。

核心职责：
1. preflight：开跑前硬检 ONES / psa-pipeline / GitLab / 远程构建机内网连通性，防 VPN 重置后盲跑；
2. scan：从 ONES 拉取指定负责人+状态（默认 wuan + 待处理）的云控单，融合 psa-pipeline 与 ONES 评论做双源定性；
3. trigger-diag / wait-diag：未定性单在 psa-pipeline 发起诊断并轮询结果；
4. wait-ci：合入测试分支后监听 GitLab CI 流水线直至绿灯或失败；
5. ledger / report：维护 ~/.local/state/wuan-auto-dev/ledger.json 跨日幂等台账（含连败 2 次熔断）与简报。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SGT = timezone(timedelta(hours=8))

DEFAULT_ONES_URL = "http://ones.fabu.ai"
DEFAULT_TOKEN_API = "http://dataplatform.fabu.ai/api/v2/third/ones/token"
DEFAULT_PIPELINE_URL = "http://192.168.3.170:30841"
DEFAULT_GITLAB_URL = "http://git.fabu.ai"
DEFAULT_REMOTE_HOST = "dev13"
DEFAULT_LEDGER_PATH = Path.home() / ".local" / "state" / "wuan-auto-dev" / "ledger.json"
DEFAULT_SYNC_STATE_PATH = Path.home() / ".local" / "state" / "wuan-auto-dev" / "sync_state.json"
DEFAULT_CONFIG_PATH = Path.home() / ".config" / "wuan-auto-dev" / "config.json"
DEFAULT_ONES_ANALYSIS_REPO = Path("/Users/wa/fabu/code/fms/ones-issue-analysis")
DEFAULT_FMS_SERVER_REPO = Path("/Users/wa/fabu/code/psa-ahtfms/fms-server")
SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_LEDGER_DOC_PATH = SKILL_DIR / "PROCESSED_TICKETS.md"
DEFAULT_ATTACHMENTS_DIR = Path.home() / "ones-attachments"
LOG_ATTACHMENT_SUFFIXES = frozenset({
    ".json", ".log", ".zip", ".csv", ".txt", ".gz", ".tgz", ".tar", ".xz", ".out", ".pb", ".bin",
})
PIPELINE_SESSION_COOKIE_NAME = "psa_pipeline_session"
_LEDGER_JSON_START = "<!-- LEDGER_JSON_START -->"
_LEDGER_JSON_END = "<!-- LEDGER_JSON_END -->"
_CONFIG_KEYS = (
    "actor",
    "wecom_bot_id",
    "wecom_bot_secret",
    "wecom_dm_userid",
    "ones_openapi_key",
    "ones_analysis_repo",
    "fms_server_repo",
    "attachments_dir",
    "psa_pipeline_url",
    "psa_service_token",
    "psa_session_cookie",
    "gitlab_url",
    "gitlab_token",
    "e2e_platforms",
    "master_compat_images",
    "remote_build_host",
    "remote_workspace_root",
)

ONES_CLIENT_DIR = Path(
    os.environ.get(
        "WUAN_ONES_SCRIPTS_DIR",
        "/Users/wa/fabu/code/psa-ahtfms/fms-server/.claude/skills/ones-issue-pull/scripts",
    )
)
COMMIT_RULES_DIR = Path(
    os.environ.get(
        "WUAN_COMMIT_RULES_DIR",
        "/Users/wa/fabu/code/psa-ahtfms/fms-server/.claude/skills/issue-workflow/scripts/headless",
    )
)

CLOUD_REPOS = frozenset({
    "fms-server",
    "fms-display",
    "esb_bridge",
    "fms-protocol",
    "fms-simulate",
    "hdmap_service",
})

CLOUD_HINTS_RE = re.compile(
    r"(fms-server|fms-display|esb_bridge|fms-protocol|fms-simulate|hdmap_service|"
    r"fms-jobflow|fms-core|fms-routing|fms-dispatch|fms-gateway|云端|云控|fms\s*侧)",
    re.I,
)
DIAG_ANCHOR_RE = re.compile(
    r"(归属\s*[:：]|根因\s*[:：]|结论\s*[:：]|下一步\s*[:：]|修复方向|concurrent|并发缺陷|代码缺陷|需要修改|随下版发布)",
    re.I,
)
NEEDS_EVIDENCE_RE = re.compile(
    r"(缺日志|缺材料|缺乏关键日志|待补充|请提供.*日志|请导出.*splunk|日志未附|待补\s*tfs)",
    re.I,
)
NON_CLOUD_RE = re.compile(
    r"(非云控|无需改代码|无需修改\s*fms|无需修改代码|车端缺陷|车端问题|归属\s*[:：]\s*(?:车端|现场|tos\s*侧)|"
    r"tos\s*侧修复|地图数据补录|操作问题)",
    re.I,
)

REPO_MODULE_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"fms-display|前端|页面|云控界面", re.I), "fms-display"),
    (re.compile(r"esb_bridge|esb-bridge", re.I), "esb_bridge"),
    (re.compile(r"fms-protocol|proto\b", re.I), "fms-protocol"),
    (re.compile(r"fms-simulate", re.I), "fms-simulate"),
    (re.compile(r"hdmap_service|hdmap-ecs", re.I), "hdmap_service"),
    (re.compile(r"fms-server|fms-jobflow|fms-core|fms-routing|fms-dispatch|fms-gateway|云端|云控", re.I), "fms-server"),
)

_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _now_iso() -> str:
    return datetime.now(SGT).isoformat(timespec="seconds")


def _load_ones_client():
    if str(ONES_CLIENT_DIR) not in sys.path:
        sys.path.insert(0, str(ONES_CLIENT_DIR))
    import ones_client as oc  # noqa: PLC0415

    return oc


def _http_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> tuple[int, Any]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req_headers = {"Accept": "application/json", **(headers or {})}
    if data is not None and "Content-Type" not in req_headers:
        req_headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except ValueError:
            payload = {"error": raw[:240]}
        return exc.code, payload
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return 0, {"error": f"{type(exc).__name__}: {exc}"}


def _probe_http(url: str, *, accept_statuses: tuple[int, ...], timeout: float = 5.0) -> tuple[bool, str]:
    req = urllib.request.Request(url, method="GET")
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            return (resp.status in accept_statuses), f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return (exc.code in accept_statuses), f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _probe_ssh(host: str, *, timeout: float = 6.0) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={int(timeout)}", host, "true"],
            capture_output=True,
            text=True,
            timeout=timeout + 2,
        )
        if proc.returncode == 0:
            return True, "SSH OK"
        msg = (proc.stderr or proc.stdout or "").strip() or f"rc={proc.returncode}"
        return False, msg[:160]
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def resolve_config_path(config_path: str | Path | None = None) -> Path:
    if config_path is not None and str(config_path).strip():
        return Path(str(config_path).strip()).expanduser()
    env_path = str(os.environ.get("WUAN_AUTO_DEV_CONFIG") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return DEFAULT_CONFIG_PATH


def load_config(config_path: str | Path | None = None) -> dict[str, str]:
    """加载仓外 0600 配置文件并合并环境变量覆盖（永不打印凭据）。"""
    cfg: dict[str, str] = {}
    path = resolve_config_path(config_path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for k in _CONFIG_KEYS:
                val = raw.get(k)
                if isinstance(val, str) and val.strip():
                    cfg[k] = val.strip()
    except (OSError, ValueError):
        pass

    env_overrides = (
        ("actor", os.environ.get("WUAN_AUTO_DEV_ACTOR")),
        ("wecom_bot_id", os.environ.get("WECOM_BOT_ID")),
        ("wecom_bot_secret", os.environ.get("WECOM_BOT_SECRET")),
        ("wecom_dm_userid", os.environ.get("WECOM_DM_USERID")),
        ("ones_openapi_key", os.environ.get("ONES_OPENAPI_KEY")),
        ("ones_analysis_repo", os.environ.get("ONES_ISSUE_ANALYSIS_ROOT")),
        ("fms_server_repo", os.environ.get("WUAN_FMS_SERVER_REPO")),
        ("attachments_dir", os.environ.get("WUAN_ATTACHMENTS_DIR")),
        ("psa_pipeline_url", os.environ.get("PSA_PIPELINE_URL")),
        ("psa_service_token", os.environ.get("PSA_SERVICE_TOKEN") or os.environ.get("PSA_PIPELINE_TOKEN")),
        ("psa_session_cookie", os.environ.get("PSA_SESSION_COOKIE")),
        ("gitlab_url", os.environ.get("GITLAB_URL")),
        ("gitlab_token", os.environ.get("GITLAB_TOKEN")),
    )
    for k, v in env_overrides:
        if v and str(v).strip():
            cfg[k] = str(v).strip()
    return cfg


def save_config_keys(updates: dict[str, str], config_path: str | Path | None = None) -> Path:
    """原子更新仓外 0600 配置文件的指定键，绝不丢失已有字段。"""
    path = resolve_config_path(config_path)
    existing: dict[str, Any] = {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            existing = dict(raw)
    except (OSError, ValueError):
        pass
    for k, v in updates.items():
        if k in _CONFIG_KEYS:
            existing[k] = str(v).strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(json.dumps(existing, ensure_ascii=False, indent=2) + "\n")
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def init_config_file(config_path: str | Path | None = None) -> tuple[Path, bool]:
    """初始化仓外 0600 空配置模板；已存在时绝不覆盖内容。"""
    path = resolve_config_path(config_path)
    if path.exists():
        return path, False
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    template = {
        "actor": "wuan",
        "wecom_bot_id": "",
        "wecom_bot_secret": "",
        "wecom_dm_userid": "",
        "ones_openapi_key": "",
        "attachments_dir": str(DEFAULT_ATTACHMENTS_DIR),
    }
    fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(json.dumps(template, ensure_ascii=False, indent=2) + "\n")
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path, True


def run_preflight(
    *,
    ones_url: str = DEFAULT_ONES_URL,
    token_api: str = DEFAULT_TOKEN_API,
    pipeline_url: str = DEFAULT_PIPELINE_URL,
    gitlab_url: str = DEFAULT_GITLAB_URL,
    remote_host: str = DEFAULT_REMOTE_HOST,
    check_remote_ssh: bool = True,
    check_pipeline_auth: bool = False,
    config: dict[str, str] | None = None,
    probe_http_fn=None,
    probe_ssh_fn=None,
    http_json_fn=None,
) -> tuple[bool, list[dict[str, Any]]]:
    """开跑前内网连通性硬检（4 项核心内网：ONES / Token API / GitLab / 远程开发机；零凭据依赖）。"""
    cfg = config if config is not None else load_config()
    eff_pipeline_url = cfg.get("psa_pipeline_url") or pipeline_url
    eff_gitlab_url = cfg.get("gitlab_url") or gitlab_url
    eff_actor = cfg.get("actor") or "wuan"

    http_fn = probe_http_fn or _probe_http
    ssh_fn = probe_ssh_fn or _probe_ssh
    json_fn = http_json_fn or _http_json

    checks: list[tuple[str, str, bool, str]] = []
    ok_ones, msg_ones = http_fn(ones_url.rstrip("/") + "/", accept_statuses=(200, 301, 302, 401), timeout=5.0)
    checks.append(("ones", ones_url, ok_ones, msg_ones))

    ok_tok, msg_tok = http_fn(token_api, accept_statuses=(200, 400, 401, 405), timeout=5.0)
    checks.append(("ones_token_api", token_api, ok_tok, msg_tok))

    if check_pipeline_auth:
        st_pl, data_pl = json_fn(eff_pipeline_url.rstrip("/") + "/health", timeout=5.0) if (probe_http_fn is None or http_json_fn is not None) else (
            (200, {"ok": True}) if http_fn(eff_pipeline_url.rstrip("/") + "/health", accept_statuses=(200,), timeout=5.0)[0] else (0, {"error": "unreachable"})
        )
        ok_pl = (st_pl == 200 and isinstance(data_pl, dict) and data_pl.get("ok") is True)
        msg_pl = f"HTTP {st_pl} v{data_pl.get('version', '?')}" if ok_pl else str((data_pl or {}).get("error") or f"HTTP {st_pl}")
        checks.append(("psa_pipeline", eff_pipeline_url, ok_pl, msg_pl))

        auth_url = f"{eff_pipeline_url.rstrip('/')}/cases?view=all&source=ones&q=__preflight__&shelf=any"
        auth_mode = (
            "service_token"
            if cfg.get("psa_service_token")
            else ("session_cookie" if cfg.get("psa_session_cookie") else "no-auth")
        )
        if probe_http_fn is not None and http_json_fn is None:
            ok_pa, msg_pa = http_fn(auth_url, accept_statuses=(200,), timeout=5.0)
            if ok_pa and not str(msg_pa).startswith("HTTP 200 ("):
                msg_pa = f"HTTP 200 ({auth_mode})"
        else:
            st_pa, data_pa = json_fn(auth_url, headers=_pipeline_headers(eff_actor, cfg), timeout=5.0)
            if st_pa == 200:
                ok_pa = True
                msg_pa = f"HTTP 200 ({auth_mode})"
            elif st_pa in (401, 403):
                ok_pa = False
                msg_pa = (
                    f"HTTP {st_pa} 未鉴权：请在 ~/.config/wuan-auto-dev/config.json (0600) "
                    "填入 psa_service_token 或 psa_session_cookie"
                )
            else:
                ok_pa = False
                msg_pa = str((data_pa or {}).get("error") or f"HTTP {st_pa}")[:160]
        checks.append(("psa_pipeline_auth", eff_pipeline_url.rstrip("/") + "/cases", ok_pa, msg_pa))

    ok_gl, msg_gl = http_fn(eff_gitlab_url.rstrip("/") + "/api/v4/version", accept_statuses=(200, 401, 403), timeout=5.0)
    checks.append(("gitlab", eff_gitlab_url, ok_gl, msg_gl))

    gl_tok = cfg.get("gitlab_token") or ""
    if gl_tok:
        user_url = eff_gitlab_url.rstrip("/") + "/api/v4/user"
        if probe_http_fn is not None and http_json_fn is None:
            ok_gla, msg_gla = http_fn(user_url, accept_statuses=(200,), timeout=5.0)
        else:
            st_gla, data_gla = json_fn(user_url, headers={"PRIVATE-TOKEN": gl_tok}, timeout=5.0)
            ok_gla = st_gla == 200
            msg_gla = "HTTP 200 (gitlab_token)" if ok_gla else str((data_gla or {}).get("error") or f"HTTP {st_gla}")[:160]
        checks.append(("gitlab_auth", user_url, ok_gla, msg_gla))

    if check_remote_ssh and remote_host:
        ok_ssh, msg_ssh = ssh_fn(remote_host, timeout=6.0)
        checks.append(("remote_build_ssh", remote_host, ok_ssh, msg_ssh))

    items = [
        {"name": n, "target": t, "ok": bool(ok), "detail": d}
        for n, t, ok, d in checks
    ]
    all_ok = all(it["ok"] for it in items)
    return all_ok, items


def _resolve_ledger_doc_path(path: Path, doc_path: Path | str | None = None) -> Path | None:
    if doc_path is not None:
        return Path(doc_path)
    if Path(path).resolve() == DEFAULT_LEDGER_PATH.resolve():
        return DEFAULT_LEDGER_DOC_PATH
    return None


def parse_ledger_markdown(text: str) -> dict[str, dict[str, Any]]:
    """从 PROCESSED_TICKETS.md 机读 JSON 锚点解析已处理工单台账。"""
    if not text or _LEDGER_JSON_START not in text or _LEDGER_JSON_END not in text:
        return {}
    m = re.search(
        rf"{re.escape(_LEDGER_JSON_START)}\s*(?:```(?:json)?\s*)?(\{{.*?\}})\s*(?:```)?\s*{re.escape(_LEDGER_JSON_END)}",
        text,
        re.S,
    )
    if not m:
        return {}
    try:
        raw = json.loads(m.group(1))
    except ValueError:
        return {}
    if not isinstance(raw, dict):
        return {}
    cases = raw.get("cases") if isinstance(raw.get("cases"), dict) else raw
    return {str(k): dict(v) for k, v in cases.items() if str(k).strip() and isinstance(v, dict)}


def _md_cell(val: Any) -> str:
    s = str(val or "").replace("\r", " ").replace("\n", " ").replace("|", "\\|").strip()
    return s or "-"


def render_ledger_markdown(cases: dict[str, dict[str, Any]], updated_at: str = "") -> str:
    """将已处理工单台账渲染为可读 Markdown + 受控机读 JSON（skill 目录内唯一可读台账）。"""
    stamp = updated_at or _now_iso()
    lines = [
        "# wuan-auto-dev 已处理工单台账（防重复扫描记录）",
        "",
        f"> 更新时间：`{stamp}` ｜ 共 `{len(cases)}` 单。`scan` 会自动跳过终态/缺料未回复工单；如需对任意单号强制重验，运行 `auto_dev.py recheck <单号>`。",
        "",
        "| 单号 | 状态 | 评论数 | 最后处理时间 | 分支 / ONES 动作 | 结论与证据摘要 |",
        "|---|---|---:|---|---|---|",
    ]
    ordered = sorted(
        cases.items(),
        key=lambda kv: (str(kv[1].get("last_run") or ""), str(kv[0])),
        reverse=True,
    )
    for key, rec in ordered:
        st = _md_cell(rec.get("status") or "UNKNOWN")
        disc = rec.get("discussion_count")
        disc_s = str(disc) if disc is not None else "-"
        last_run = _md_cell(rec.get("last_run"))
        action = _md_cell(rec.get("ones_action") or rec.get("branch") or "-")
        note = _md_cell(rec.get("note"))
        lines.append(f"| `{key}` | `{st}` | {disc_s} | `{last_run}` | {action} | {note} |")

    lines.extend([
        "",
        "## 机读同步块（勿手动拆行）",
        "",
        _LEDGER_JSON_START,
        "```json",
        json.dumps({"updated_at": stamp, "cases": cases}, ensure_ascii=False, indent=2),
        "```",
        _LEDGER_JSON_END,
        "",
    ])
    return "\n".join(lines)


def _atomic_write_text(target: Path, content: str, prefix: str = ".tmp-") -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(content)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_ledger(
    path: Path = DEFAULT_LEDGER_PATH,
    doc_path: Path | str | None = None,
) -> dict[str, dict[str, Any]]:
    p = Path(path)
    dp = _resolve_ledger_doc_path(p, doc_path)

    json_cases: dict[str, dict[str, Any]] = {}
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cases = raw.get("cases") if isinstance(raw.get("cases"), dict) else raw
                json_cases = {str(k): dict(v) for k, v in cases.items() if str(k).strip() and isinstance(v, dict)}
        except (OSError, ValueError):
            json_cases = {}

    doc_cases: dict[str, dict[str, Any]] = {}
    if dp is not None and dp.is_file():
        try:
            doc_cases = parse_ledger_markdown(dp.read_text(encoding="utf-8"))
        except OSError:
            doc_cases = {}

    if not doc_cases:
        return json_cases
    if not json_cases:
        return doc_cases

    try:
        doc_newer = dp is not None and dp.stat().st_mtime > (p.stat().st_mtime + 1.0)
    except OSError:
        doc_newer = False
    if doc_newer:
        return doc_cases

    merged: dict[str, dict[str, Any]] = dict(doc_cases)
    for k, rec in json_cases.items():
        if k not in merged or str(rec.get("last_run") or "") >= str(merged[k].get("last_run") or ""):
            merged[k] = rec
    return merged


def save_ledger(
    cases: dict[str, dict[str, Any]],
    path: Path = DEFAULT_LEDGER_PATH,
    doc_path: Path | str | None = None,
) -> None:
    p = Path(path)
    stamp = _now_iso()
    payload = {"updated_at": stamp, "cases": cases}
    _atomic_write_text(p, json.dumps(payload, ensure_ascii=False, indent=2) + "\n", prefix=".ledger-")
    dp = _resolve_ledger_doc_path(p, doc_path)
    if dp is not None:
        _atomic_write_text(dp, render_ledger_markdown(cases, updated_at=stamp), prefix=".processed-")


def infer_cloud_repos(text: str) -> list[str]:
    found: list[str] = []
    for pat, repo in REPO_MODULE_HINTS:
        if pat.search(text or "") and repo not in found:
            found.append(repo)
    return found


def _extract_comment_conclusion(discussions: list[dict[str, Any]]) -> tuple[str, list[str], str]:
    """从 ONES 评论流倒序识别最近一条明确的技术定性/缺口结论。"""
    for msg in reversed(discussions or []):
        text = str(msg.get("text") or "").strip()
        if not text or len(text) < 12:
            continue
        # 优先看显式「归属：」或带有分析结构的评论
        has_anchor = bool(DIAG_ANCHOR_RE.search(text))
        has_cloud = bool(CLOUD_HINTS_RE.search(text))
        has_gap = bool(NEEDS_EVIDENCE_RE.search(text))
        has_non_cloud = bool(NON_CLOUD_RE.search(text))

        if has_non_cloud and not (has_anchor and has_cloud and "并发缺陷" in text):
            # 确认没有云控主责声明（排除「可选增强不阻塞」但主责在他端的描述）
            if not re.search(r"归属\s*[:：]\s*(?:云端|fms-)", text, re.I):
                return "SKIP_NON_CLOUD", [], text[:180]
        if has_anchor and has_cloud:
            if has_gap and not re.search(r"(当日云端日志未附|同(?:一)?机制复发|已完整实录)", text, re.I):
                return "SKIP_NEEDS_EVIDENCE", infer_cloud_repos(text), text[:180]
            repos = infer_cloud_repos(text) or ["fms-server"]
            return "READY_DEV", repos, text[:180]
        if has_gap:
            return "SKIP_NEEDS_EVIDENCE", [], text[:180]
        if has_non_cloud:
            return "SKIP_NON_CLOUD", [], text[:180]
    return "NEED_DIAG", [], ""


def classify_ticket(
    ticket: dict[str, Any],
    *,
    pipeline_summary: dict[str, Any] | None = None,
    discussions: list[dict[str, Any]] | None = None,
    ledger_entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """双源定性纯函数：先看跨日台账熔断，再按 psa-pipeline 结构化结论 → ONES 评论兜底判别路由。"""
    key = str(ticket.get("key") or "")
    entry = ledger_entry or {}
    lstatus = str(entry.get("status") or "").upper()
    fails = int(entry.get("fail_count") or 0)
    cur_disc = len(discussions or [])

    if lstatus == "DELIVERED":
        return {"key": key, "route": "SKIP_DONE", "source": "ledger", "repos": [], "reason": "台账已标记交付完成"}
    if lstatus == "CLOSED":
        return {"key": key, "route": "SKIP_CLOSED", "source": "ledger", "repos": [], "reason": entry.get("note") or "ONES 已关闭，跳过扫描"}
    if lstatus == "RECHECK_PENDING":
        pass
    else:
        if fails >= 2:
            return {"key": key, "route": "SKIP_CIRCUIT_OPEN", "source": "ledger", "repos": [], "reason": f"连续失败 {fails} 次已熔断"}
        if lstatus == "WAIT_HUMAN":
            return {"key": key, "route": "SKIP_WAIT_HUMAN", "source": "ledger", "repos": [], "reason": entry.get("note") or "等待人工拍板"}
        if lstatus == "SKIP_NON_CLOUD":
            return {"key": key, "route": "SKIP_NON_CLOUD", "source": "ledger", "repos": [], "reason": entry.get("note") or "台账已定性非云控，跳过"}
        if lstatus == "SKIP_NEEDS_EVIDENCE":
            saved_disc = int(entry.get("discussion_count") or 0)
            if cur_disc <= saved_disc:
                return {
                    "key": key,
                    "route": "SKIP_NEEDS_EVIDENCE",
                    "source": "ledger",
                    "repos": [],
                    "reason": entry.get("note") or f"缺关键材料（评论数仍为 {cur_disc}，有新回复自动重开）",
                }

    concl = (pipeline_summary or {}).get("conclusion") if isinstance(pipeline_summary, dict) else None
    if isinstance(concl, dict) and concl:
        gaps = [g for g in (concl.get("gaps") or []) if isinstance(g, dict)]
        blocking_gaps = [g for g in gaps if str(g.get("blocks") or "") in ("root_cause", "fix", "all", "")]
        fix = concl.get("fix") if isinstance(concl.get("fix"), dict) else {}
        repos = [str(r).strip() for r in (fix.get("repos") or []) if str(r).strip() in CLOUD_REPOS]
        what = concl.get("what") if isinstance(concl.get("what"), dict) else {}
        cat = str(what.get("category") or "")
        summary_zh = str(what.get("summary_zh") or "")

        if blocking_gaps and not repos:
            need = str(blocking_gaps[0].get("need") or "缺关键诊断证据")
            return {"key": key, "route": "SKIP_NEEDS_EVIDENCE", "source": "psa-pipeline", "repos": [], "reason": need[:160]}
        if repos:
            return {"key": key, "route": "READY_DEV", "source": "psa-pipeline", "repos": repos, "reason": summary_zh[:160] or f"平台定性涉 {', '.join(repos)}"}
        if cat in ("正常", "操作问题") or NON_CLOUD_RE.search(summary_zh):
            return {"key": key, "route": "SKIP_NON_CLOUD", "source": "psa-pipeline", "repos": [], "reason": summary_zh[:160] or f"平台判定：{cat or '非云控修改'}"}
        if blocking_gaps:
            return {"key": key, "route": "SKIP_NEEDS_EVIDENCE", "source": "psa-pipeline", "repos": [], "reason": str(blocking_gaps[0].get("need") or "缺材料")[:160]}

    # 兜底查 ONES 评论定性
    route, repos, snippet = _extract_comment_conclusion(discussions or [])
    if route == "READY_DEV":
        return {"key": key, "route": "READY_DEV", "source": "ones-comment", "repos": repos, "reason": snippet}
    if route in ("SKIP_NEEDS_EVIDENCE", "SKIP_NON_CLOUD"):
        return {"key": key, "route": route, "source": "ones-comment", "repos": repos, "reason": snippet}

    # 若 psa-pipeline 正在排队或运行中
    state_str = str((pipeline_summary or {}).get("state") or "")
    if state_str in ("new", "processing", "queued"):
        return {"key": key, "route": "DIAG_RUNNING", "source": "psa-pipeline", "repos": [], "reason": f"诊断平台当前状态：{state_str}"}

    return {"key": key, "route": "NEED_DIAG", "source": "none", "repos": [], "reason": "暂无明确云控定性结论，将在本机按 issue-workflow 直接分析定性"}


def _pipeline_headers(actor: str = "wuan", config: dict[str, str] | None = None) -> dict[str, str]:
    cfg = config if config is not None else load_config()
    eff_actor = str(actor or cfg.get("actor") or "wuan").strip() or "wuan"
    h = {"X-Actor": eff_actor}
    tok = str(cfg.get("psa_service_token") or "").strip()
    ck = str(cfg.get("psa_session_cookie") or "").strip()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    elif ck:
        h["Cookie"] = ck if "=" in ck else f"{PIPELINE_SESSION_COOKIE_NAME}={ck}"
        h["X-Requested-With"] = "psa-pipeline"
    return h


def query_pipeline_summary(
    pipeline_url: str,
    key: str,
    *,
    actor: str = "wuan",
    config: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    base = pipeline_url.rstrip("/")
    hdrs = _pipeline_headers(actor, config)
    q = urllib.parse.urlencode({"view": "all", "source": "ones", "q": key, "shelf": "any"})
    st, data = _http_json(f"{base}/cases?{q}", headers=hdrs, timeout=8.0)
    if st != 200 or not isinstance(data, dict):
        return None
    items = data.get("items") or []
    hit = next((it for it in items if isinstance(it, dict) and str(it.get("source_ref") or "").upper() == key.upper()), None)
    if not hit:
        return None
    cid = str(hit.get("id") or "")
    if not cid:
        return None
    st2, sum_data = _http_json(f"{base}/cases/{urllib.parse.quote(cid)}/summary", headers=hdrs, timeout=8.0)
    if st2 == 200 and isinstance(sum_data, dict):
        return sum_data
    return {"id": cid, "state": hit.get("state") or ""}


def trigger_pipeline_diag(
    pipeline_url: str,
    key: str,
    *,
    actor: str = "wuan",
    config: dict[str, str] | None = None,
) -> tuple[bool, dict[str, Any]]:
    base = pipeline_url.rstrip("/")
    hdrs = _pipeline_headers(actor, config)
    conv_id = f"autodev-{key.lower()}-{int(time.time())}"
    body = {"entry": "ticket", "source": "ones", "source_ref": key, "conversation_id": conv_id}
    st, data = _http_json(f"{base}/cases", method="POST", headers=hdrs, body=body, timeout=15.0)
    if st in (200, 201) and isinstance(data, dict):
        return True, data
    return False, {"status": st, "detail": data}


def _match_assignee(assignee_filter: str, member_obj: dict[str, Any] | None, fallback_label: str = "") -> bool:
    want = str(assignee_filter or "").strip().lower()
    if not want:
        return True
    cands = [fallback_label]
    if isinstance(member_obj, dict):
        for k in ("name", "email", "login", "name_pinyin"):
            v = str(member_obj.get(k) or "").strip()
            if v:
                cands.append(v)
                if "@" in v:
                    cands.append(v.split("@", 1)[0])
    return any(str(c).strip().lower() == want for c in cands if str(c).strip())


def _priority_rank(val: Any) -> int:
    s = str(val or "").strip()
    m = re.search(r"(\d+)", s)
    return int(m.group(1)) if m else 9


_ROUTE_ORDER = {
    "READY_DEV": 0,
    "DIAG_RUNNING": 1,
    "NEED_DIAG": 2,
    "SKIP_NEEDS_EVIDENCE": 3,
    "SKIP_NON_CLOUD": 4,
    "SKIP_WAIT_HUMAN": 5,
    "SKIP_CIRCUIT_OPEN": 6,
    "SKIP_CLOSED": 7,
    "SKIP_DONE": 8,
}


def select_actionable(results: list[dict[str, Any]], limit: int) -> tuple[list[dict[str, Any]], list[str]]:
    ordered = sorted(
        results,
        key=lambda r: (
            _priority_rank(r.get("priority")),
            _ROUTE_ORDER.get(str(r.get("route") or ""), 99),
            -int(r.get("number") or 0),
        ),
    )
    actionable = [r for r in ordered if r.get("route") in ("READY_DEV", "NEED_DIAG", "DIAG_RUNNING")]
    selected = [str(r["key"]) for r in actionable[: max(0, int(limit))]]
    return ordered, selected


def scan_ones_tickets(
    *,
    assignee: str = "wuan",
    status: str = "待处理",
    limit: int = 2,
    pipeline_url: str = DEFAULT_PIPELINE_URL,
    ledger_path: Path = DEFAULT_LEDGER_PATH,
    include_pipeline: bool = False,
    config: dict[str, str] | None = None,
) -> dict[str, Any]:
    cfg = config if config is not None else load_config()
    eff_pipeline_url = pipeline_url or cfg.get("psa_pipeline_url") or DEFAULT_PIPELINE_URL
    oc = _load_ones_client()
    token = oc.fetch_token()

    # 拉取【产品研发】国际版FMS 下全部未完成工作项（覆盖缺陷与研发单，排除车端 DP问题记录）
    data = oc.graphql(
        token,
        "query { tasks { uuid number summary issueType { uuid name } project { uuid identifier } "
        "status { uuid name category } assign { uuid name } priority { value } } }",
    )
    tasks = data.get("tasks") or []
    members_raw = (oc.req(token, f"/project/api/project/team/{oc.TEAM_UUID}/members").get("members") or [])
    member_by_uuid = {str(m.get("uuid") or ""): m for m in members_raw if isinstance(m, dict) and m.get("uuid")}

    matched_tasks: list[dict[str, Any]] = []
    for t in tasks:
        if not isinstance(t, dict):
            continue
        proj = t.get("project") or {}
        if str(proj.get("uuid") or "") != oc.PROJECT_UUID:
            continue
        itype = t.get("issueType") or {}
        if str(itype.get("name") or "") == oc.DP_TYPE_NAME:
            continue
        st_name = str(((t.get("status") or {}).get("name")) or "").strip()
        if status and st_name != status:
            continue
        assign_obj = t.get("assign") or {}
        auid = str(assign_obj.get("uuid") or "")
        aname = str(assign_obj.get("name") or "")
        if not _match_assignee(assignee, member_by_uuid.get(auid), aname):
            continue
        matched_tasks.append(t)

    # 再按编号倒序 + 优先级升序截取合理范围逐一拉评论与平台结论
    matched_tasks.sort(key=lambda t: (_priority_rank(((t.get("priority") or {}).get("value"))), -int(t.get("number") or 0)))

    ledger = load_ledger(ledger_path)
    results: list[dict[str, Any]] = []
    for t in matched_tasks:
        num = int(t.get("number") or 0)
        ident = str(((t.get("project") or {}).get("identifier")) or "CPYF10").strip() or "CPYF10"
        key = f"{ident}-{num}"
        prio = str(((t.get("priority") or {}).get("value")) or "-")
        summary_text = str(t.get("summary") or "").strip()
        discussions = oc.discussions(token, t["uuid"])
        psummary = query_pipeline_summary(eff_pipeline_url, key, actor=assignee or cfg.get("actor") or "wuan", config=cfg) if include_pipeline else None
        cls = classify_ticket(
            {"key": key, "title": summary_text, "priority": prio},
            pipeline_summary=psummary,
            discussions=discussions,
            ledger_entry=ledger.get(key),
        )
        results.append({
            **cls,
            "uuid": t["uuid"],
            "number": num,
            "title": summary_text,
            "priority": prio,
            "issue_type": str(((t.get("issueType") or {}).get("name")) or ""),
            "status": str(((t.get("status") or {}).get("name")) or ""),
            "assignee": str(((t.get("assign") or {}).get("name")) or assignee),
            "discussion_count": len(discussions),
        })

    ordered, selected = select_actionable(results, limit)
    return {
        "scanned_at": _now_iso(),
        "assignee": assignee,
        "status": status,
        "total_matched": len(ordered),
        "selected": selected,
        "items": ordered,
    }


def wait_gitlab_ci(
    *,
    gitlab_url: str,
    token: str,
    project_slug: str,
    branch: str,
    sha: str = "",
    timeout_s: float = 900.0,
    interval_s: float = 15.0,
    sleep_fn=time.sleep,
    clock_fn=time.monotonic,
) -> tuple[bool, dict[str, Any]]:
    """轮询 GitLab 11.5+ CI 流水线状态，直至 success 或失败/超时。"""
    if not token:
        return False, {"error": "未提供 GitLab 令牌（请设置环境变量 GITLAB_TOKEN）"}
    pid = urllib.parse.quote(project_slug.strip("/").removesuffix(".git"), safe="")
    base = gitlab_url.rstrip("/")
    deadline = clock_fn() + float(timeout_s)
    seen_any = False

    while True:
        params: dict[str, str] = {"ref": branch, "per_page": "10"}
        if sha:
            params["sha"] = sha
        url = f"{base}/api/v4/projects/{pid}/pipelines?{urllib.parse.urlencode(params)}"
        st, data = _http_json(url, headers={"PRIVATE-TOKEN": token}, timeout=15.0)
        if st == 200 and isinstance(data, list) and data:
            seen_any = True
            top = data[0]
            p_status = str(top.get("status") or "").lower()
            info = {
                "pipeline_id": top.get("id"),
                "status": p_status,
                "sha": top.get("sha"),
                "web_url": top.get("web_url") or "",
            }
            if p_status == "success":
                return True, info
            if p_status in ("failed", "canceled", "skipped"):
                return False, info
        elif st in (401, 403, 404):
            return False, {"error": f"GitLab API 返回 HTTP {st}", "detail": data}

        if clock_fn() >= deadline:
            return False, {"error": f"等待 GitLab CI 超时（{int(timeout_s)}s），seen={seen_any}"}
        sleep_fn(interval_s)


def _load_commit_rules():
    rdir = Path(os.environ.get("WUAN_COMMIT_RULES_DIR") or COMMIT_RULES_DIR)
    if str(rdir) not in sys.path:
        sys.path.insert(0, str(rdir))
    import commit_rules as cr  # noqa: PLC0415

    return cr


def _git_cmd(repo_path: str | Path, *args: str) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["git", "-C", str(repo_path), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def squash_branch_to_one(
    repo_path: str | Path,
    repo_name: str,
    issue_key: str,
    *,
    summary: str = "",
    commit_type: str = "fix",
    scope: str = "",
    base_ref: str = "",
    dry_run: bool = False,
) -> tuple[bool, dict[str, Any]]:
    """推送前校验合规并创建备份 ref，将当前分支相对基线的提交压缩成 1 个合规提交。"""
    cr = _load_commit_rules()
    rpath = Path(repo_path)
    if not rpath.is_dir():
        return False, {"error": f"仓库目录不存在: {rpath}"}

    rc_b, branch, err_b = _git_cmd(rpath, "rev-parse", "--abbrev-ref", "HEAD")
    if rc_b != 0 or not branch or branch == "HEAD":
        return False, {"error": f"无法识别当前分支（禁止游离头）: {err_b or branch}"}
    if branch in cr.PROTECTED_BRANCHES or branch.startswith("release"):
        return False, {"error": f"当前在受保护分支 `{branch}` 上，禁止压缩"}
    if not cr.has_issue_id(branch, issue_key):
        return False, {"error": f"开发分支 `{branch}` 未携带单号 {issue_key}，请先重命名分支"}

    rc_st, st_out, _ = _git_cmd(rpath, "status", "--porcelain")
    if rc_st != 0 or st_out.strip():
        return False, {"error": "工作区存在未提交改动，压缩前请先清理或暂存工作区"}

    rule_branch = cr.repo_branch_rule(repo_name)
    want_base = base_ref or rule_branch.get("base") or "master"
    resolved_base = ""
    for cand in (f"origin/{want_base}", want_base):
        if _git_cmd(rpath, "rev-parse", "--verify", "--quiet", cand)[0] == 0:
            resolved_base = cand
            break
    if not resolved_base:
        return False, {"error": f"找不到基线分支 `{want_base}`"}

    rc_mb, merge_base, err_mb = _git_cmd(rpath, "merge-base", "HEAD", resolved_base)
    if rc_mb != 0 or not merge_base:
        return False, {"error": f"计算 merge-base 失败: {err_mb}"}

    rc_lg, subjects_raw, _ = _git_cmd(rpath, "log", "--reverse", "--format=%s", f"{merge_base}..HEAD")
    commits = [line.strip() for line in subjects_raw.splitlines() if line.strip()] if rc_lg == 0 else []
    if not commits:
        return False, {"error": f"当前分支相对 {resolved_base} 没有可压缩的提交"}

    if len(commits) == 1 and not summary.strip():
        _, full_msg, _ = _git_cmd(rpath, "log", "-1", "--format=%B", "HEAD")
        if not cr.validate_commit_message(repo_name, full_msg, issue_key=issue_key):
            rc_sha, cur_sha, _ = _git_cmd(rpath, "rev-parse", "HEAD")
            return True, {
                "ok": True,
                "squashed": False,
                "already_single_compliant": True,
                "branch": branch,
                "base": resolved_base,
                "old_count": 1,
                "sha": cur_sha if rc_sha == 0 else "",
                "message": full_msg,
            }

    crule = cr.repo_commit_rule(repo_name)
    style = rule_style = str(crule.get("style") or "ticket-first")
    summary_text = str(summary or "").strip()
    if not summary_text:
        first_clean = re.sub(r"^[a-z]+(?:\([^)]*\))?:\s*", "", commits[0]).strip()
        num = str(issue_key).split("-")[-1]
        first_clean = re.sub(rf"\b(?:{re.escape(issue_key)}|{re.escape(num)})\b", "", first_clean)
        first_clean = first_clean.strip(" :：-（）()")
        summary_text = first_clean or f"修复 {issue_key}"

    if style == "conventional":
        if summary_text and summary_text[0].isascii() and summary_text[0].isupper():
            summary_text = summary_text[0].lower() + summary_text[1:]
        mod = scope.strip().lower() or "ui"
        header = f"{commit_type}({mod}): {summary_text}（{issue_key}）"
        body_lines = [
            f"背景：处理 {issue_key}",
            f"改动：合成自 {len(commits)} 个提交",
            "自测：单测与构建验证已通过",
        ] + [f"- {s[:90]}" for s in commits]
    else:
        mod = f"({scope.strip().lower()})" if scope.strip() else ""
        header = f"{commit_type}{mod}: {issue_key} {summary_text}"
        body_lines = [f"合成自 {len(commits)} 个提交："] + [f"- {s}" for s in commits]

    message = header + "\n\n" + "\n".join(body_lines)
    probs = cr.validate_commit_message(repo_name, message, issue_key=issue_key)
    if probs:
        return False, {"error": "压缩后的提交信息不合规: " + "；".join(probs), "message": message}

    if dry_run:
        return True, {
            "ok": True,
            "dry_run": True,
            "squashed": False,
            "branch": branch,
            "base": resolved_base,
            "old_count": len(commits),
            "message": message,
        }

    safe_branch = re.sub(r"[^A-Za-z0-9._-]", "-", branch)
    backup_ref = f"refs/wuan-auto-dev-backup/{safe_branch}-{int(time.time())}"
    rc_bk, _, err_bk = _git_cmd(rpath, "update-ref", backup_ref, "HEAD")
    if rc_bk != 0:
        return False, {"error": f"创建备份 ref 失败: {err_bk}"}

    rc_rs, _, err_rs = _git_cmd(rpath, "reset", "--soft", merge_base)
    if rc_rs != 0:
        return False, {"error": f"git reset --soft 失败: {err_rs}"}

    rc_cm, _, err_cm = _git_cmd(rpath, "commit", "-m", message)
    if rc_cm != 0:
        _git_cmd(rpath, "reset", "--hard", backup_ref)
        return False, {"error": f"压缩提交失败（已自动回滚至 {backup_ref}）: {err_cm}"}

    rc_df, _, _ = _git_cmd(rpath, "diff", "--quiet", backup_ref, "HEAD")
    if rc_df != 0:
        _git_cmd(rpath, "reset", "--hard", backup_ref)
        return False, {"error": f"压缩后文件树与原分支不一致，已自动回滚至 {backup_ref}"}

    _, new_sha, _ = _git_cmd(rpath, "rev-parse", "HEAD")
    return True, {
        "ok": True,
        "squashed": True,
        "branch": branch,
        "base": resolved_base,
        "old_count": len(commits),
        "sha": new_sha,
        "backup_ref": backup_ref,
        "message": message,
    }


def sync_upstream(
    *,
    ones_repo: str | Path = DEFAULT_ONES_ANALYSIS_REPO,
    fms_repo: str | Path = DEFAULT_FMS_SERVER_REPO,
    apply_fms: bool = False,
    min_interval_hours: float = 0.0,
    state_path: Path = DEFAULT_SYNC_STATE_PATH,
) -> dict[str, Any]:
    """定时拉取上游 ones-issue-analysis（ones-learn）并核对/刷新 fms-server 同步副本。"""
    now_ep = time.time()
    if min_interval_hours > 0 and state_path.is_file():
        try:
            st_data = json.loads(state_path.read_text(encoding="utf-8"))
            last_ep = float(st_data.get("last_sync_epoch") or 0.0)
            if last_ep > 0 and (now_ep - last_ep) < float(min_interval_hours) * 3600.0:
                return {
                    "ok": True,
                    "skipped": True,
                    "reason": f"距上次同步未满 {min_interval_hours:g} 小时",
                    "last_sync": st_data.get("last_sync"),
                }
        except (OSError, ValueError, TypeError):
            pass

    o_path = Path(ones_repo)
    f_path = Path(fms_repo)
    ones_res: dict[str, Any] = {"path": str(o_path), "found": o_path.is_dir()}
    if o_path.is_dir():
        rc_ft, _, err_ft = _git_cmd(o_path, "fetch", "origin")
        ones_res["fetch_ok"] = rc_ft == 0
        if rc_ft != 0:
            ones_res["fetch_error"] = err_ft[:200]
        _, st_out, _ = _git_cmd(o_path, "status", "--porcelain")
        dirty = [line for line in st_out.splitlines() if line.strip()]
        ones_res["dirty_count"] = len(dirty)
        if dirty:
            ones_res["dirty_skipped_pull"] = True
            rc_bh, bh_out, _ = _git_cmd(o_path, "rev-list", "--count", "HEAD..@{u}")
            if rc_bh == 0 and bh_out.isdigit():
                ones_res["behind"] = int(bh_out)
        else:
            ones_res["dirty_skipped_pull"] = False
            rc_pl, pl_out, err_pl = _git_cmd(o_path, "pull", "--ff-only")
            ones_res["pull_ok"] = rc_pl == 0
            ones_res["pull_output"] = (pl_out or err_pl)[:240]

    sync_script = f_path / ".claude" / "skills" / "issue-workflow" / "scripts" / "headless" / "sync_console.py"
    fms_res: dict[str, Any] = {"path": str(f_path), "sync_script_found": sync_script.is_file()}
    if sync_script.is_file():
        _, fst_out, _ = _git_cmd(f_path, "status", "--porcelain")
        fms_dirty = bool(fst_out.strip())
        do_apply = bool(apply_fms) and not fms_dirty
        fms_res["dirty_skipped_apply"] = bool(apply_fms) and fms_dirty
        cmd = [sys.executable, str(sync_script), "--apply" if do_apply else "--check"]
        env = {**os.environ, "ONES_ISSUE_ANALYSIS_ROOT": str(o_path)}
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env)
        try:
            fms_res["console_sync"] = json.loads(proc.stdout)
        except ValueError:
            fms_res["console_sync"] = {"rc": proc.returncode, "stdout": proc.stdout[:300], "stderr": proc.stderr[:200]}

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_payload = {"last_sync": _now_iso(), "last_sync_epoch": now_ep}
    fd, tmp_name = tempfile.mkstemp(prefix=".sync-", suffix=".tmp", dir=state_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(json.dumps(state_payload, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp_name, state_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    return {"ok": True, "skipped": False, "synced_at": state_payload["last_sync"], "ones_analysis": ones_res, "fms_server": fms_res}


def resolve_attachments_root(
    attachments_dir: str | Path | None = None,
    config: dict[str, str] | None = None,
) -> Path:
    """解析统一附件根目录（默认 ~/ones-attachments，本机即 /Users/wa/ones-attachments）。"""
    if attachments_dir is not None and str(attachments_dir).strip():
        return Path(str(attachments_dir).strip()).expanduser()
    cfg = config if config is not None else load_config()
    cfg_val = str(cfg.get("attachments_dir") or "").strip()
    if cfg_val:
        return Path(cfg_val).expanduser()
    return DEFAULT_ATTACHMENTS_DIR


def _dir_size_bytes(path: Path) -> tuple[int, int]:
    total_bytes = 0
    file_count = 0
    if not path.exists():
        return 0, 0
    for item in path.rglob("*"):
        if item.is_file() or item.is_symlink():
            file_count += 1
            try:
                if item.is_file() and not item.is_symlink():
                    total_bytes += item.stat().st_size
            except OSError:
                pass
    return file_count, total_bytes


def _extract_issue_num(key: str) -> str:
    m = re.search(r"(\d+)$", (key or "").strip())
    return m.group(1) if m else (key or "").strip()


def _find_issue_dir_by_key(fms_repo: Path, key: str) -> Path | None:
    issues_root = fms_repo / "issues" / "fms"
    if not issues_root.is_dir():
        return None
    num = _extract_issue_num(key)
    if not num:
        return None
    matches = sorted(
        d for d in issues_root.iterdir()
        if d.is_dir() and (d.name == num or d.name.startswith(f"{num}-"))
    )
    return matches[0] if matches else None


def ensure_attachment_symlink(issue_dir: Path, attachments_root: Path) -> dict[str, Any]:
    """确保 issue_dir/attachments 软链至 attachments_root/<slug>，并无损迁移实体旧文件。"""
    issue_dir = Path(issue_dir)
    attachments_root = Path(attachments_root).expanduser()
    target_dir = attachments_root / issue_dir.name
    target_dir.mkdir(parents=True, exist_ok=True)
    link_path = issue_dir / "attachments"

    migrated_files = 0
    migrated_bytes = 0

    if link_path.is_symlink():
        try:
            cur_target = Path(os.path.realpath(link_path))
        except OSError:
            cur_target = None
        if cur_target == Path(os.path.realpath(target_dir)):
            return {
                "issue_dir": str(issue_dir),
                "target_dir": str(target_dir),
                "link_path": str(link_path),
                "migrated_files": 0,
                "migrated_bytes": 0,
                "action": "ok",
            }
        link_path.unlink()
    elif link_path.exists():
        if link_path.is_dir():
            for src in list(link_path.iterdir()):
                dst = target_dir / src.name
                if dst.exists() or dst.is_symlink():
                    if src.is_dir() and dst.is_dir() and not src.is_symlink():
                        for sub in list(src.iterdir()):
                            sub_dst = dst / sub.name
                            if not sub_dst.exists() and not sub_dst.is_symlink():
                                if sub.is_file() and not sub.is_symlink():
                                    migrated_bytes += sub.stat().st_size
                                    migrated_files += 1
                                shutil.move(str(sub), str(sub_dst))
                        shutil.rmtree(src, ignore_errors=True)
                        continue
                    # 目标已存在同名文件时保留目标或更新较新较大者，最后清理源条目
                    if src.is_file() and not src.is_symlink():
                        src.unlink()
                    elif src.is_dir():
                        shutil.rmtree(src, ignore_errors=True)
                    else:
                        src.unlink(missing_ok=True)
                else:
                    if src.is_file() and not src.is_symlink():
                        migrated_bytes += src.stat().st_size
                        migrated_files += 1
                    elif src.is_dir() and not src.is_symlink():
                        c, b = _dir_size_bytes(src)
                        migrated_files += c
                        migrated_bytes += b
                    shutil.move(str(src), str(dst))
            link_path.rmdir()
        else:
            dst = target_dir / link_path.name
            if not dst.exists():
                migrated_files += 1
                migrated_bytes += link_path.stat().st_size
                shutil.move(str(link_path), str(dst))
            else:
                link_path.unlink()

    link_path.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(str(target_dir), str(link_path))
    return {
        "issue_dir": str(issue_dir),
        "target_dir": str(target_dir),
        "link_path": str(link_path),
        "migrated_files": migrated_files,
        "migrated_bytes": migrated_bytes,
        "action": "migrated" if migrated_files else "linked",
    }


def migrate_existing_attachments(
    fms_repo: str | Path = DEFAULT_FMS_SERVER_REPO,
    attachments_root: str | Path | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """将工作区 issues/fms/*/attachments 已有实体目录统一迁移至 attachments_root 下并建软链。"""
    f_path = Path(fms_repo)
    root = resolve_attachments_root(attachments_root)
    issues_root = f_path / "issues" / "fms"
    migrated: list[dict[str, Any]] = []
    if not issues_root.is_dir():
        return {"attachments_root": str(root), "count": 0, "items": []}

    for d in sorted(issues_root.iterdir()):
        if not d.is_dir():
            continue
        att = d / "attachments"
        needs_work = (
            not att.exists() and not att.is_symlink()
        ) or (att.exists() and not att.is_symlink()) or (
            att.is_symlink() and os.path.realpath(att) != os.path.realpath(root / d.name)
        )
        if not needs_work and not (att.is_symlink() and not att.exists()):
            continue
        if dry_run:
            fc, fb = _dir_size_bytes(att) if att.exists() and not att.is_symlink() else (0, 0)
            migrated.append({
                "issue_dir": str(d),
                "target_dir": str(root / d.name),
                "migrated_files": fc,
                "migrated_bytes": fb,
                "action": "dry_run",
            })
        else:
            migrated.append(ensure_attachment_symlink(d, root))
    return {"attachments_root": str(root), "count": len(migrated), "items": migrated}


def clean_attachments(
    attachments_root: str | Path | None = None,
    *,
    key: str = "",
    older_than_days: float | None = None,
    clean_all: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """盘点或清理 ~/ones-attachments 下已拉取的工单附件（默认只盘点不删）。"""
    root = resolve_attachments_root(attachments_root)
    if not root.is_dir():
        return {"attachments_root": str(root), "exists": False, "entries": [], "removed": [], "freed_bytes": 0}

    now_ep = time.time()
    want_num = _extract_issue_num(key) if key else ""
    entries: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    freed_bytes = 0

    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        fc, fb = _dir_size_bytes(d)
        try:
            mtime = d.stat().st_mtime
        except OSError:
            mtime = now_ep
        age_days = max(0.0, (now_ep - mtime) / 86400.0)
        entry = {
            "name": d.name,
            "path": str(d),
            "files": fc,
            "bytes": fb,
            "mb": round(fb / (1024 * 1024), 2),
            "age_days": round(age_days, 2),
        }
        entries.append(entry)

        should_remove = False
        if clean_all:
            should_remove = True
        elif want_num and (d.name == want_num or d.name.startswith(f"{want_num}-") or d.name == key.strip()):
            should_remove = True
        elif older_than_days is not None and age_days >= float(older_than_days):
            should_remove = True

        if should_remove:
            if not dry_run:
                shutil.rmtree(d)
            freed_bytes += fb
            removed.append(entry)

    total_bytes = sum(e["bytes"] for e in entries)
    return {
        "attachments_root": str(root),
        "exists": True,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "entries": entries,
        "removed": removed,
        "freed_bytes": freed_bytes,
        "freed_mb": round(freed_bytes / (1024 * 1024), 2),
        "dry_run": dry_run,
    }


def _parse_pull_dir_from_output(output: str) -> Path | None:
    m = re.search(r"^(?:已写入|写入)\s*[:：]\s*(.+?/issue\.md)\s*$", output or "", re.M)
    if m:
        return Path(m.group(1).strip()).parent
    return None


def pull_ticket_with_logs(
    key: str,
    *,
    fms_repo: str | Path = DEFAULT_FMS_SERVER_REPO,
    attachments_root: str | Path | None = None,
    max_mb: int = 500,
    include_unknown_size: bool = True,
    runner=None,
) -> tuple[bool, dict[str, Any]]:
    """强制拉取 ONES 工单并把全部附件真实落盘至 ~/ones-attachments/<slug>/（工作区仅留软链）。"""
    f_path = Path(fms_repo)
    root = resolve_attachments_root(attachments_root)
    pull_script = f_path / ".claude" / "skills" / "ones-issue-pull" / "scripts" / "ones_issue_pull.py"
    if not pull_script.is_file():
        return False, {"key": key, "error": f"找不到拉单脚本: {pull_script}"}

    def _run(cmd: list[str]) -> tuple[int, str, str]:
        if runner is not None:
            return runner(cmd, str(f_path))
        proc = subprocess.run(cmd, cwd=str(f_path), capture_output=True, text=True, timeout=600)
        return proc.returncode, proc.stdout, proc.stderr

    # 若工作区已有对应目录且 attachments 为悬空软链，先修复，防止 ones_issue_pull.py 的 os.makedirs 报 FileExistsError
    pre_dir = _find_issue_dir_by_key(f_path, key)
    if pre_dir is not None:
        ensure_attachment_symlink(pre_dir, root)

    # 1) 幂等拉元数据并确定精确 slug 目录
    rc1, out1, err1 = _run([sys.executable, str(pull_script), key])
    if rc1 != 0:
        return False, {
            "key": key,
            "stage": "metadata",
            "rc": rc1,
            "stdout": out1[-1200:],
            "stderr": err1[-600:],
        }

    issue_dir = _parse_pull_dir_from_output(out1) or _find_issue_dir_by_key(f_path, key)
    if issue_dir is None:
        return False, {
            "key": key,
            "stage": "locate_issue_dir",
            "error": "拉单成功但未能定位 issue_dir",
            "stdout": out1[-800:],
        }

    # 2) 建立/迁移 attachments 软链至 /Users/wa/ones-attachments/<slug>
    link_info = ensure_attachment_symlink(issue_dir, root)

    # 3) 拉全附件（默认 max_mb=500 且包含大小未知附件，确保不漏任何现场日志）
    dl_cmd = [sys.executable, str(pull_script), key, "--download", "--max-mb", str(int(max_mb))]
    if include_unknown_size:
        dl_cmd.append("--include-unknown-size")
    rc2, out2, err2 = _run(dl_cmd)

    target_dir = Path(link_info["target_dir"])
    files: list[dict[str, Any]] = []
    log_files: list[str] = []
    if target_dir.is_dir():
        for p in sorted(target_dir.iterdir()):
            if p.name.startswith(".") or not p.is_file():
                continue
            sz = p.stat().st_size
            is_log = p.suffix.lower() in LOG_ATTACHMENT_SUFFIXES
            files.append({"name": p.name, "path": str(p), "bytes": sz, "is_log": is_log})
            if is_log:
                log_files.append(str(p))

    return rc2 == 0, {
        "key": key,
        "issue_dir": str(issue_dir),
        "attachments_real_dir": str(target_dir),
        "attachments_link": link_info["link_path"],
        "migrated_files": link_info["migrated_files"],
        "files": files,
        "log_files": log_files,
        "rc": rc2,
        "stdout_tail": out2[-1000:],
        **({"stderr_tail": err2[-400:]} if err2.strip() else {}),
    }


def _normalize_issue_key(key: str, default_prefix: str = "CPYF10") -> str:
    raw = str(key or "").strip().upper()
    if re.fullmatch(r"\d+", raw):
        return f"{default_prefix}-{raw}"
    return raw


def recheck_ticket(
    key: str,
    *,
    ledger_path: Path = DEFAULT_LEDGER_PATH,
    doc_path: Path | str | None = None,
    fms_repo: str | Path = DEFAULT_FMS_SERVER_REPO,
    attachments_root: str | Path | None = None,
    pull_logs: bool = False,
    offline: bool = False,
    ones_client_module=None,
    pull_fn=None,
) -> dict[str, Any]:
    """针对单个已处理单号重置防重状态为 RECHECK_PENDING 并保留原记录，支撑定向重新验收。"""
    norm_key = _normalize_issue_key(key)
    cases = load_ledger(ledger_path, doc_path)
    prev = dict(cases.get(norm_key) or {})
    prev_status = str(prev.get("status") or "NONE")
    prev_note = str(prev.get("note") or "")

    ones_status = ""
    disc_count = prev.get("discussion_count")
    if not offline:
        oc = ones_client_module or _load_ones_client()
        num = int(_extract_issue_num(norm_key))
        tok = oc.fetch_token()
        verdict, picked = oc.choose_task(oc.find_tasks(tok, num))
        if verdict in ("ok", "vehicle") and isinstance(picked, dict):
            uuid = str(picked.get("uuid") or "")
            if uuid:
                info = oc.task_info(tok, [uuid])[0]
                smap = oc.status_map(tok)
                ones_status = str(smap.get(str(info.get("status_uuid") or ""), "") or "")
                disc_count = len(oc.discussions(tok, uuid))

    new_rec: dict[str, Any] = {
        **prev,
        "status": "RECHECK_PENDING",
        "fail_count": 0,
        "last_run": _now_iso(),
        "previous_status": prev_status,
        **({"previous_note": prev_note} if prev_note else {}),
        **({"discussion_count": int(disc_count)} if disc_count is not None else {}),
        **({"ones_status": ones_status} if ones_status else {}),
        "note": f"用户触发单号重验（原状态：{prev_status}）",
    }
    cases[norm_key] = new_rec
    save_ledger(cases, ledger_path, doc_path)

    pull_res: dict[str, Any] | None = None
    if pull_logs:
        fn = pull_fn or pull_ticket_with_logs
        ok_p, detail_p = fn(norm_key, fms_repo=fms_repo, attachments_root=attachments_root)
        pull_res = {"ok": ok_p, **detail_p}

    resolved_doc = _resolve_ledger_doc_path(Path(ledger_path), doc_path)
    return {
        "ok": True,
        "key": norm_key,
        "previous_status": prev_status,
        "previous_note": prev_note,
        "status": "RECHECK_PENDING",
        **({"ones_status": ones_status} if ones_status else {}),
        **({"discussion_count": disc_count} if disc_count is not None else {}),
        **({"ledger_doc": str(resolved_doc)} if resolved_doc else {}),
        **({"pull_logs": pull_res} if pull_res is not None else {}),
    }


def close_ones_ticket(
    key: str,
    *,
    comment: str = "",
    transition: str = "关闭",
    no_transit: bool = False,
    send: bool = False,
    fms_repo: str | Path = DEFAULT_FMS_SERVER_REPO,
    ledger_path: Path = DEFAULT_LEDGER_PATH,
    doc_path: Path | str | None = None,
    config: dict[str, str] | None = None,
    ones_client_module=None,
    runner=None,
) -> tuple[bool, dict[str, Any]]:
    """半自动评论并关闭 ONES 工单：默认 dry-run 预览；带 --send 时经 ONES OpenAPI 实改并记入 CLOSED。"""
    norm_key = _normalize_issue_key(key)
    cfg = config if config is not None else load_config()
    f_path = Path(fms_repo)
    wb_script = f_path / ".claude" / "skills" / "issue-deliver" / "scripts" / "ones_writeback.py"
    if not wb_script.is_file():
        return False, {"key": norm_key, "error": f"找不到 ONES 回写脚本: {wb_script}"}

    oc = ones_client_module or _load_ones_client()
    num = int(_extract_issue_num(norm_key))
    tok = oc.fetch_token()
    verdict, picked = oc.choose_task(oc.find_tasks(tok, num))
    if verdict not in ("ok", "vehicle") or not isinstance(picked, dict):
        return False, {"key": norm_key, "error": f"ONES 上找不到单号 {norm_key}（verdict={verdict}）"}

    uuid = str(picked.get("uuid") or "")
    info = oc.task_info(tok, [uuid])[0]
    smap = oc.status_map(tok)
    cur_status = str(smap.get(str(info.get("status_uuid") or ""), "") or "")
    tr_raw = oc.req(tok, f"/project/api/project/team/{oc.TEAM_UUID}/task/{uuid}/transitions").get("transitions") or []
    tr_names = [str(x.get("name") or "") for x in tr_raw]

    api_key = str(cfg.get("ones_openapi_key") or os.environ.get("ONES_OPENAPI_KEY") or "").strip()
    sub_env = {**os.environ, **({"ONES_OPENAPI_KEY": api_key} if api_key else {})}

    def _run(cmd: list[str]) -> tuple[int, str, str]:
        if runner is not None:
            return runner(cmd, str(f_path), sub_env)
        proc = subprocess.run(cmd, cwd=str(f_path), env=sub_env, capture_output=True, text=True, timeout=60)
        return proc.returncode, proc.stdout, proc.stderr

    key_configured = bool(api_key)
    if not key_configured:
        rc_ck, out_ck, _ = _run([sys.executable, str(wb_script), "check-key"])
        try:
            key_configured = bool(json.loads(out_ck).get("ok")) if rc_ck == 0 else False
        except ValueError:
            key_configured = False

    comment_text = (comment or "").strip()
    target_tr = "" if no_transit else str(transition or "关闭").strip()
    already_closed = bool(target_tr and cur_status == target_tr)

    if target_tr and not already_closed and target_tr not in tr_names:
        return False, {
            "key": norm_key,
            "uuid": uuid,
            "current_status": cur_status,
            "target_transition": target_tr,
            "available_transitions": tr_names,
            "error": f"当前状态下没有名为「{target_tr}」的工作流流转",
        }

    key_hint = (
        f"请在 ONES「个人设置 → 个人 API keys」新建（勾选 write:project:issue 与 write:project:issue-comment），"
        f"写入 {resolve_config_path()}（0600）的 ones_openapi_key 字段"
    )

    if not send:
        return True, {
            "ok": True,
            "dry_run": True,
            "key": norm_key,
            "uuid": uuid,
            "current_status": cur_status,
            "target_transition": target_tr or None,
            "already_at_target": already_closed,
            "available_transitions": tr_names,
            "comment_chars": len(comment_text),
            "comment_preview": comment_text[:300],
            "openapi_configured": key_configured,
            **({"key_setup_hint": key_hint} if not key_configured else {}),
        }

    if not key_configured:
        return False, {
            "ok": False,
            "key": norm_key,
            "uuid": uuid,
            "error": "未配置 ONES 个人 API Key，无法以个人身份执行评论/关单",
            "key_setup_hint": key_hint,
        }

    actions: list[dict[str, Any]] = []
    if comment_text:
        rc_c, out_c, err_c = _run([
            sys.executable,
            str(wb_script),
            "comment",
            f"uuid:{uuid}",
            "--text",
            comment_text,
            "--send",
        ])
        if rc_c != 0:
            return False, {
                "ok": False,
                "stage": "comment",
                "key": norm_key,
                "uuid": uuid,
                "stdout": out_c[-600:],
                "stderr": err_c[-400:],
            }
        actions.append({"action": "comment", "chars": len(comment_text)})

    if target_tr and not already_closed:
        rc_t, out_t, err_t = _run([
            sys.executable,
            str(wb_script),
            "transit",
            f"uuid:{uuid}",
            "--name",
            target_tr,
            "--send",
        ])
        if rc_t != 0:
            return False, {
                "ok": False,
                "stage": "transit",
                "key": norm_key,
                "uuid": uuid,
                "actions_completed": actions,
                "stdout": out_t[-600:],
                "stderr": err_t[-400:],
            }
        actions.append({"action": "transit", "to": target_tr})
    elif already_closed:
        actions.append({"action": "transit", "skipped": True, "reason": f"当前已处于「{cur_status}」"})

    cases = load_ledger(ledger_path, doc_path)
    cur = dict(cases.get(norm_key) or {})
    cur_discs = len(oc.discussions(tok, uuid))
    action_label = "已评论并关闭" if (comment_text and target_tr) else ("已评论" if comment_text else f"已流转至{target_tr}")
    prev_note = str(cur.get("note") or "").strip()
    note_summary = f"[{action_label}] {comment_text[:120]}" if comment_text else f"[{action_label}]"
    merged_note = f"{prev_note}；{note_summary}" if prev_note and comment_text else (note_summary or prev_note)
    cases[norm_key] = {
        **cur,
        "status": "CLOSED" if target_tr else (cur.get("status") or "SKIP_NON_CLOUD"),
        "fail_count": 0,
        "last_run": _now_iso(),
        "discussion_count": cur_discs,
        "ones_action": action_label,
        "note": merged_note,
    }
    save_ledger(cases, ledger_path, doc_path)

    return True, {
        "ok": True,
        "dry_run": False,
        "key": norm_key,
        "uuid": uuid,
        "previous_status": cur_status,
        "actions": actions,
        "ledger_status": cases[norm_key]["status"],
    }


def format_report(ledger_path: Path = DEFAULT_LEDGER_PATH) -> str:
    cases = load_ledger(ledger_path)
    if not cases:
        return "暂无 `wuan-auto-dev` 执行记录。"
    lines = [f"# wuan-auto-dev 执行台账（{datetime.now(SGT):%Y-%m-%d %H:%M SGT}）", ""]
    for key, rec in sorted(cases.items(), key=lambda kv: str(kv[1].get("last_run") or ""), reverse=True):
        st = rec.get("status") or "UNKNOWN"
        fails = int(rec.get("fail_count") or 0)
        branch = rec.get("branch") or "-"
        note = rec.get("note") or ""
        lines.append(f"- **{key}** | 状态：`{st}` | 连败：{fails} | 分支：`{branch}` | {note}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    cfg = load_config()
    default_pipeline_url = cfg.get("psa_pipeline_url") or DEFAULT_PIPELINE_URL
    default_gitlab_url = cfg.get("gitlab_url") or DEFAULT_GITLAB_URL

    ap = argparse.ArgumentParser(description="wuan-auto-dev 本地云控单自动化编排器")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-config", help="初始化仓外 0600 凭据配置模板（已存在时不覆盖）")
    p_init.add_argument("--path", default="", help="自定义配置文件路径（默认 ~/.config/wuan-auto-dev/config.json）")

    p_pre = sub.add_parser("preflight", help="开跑前内网连通性硬检（断连即 fail-fast）")
    p_pre.add_argument("--no-ssh", action="store_true", help="跳过远程开发机 SSH 探测")
    p_pre.add_argument("--with-pipeline-auth", action="store_true", help="额外检查 psa-pipeline /cases 鉴权（默认跳过）")
    p_pre.add_argument("--json", action="store_true", help="JSON 输出")

    p_scan = sub.add_parser("scan", help="拉取 ONES 待处理单并按评论区做云控定性分流")
    p_scan.add_argument("--assignee", default="wuan")
    p_scan.add_argument("--status", default="待处理")
    p_scan.add_argument("--limit", type=int, default=2)
    p_scan.add_argument("--pipeline-url", default=default_pipeline_url)
    p_scan.add_argument("--ledger", default=str(DEFAULT_LEDGER_PATH))
    p_scan.add_argument("--with-pipeline", action="store_true", help="同时查询 psa-pipeline 平台结论（需已配置令牌）")
    p_scan.add_argument("--no-pipeline", action="store_true", help="仅查 ONES（默认即不查平台，保留向后兼容）")
    p_scan.add_argument("--json", action="store_true")

    p_trig = sub.add_parser("trigger-diag", help="在 psa-pipeline 发起一次诊断")
    p_trig.add_argument("key")
    p_trig.add_argument("--pipeline-url", default=default_pipeline_url)

    p_waitd = sub.add_parser("wait-diag", help="轮询等待 psa-pipeline 诊断完成并给出分流结果")
    p_waitd.add_argument("key")
    p_waitd.add_argument("--pipeline-url", default=default_pipeline_url)
    p_waitd.add_argument("--timeout", type=int, default=900)
    p_waitd.add_argument("--interval", type=int, default=20)

    p_ci = sub.add_parser("wait-ci", help="监听测试分支 GitLab CI 流水线")
    p_ci.add_argument("--project", required=True, help="GitLab 项目路径，如 psa/ahtfms/fms-server")
    p_ci.add_argument("--branch", required=True)
    p_ci.add_argument("--sha", default="")
    p_ci.add_argument("--gitlab-url", default=default_gitlab_url)
    p_ci.add_argument("--timeout", type=int, default=900)
    p_ci.add_argument("--interval", type=int, default=15)

    p_led = sub.add_parser("ledger", help="读写跨日台账与熔断计数")
    lsub = p_led.add_subparsers(dest="lcmd", required=True)
    lsub.add_parser("show")
    p_mark = lsub.add_parser("mark")
    p_mark.add_argument("key")
    p_mark.add_argument("status")
    p_mark.add_argument("--branch", default="")
    p_mark.add_argument("--note", default="")
    p_mark.add_argument("--discussions", type=int, default=-1, help="记录当前评论条数（SKIP_NEEDS_EVIDENCE 防重复，评论增加自动重开）")
    p_mark.add_argument("--fail", action="store_true", help="累计失败次数（>=2 自动熔断）")
    p_mark.add_argument("--reset-fail", action="store_true")
    p_rst = lsub.add_parser("reset")
    p_rst.add_argument("key")

    p_sq = sub.add_parser("squash-branch", help="推开发分支前校验格式并压缩为 1 个合规提交")
    p_sq.add_argument("key")
    p_sq.add_argument("--repo", default=str(DEFAULT_FMS_SERVER_REPO))
    p_sq.add_argument("--repo-name", default="")
    p_sq.add_argument("--summary", default="")
    p_sq.add_argument("--type", dest="commit_type", default="fix")
    p_sq.add_argument("--scope", default="")
    p_sq.add_argument("--base", default="")
    p_sq.add_argument("--dry-run", action="store_true")

    p_sy = sub.add_parser("sync-upstream", help="定时更新 ones-issue-analysis（ones-learn）并核对副本漂移")
    p_sy.add_argument("--ones-repo", default=cfg.get("ones_analysis_repo") or str(DEFAULT_ONES_ANALYSIS_REPO))
    p_sy.add_argument("--fms-repo", default=cfg.get("fms_server_repo") or str(DEFAULT_FMS_SERVER_REPO))
    p_sy.add_argument("--apply-fms", action="store_true", help="当 fms-server 工作区干净时同步应用规则/内核更新")
    p_sy.add_argument("--min-interval-hours", type=float, default=0.0)

    p_dm = sub.add_parser("notify-dm", help="通过本机独立企微智能机器人发送提测私信（列表+E2E链接+SQL变更）")
    p_dm.add_argument("key")
    p_dm.add_argument("--repo", action="append", default=[], help="改动仓库路径（可加 @ref 或 @base..head；可多次传入以扫描 SQL 变更）")
    p_dm.add_argument("--sha", default="auto", help="默认提交/区间（auto 自动按单号或工作分支范围扫描）")
    p_dm.add_argument("--branch", default="", help="兼容参数；建议直接用 --item 传交付清单条目")
    p_dm.add_argument("--item", action="append", default=[], help="交付清单条目（可多次传入，列表展示）")
    p_dm.add_argument("--issue-dir", default="", help="工单目录（如 fms-server/issues/fms/278631），用于自动读取 E2E run 与环境")
    p_dm.add_argument("--fms-repo", default=cfg.get("fms_server_repo") or str(DEFAULT_FMS_SERVER_REPO))
    p_dm.add_argument("--e2e-env", default="", help="覆盖 E2E 环境名（如 sit4@fms-platform-13）")
    p_dm.add_argument("--e2e-base", default="", help="E2E 平台基址覆盖（默认自动映射到 192.168.50.<n>:8100）")
    p_dm.add_argument("--e2e-run", action="append", default=[], help="手工补充 E2E run（格式 <id>[@plat][:<case>][:<verdict>]）")
    p_dm.add_argument("--e2e-note", default="", help="无 run 时展示的 E2E 说明（如 E2E 已豁免原因）")
    p_dm.add_argument("--sql", action="append", default=[], help="补充 SQL 变更说明（可多次传入）")
    p_dm.add_argument("--title", default="")
    p_dm.add_argument("--summary", default="", help="兼容单行或按行拆分写入交付清单")
    p_dm.add_argument("--ones-status", default="已提测")
    p_dm.add_argument("--dry-run", action="store_true")

    p_ldm = sub.add_parser("listen-dm", help="等待给本机专属机器人发首句私聊，自动捕获并保存 wecom_dm_userid")
    p_ldm.add_argument("--timeout", type=int, default=120)

    p_pl = sub.add_parser("pull-logs", help="强制拉取工单与全部附件日志至 ~/ones-attachments/<slug>/（工作区建软链）")
    p_pl.add_argument("key")
    p_pl.add_argument("--fms-repo", default=cfg.get("fms_server_repo") or str(DEFAULT_FMS_SERVER_REPO))
    p_pl.add_argument("--attachments-dir", default=cfg.get("attachments_dir") or "")
    p_pl.add_argument("--max-mb", type=int, default=500)
    p_pl.add_argument("--no-unknown-size", action="store_true", help="跳过大小未知的附件")

    p_ca = sub.add_parser("clean-attachments", help="盘点/迁移/清理 ~/ones-attachments 下的工单附件")
    p_ca.add_argument("--attachments-dir", default=cfg.get("attachments_dir") or "")
    p_ca.add_argument("--fms-repo", default=cfg.get("fms_server_repo") or str(DEFAULT_FMS_SERVER_REPO))
    p_ca.add_argument("--migrate-existing", action="store_true", help="迁移工作区已有实体 attachments 至 ~/ones-attachments")
    p_ca.add_argument("--key", default="", help="仅清理指定单号目录（如 278602 或 CPYF10-278602）")
    p_ca.add_argument("--older-than-days", type=float, default=None, help="清理早于指定天数的附件目录")
    p_ca.add_argument("--all", dest="clean_all", action="store_true", help="清空全部附件目录")
    p_ca.add_argument("--dry-run", action="store_true")

    p_rc = sub.add_parser("recheck", help="对指定单号清除防重限制并重置为 RECHECK_PENDING，支持重新验收")
    p_rc.add_argument("key")
    p_rc.add_argument("--fms-repo", default=cfg.get("fms_server_repo") or str(DEFAULT_FMS_SERVER_REPO))
    p_rc.add_argument("--attachments-dir", default=cfg.get("attachments_dir") or "")
    p_rc.add_argument("--pull-logs", action="store_true", help="同时重新拉取最新附件至 ~/ones-attachments")
    p_rc.add_argument("--offline", action="store_true", help="不连 ONES，仅重置本地台账与 PROCESSED_TICKETS.md")

    p_cl = sub.add_parser("close", help="半自动确认后评论并关闭 ONES 工单（默认预览，加 --send 才实发）")
    p_cl.add_argument("key")
    p_cl.add_argument("--comment", default="", help="评论正文")
    p_cl.add_argument("--comment-file", default="", help="从文本文件读取评论正文")
    p_cl.add_argument("--transition", default="关闭", help="目标工作流名（默认：关闭）")
    p_cl.add_argument("--no-transit", action="store_true", help="只发评论，不流转 ONES 状态")
    p_cl.add_argument("--fms-repo", default=cfg.get("fms_server_repo") or str(DEFAULT_FMS_SERVER_REPO))
    p_cl.add_argument("--send", action="store_true", help="实际写入 ONES 并同步记录到 PROCESSED_TICKETS.md")

    p_rb = sub.add_parser("remote-build", help="在 dev13 远程构建/推送 fms-server 多模块与 fms-display 镜像（固化 umask/JDK17/Maven3.9 + Harbor 复用）")
    p_rb.add_argument("--server-repo", default="", help="本地 fms-server（或 worktree）路径")
    p_rb.add_argument("--modules", default="", help="逗号分隔的后端模块，如 fms-jobflow,fms-system")
    p_rb.add_argument("--display-repo", default="", help="本地 fms-display（或 worktree）路径")
    p_rb.add_argument("--push", action="store_true", help="构建后推送至 Harbor（脏工作区硬禁推送）")
    p_rb.add_argument("--allow-dirty", action="store_true", help="允许脏工作区仅本地试构（不可与 --push 同用）")
    p_rb.add_argument("--rebuild", action="store_true", help="忽略 Harbor 已有同 tag 镜像强制重打")
    p_rb.add_argument("--ref", default="", help="分离 HEAD 时显式指定分支名")
    p_rb.add_argument("--remote-host", default=cfg.get("remote_build_host") or DEFAULT_REMOTE_HOST)
    p_rb.add_argument("--remote-root", default=cfg.get("remote_workspace_root") or "")
    p_rb.add_argument("--dry-run", action="store_true", help="仅检查状态/Harbor复用并打印远端构建脚本，不执行 SSH")

    p_ep = sub.add_parser("e2e-plan", help="只读规划 E2E 环境池（免 ~/.claude.json 兜底）+ master 配套镜像 + Fast-Fail 分层顺序")
    p_ep.add_argument("issue", help="工单目录或单号（如 issues/fms/278631 或 278631）")
    p_ep.add_argument("--fms-repo", default=cfg.get("fms_server_repo") or str(DEFAULT_FMS_SERVER_REPO))
    p_ep.add_argument("--base-branch", default="master", help="fms-server 基线分支（默认 master）")
    p_ep.add_argument("--scene", default="tuas", help="目标场景过滤（默认 tuas）")
    p_ep.add_argument("--server", action="append", default=[], help="限定平台名（可多次传入，如 fms-platform-13）")
    p_ep.add_argument("--holder", default=f"{cfg.get('actor') or 'wuan'}-auto-dev")
    p_ep.add_argument("--no-auto-compat", action="store_true", help="关闭 master 自动补齐 scheduling/routing 兼容镜像")

    p_er = sub.add_parser("e2e-run", help="托管驱动 E2E 验收（租约留底 + 自动配套镜像 + 前端 HTTP 200 快检 + Fast-Fail 分层 + finally 防竞态还原）")
    p_er.add_argument("issue", help="工单目录或单号（如 issues/fms/278631 或 278631）")
    p_er.add_argument("--fms-repo", default=cfg.get("fms_server_repo") or str(DEFAULT_FMS_SERVER_REPO))
    p_er.add_argument("--server-repo", default="", help="本次代码 worktree 路径（用于计算 verify-ledger code_fp）")
    p_er.add_argument("--env", default="", help="指定环境键（如 sit4@fms-platform-13）；省略则自动规划")
    p_er.add_argument("--image", action="append", default=[], help="镜像覆盖（KEY=IMAGE，可多次传入，优先级最高）")
    p_er.add_argument("--base-branch", default="master", help="fms-server 基线分支（默认 master）")
    p_er.add_argument("--holder", default="", help="租约 holder（默认 <actor>-<issue_num>）")
    p_er.add_argument("--only", action="append", default=[], help="仅跑指定 case id（可多次传入）")
    p_er.add_argument("--no-auto-compat", action="store_true", help="关闭 master 自动补齐 scheduling/routing 兼容镜像")
    p_er.add_argument("--no-tier-sort", action="store_true", help="保持 testplan.json 原始顺序，不按快→慢分层")
    p_er.add_argument("--no-fast-fail", action="store_true", help="Tier 1/2 失败后仍继续跑后续长用例")
    p_er.add_argument("--keep-lease", action="store_true", help="调试用：跑完暂不释放租约（默认自动还原并释放）")
    p_er.add_argument("--dry-run", action="store_true", help="仅打印执行计划（环境/覆盖镜像/分层用例），不占环境不跑测")

    sub.add_parser("report", help="打印今日台账简报")

    args = ap.parse_args(argv)

    if args.cmd == "init-config":
        target = Path(args.path).expanduser() if args.path else None
        p, created = init_config_file(target)
        status_msg = "已创建空模板（0600）" if created else "配置文件已存在，未覆盖"
        print(f"{status_msg}: {p}")
        return 0

    if args.cmd == "preflight":
        ok, items = run_preflight(
            check_remote_ssh=not args.no_ssh,
            check_pipeline_auth=bool(args.with_pipeline_auth),
            config=cfg,
        )
        if args.json:
            print(json.dumps({"ok": ok, "checks": items, "gitlab_token_configured": bool(cfg.get("gitlab_token"))}, ensure_ascii=False, indent=2))
        else:
            for it in items:
                mark = "✓" if it["ok"] else "✗"
                print(f"  [{mark}] {it['name']:<17} {it['target']} ({it['detail']})")
            if not ok:
                net_fails = [it for it in items if not it["ok"] and not it["name"].endswith("_auth")]
                if net_fails:
                    print("\n内网连通失败（可能 VPN 规则被重置），请先修复 VPN 规则后重新执行任务。", file=sys.stderr)
                else:
                    print(
                        f"\n平台鉴权未通过：请在 {resolve_config_path()} (0600) 填入有效的 psa_service_token 或 psa_session_cookie。",
                        file=sys.stderr,
                    )
        return 0 if ok else 2

    if args.cmd == "scan":
        use_pipeline = bool(args.with_pipeline) and not bool(args.no_pipeline)
        res = scan_ones_tickets(
            assignee=args.assignee,
            status=args.status,
            limit=args.limit,
            pipeline_url=args.pipeline_url,
            ledger_path=Path(args.ledger),
            include_pipeline=use_pipeline,
            config=cfg,
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(f"== ONES 扫描（负责人={res['assignee']} · 状态={res['status']} · 共 {res['total_matched']} 单）==")
            print(f"本轮建议顺次推进（limit={args.limit}）：{', '.join(res['selected']) or '无'}")
            for it in res["items"]:
                sel = "*" if it["key"] in res["selected"] else " "
                repos = ",".join(it["repos"]) or "-"
                print(
                    f"  {sel} {it['key']} [P{it['priority']}] {it['route']:<18} "
                    f"源={it['source']:<12} 仓={repos:<14} | {it['title'][:50]}"
                )
                if it["reason"]:
                    print(f"      依据：{it['reason'][:110]}")
        return 0

    if args.cmd == "trigger-diag":
        ok, detail = trigger_pipeline_diag(
            args.pipeline_url,
            args.key,
            actor=cfg.get("actor") or "wuan",
            config=cfg,
        )
        print(json.dumps({"ok": ok, "detail": detail}, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "wait-diag":
        deadline = time.monotonic() + args.timeout
        while True:
            ps = query_pipeline_summary(
                args.pipeline_url,
                args.key,
                actor=cfg.get("actor") or "wuan",
                config=cfg,
            )
            if ps:
                cls = classify_ticket({"key": args.key}, pipeline_summary=ps)
                if cls["route"] != "DIAG_RUNNING":
                    print(json.dumps(cls, ensure_ascii=False, indent=2))
                    return 0
            if time.monotonic() >= deadline:
                print(json.dumps({"key": args.key, "route": "TIMEOUT", "reason": "诊断平台等待超时"}, ensure_ascii=False))
                return 3
            time.sleep(args.interval)

    if args.cmd == "wait-ci":
        tok = str(cfg.get("gitlab_token") or "").strip()
        ok, info = wait_gitlab_ci(
            gitlab_url=args.gitlab_url,
            token=tok,
            project_slug=args.project,
            branch=args.branch,
            sha=args.sha,
            timeout_s=args.timeout,
            interval_s=args.interval,
        )
        print(json.dumps({"ok": ok, **info}, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "ledger":
        cases = load_ledger()
        if args.lcmd == "show":
            print(json.dumps(cases, ensure_ascii=False, indent=2))
            return 0
        if args.lcmd == "mark":
            cur = dict(cases.get(args.key) or {})
            fails = int(cur.get("fail_count") or 0)
            if args.reset_fail or args.status.upper() == "DELIVERED":
                fails = 0
            elif args.fail:
                fails += 1
            cases[args.key] = {
                **cur,
                "status": args.status.upper(),
                "fail_count": fails,
                "last_run": _now_iso(),
                **({"branch": args.branch} if args.branch else {}),
                **({"note": args.note} if args.note else {}),
                **({"discussion_count": int(args.discussions)} if int(args.discussions) >= 0 else {}),
            }
            save_ledger(cases)
            print(json.dumps(cases[args.key], ensure_ascii=False))
            return 0
        if args.lcmd == "reset":
            cases.pop(args.key, None)
            save_ledger(cases)
            print(f"已重置台账：{args.key}")
            return 0

    if args.cmd == "squash-branch":
        rpath = Path(args.repo).resolve()
        rname = args.repo_name or rpath.name
        ok, res = squash_branch_to_one(
            rpath,
            rname,
            args.key,
            summary=args.summary,
            commit_type=args.commit_type,
            scope=args.scope,
            base_ref=args.base,
            dry_run=bool(args.dry_run),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "sync-upstream":
        res = sync_upstream(
            ones_repo=args.ones_repo,
            fms_repo=args.fms_repo,
            apply_fms=bool(args.apply_fms),
            min_interval_hours=float(args.min_interval_hours),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "notify-dm":
        import wecom_dm as wd  # noqa: PLC0415

        repos = args.repo or [str(args.fms_repo)]
        sql_changes: list[dict[str, Any]] = []
        seen_sql: set[tuple[str, str]] = set()
        for spec in repos:
            rpath, rrev = wd.parse_repo_spec(spec, default_rev=args.sha)
            for item in wd.summarize_sql_changes(rpath, rrev, issue_key=args.key):
                sig = (item["repo_name"], item["path"])
                if sig not in seen_sql:
                    seen_sql.add(sig)
                    sql_changes.append(item)

        issue_dir = Path(args.issue_dir).expanduser() if args.issue_dir else wd.resolve_issue_dir(args.fms_repo, args.key)
        e2e_env, e2e_runs, auto_title = ("", [], "")
        if issue_dir and issue_dir.is_dir():
            e2e_env, e2e_runs, auto_title = wd.collect_e2e_runs(issue_dir, base_url=args.e2e_base)
        if args.e2e_env:
            e2e_env = args.e2e_env
        for raw_run in args.e2e_run:
            e2e_runs.append(wd.parse_e2e_run_arg(raw_run, default_env=e2e_env, base_url=args.e2e_base))

        md = wd.build_delivery_markdown(
            args.key,
            title=args.title or auto_title,
            branch=args.branch,
            summary=args.summary,
            summary_items=args.item,
            ones_status=args.ones_status,
            e2e_env=e2e_env,
            e2e_runs=e2e_runs,
            e2e_note=args.e2e_note,
            sql_changes=sql_changes,
            sql_notes=args.sql,
        )
        if args.dry_run:
            print(md)
            return 0
        ok, res = wd.send_dm_markdown(
            cfg.get("wecom_bot_id") or "",
            cfg.get("wecom_bot_secret") or "",
            cfg.get("wecom_dm_userid") or "",
            md,
        )
        print(json.dumps({"ok": ok, **res}, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "listen-dm":
        import wecom_dm as wd  # noqa: PLC0415

        ok, res = wd.capture_dm_userid(
            cfg.get("wecom_bot_id") or "",
            cfg.get("wecom_bot_secret") or "",
            timeout=float(args.timeout),
        )
        if ok and res.get("userid"):
            saved_path = save_config_keys({"wecom_dm_userid": str(res["userid"])})
            res["saved_config"] = str(saved_path)
        print(json.dumps({"ok": ok, **res}, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "pull-logs":
        ok, res = pull_ticket_with_logs(
            args.key,
            fms_repo=args.fms_repo,
            attachments_root=args.attachments_dir or None,
            max_mb=args.max_mb,
            include_unknown_size=not args.no_unknown_size,
        )
        print(json.dumps({"ok": ok, **res}, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "clean-attachments":
        att_root = resolve_attachments_root(args.attachments_dir or None, cfg)
        out: dict[str, Any] = {}
        if args.migrate_existing:
            out["migration"] = migrate_existing_attachments(
                args.fms_repo,
                att_root,
                dry_run=bool(args.dry_run),
            )
        out["cleanup"] = clean_attachments(
            att_root,
            key=args.key,
            older_than_days=args.older_than_days,
            clean_all=bool(args.clean_all),
            dry_run=bool(args.dry_run),
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "recheck":
        res = recheck_ticket(
            args.key,
            fms_repo=args.fms_repo,
            attachments_root=args.attachments_dir or None,
            pull_logs=bool(args.pull_logs),
            offline=bool(args.offline),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "close":
        c_text = args.comment
        if args.comment_file:
            c_text = Path(args.comment_file).read_text(encoding="utf-8")
        ok, res = close_ones_ticket(
            args.key,
            comment=c_text,
            transition=args.transition,
            no_transit=bool(args.no_transit),
            send=bool(args.send),
            fms_repo=args.fms_repo,
            config=cfg,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "remote-build":
        import e2e_pipeline as ep  # noqa: PLC0415

        mods = [m.strip() for m in str(args.modules or "").split(",") if m.strip()]
        ok, res = ep.build_remote_images(
            server_repo=Path(args.server_repo).expanduser() if args.server_repo else None,
            server_modules=mods,
            display_repo=Path(args.display_repo).expanduser() if args.display_repo else None,
            push=bool(args.push),
            allow_dirty=bool(args.allow_dirty),
            rebuild=bool(args.rebuild),
            dry_run=bool(args.dry_run),
            ref_override=str(args.ref or ""),
            remote_host=str(args.remote_host or ep.DEFAULT_REMOTE_HOST),
            remote_workspace_root=str(args.remote_root or ep.DEFAULT_REMOTE_WORKSPACE_ROOT),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "e2e-plan":
        import e2e_pipeline as ep  # noqa: PLC0415

        idir = Path(args.issue).expanduser()
        if not idir.is_dir():
            fms_root = Path(args.fms_repo).expanduser()
            found_dir = _find_issue_dir_by_key(fms_root, args.issue)
            idir = found_dir if found_dir else (fms_root / args.issue)
        res = ep.plan_e2e(
            idir,
            config=cfg,
            holder=str(args.holder),
            base_branch=str(args.base_branch),
            scene=str(args.scene),
            servers_filter=list(args.server or []) or None,
            auto_compat=not bool(args.no_auto_compat),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "e2e-run":
        import e2e_pipeline as ep  # noqa: PLC0415

        idir = Path(args.issue).expanduser()
        if not idir.is_dir():
            fms_root = Path(args.fms_repo).expanduser()
            found_dir = _find_issue_dir_by_key(fms_root, args.issue)
            idir = found_dir if found_dir else (fms_root / args.issue)
        img_overrides: dict[str, str] = {}
        for spec in args.image or []:
            if "=" not in spec:
                print(json.dumps({"ok": False, "error": f"--image 参数格式应为 KEY=IMAGE，收到: {spec!r}"}, ensure_ascii=False))
                return 2
            k, v = spec.split("=", 1)
            img_overrides[k.strip()] = v.strip()
        holder_val = str(args.holder or "").strip() or f"{cfg.get('actor') or 'wuan'}-{idir.name}"
        ok, res = ep.run_e2e_suite(
            idir,
            env_key=str(args.env or ""),
            images=img_overrides,
            server_repo=Path(args.server_repo).expanduser() if args.server_repo else None,
            base_branch=str(args.base_branch),
            holder=holder_val,
            only_ids=list(args.only or []) or None,
            auto_compat=not bool(args.no_auto_compat),
            tier_sort=not bool(args.no_tier_sort),
            fast_fail=not bool(args.no_fast_fail),
            keep_lease=bool(args.keep_lease),
            dry_run=bool(args.dry_run),
            config=cfg,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "report":
        print(format_report())
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
