#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ONES Wiki OKR 文档读写与原生协同块生成脚本（纯标准库）。

安全设计：
- 只读操作（list / read / backup）使用公司 dataplatform 服务令牌；
- 写入操作（publish --apply）仅使用个人 ONES 账号鉴权，配置存于
  ~/.config/ones-wiki-okr/auth.json（权限 0600，绝不入库、绝不打日志、绝不经 CLI 参数传密码）；
- 任何更新已有页面前强制自动备份原始 JSON 到 ~/.config/ones-wiki-okr/backups/；
- publish 默认干跑（dry-run）：只备份并打印 Markdown 预览，显式传入 --apply 才写入 ONES Wiki。

用法：
  python3 ones_wiki_okr.py list
  python3 ones_wiki_okr.py read --page 5nTxkSN1 [--backup]
  python3 ones_wiki_okr.py setup-auth
  python3 ones_wiki_okr.py render --spec okr.json
  python3 ones_wiki_okr.py publish --spec okr.json --page 5nTxkSN1 [--apply]
  python3 ones_wiki_okr.py publish --spec okr.json --create --parent Nr7wae6P [--apply]
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import http.cookiejar
import json
import os
import pathlib
import secrets
import socket
import ssl
import string
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BASE_URL = "http://ones.fabu.ai"
TEAM_UUID = "XFjaUSGp"
SPACE_UUID = "3YtWT8bx"
OKR_PARENT_UUID = "Nr7wae6P"
USER_UUID = "UhR21gFD"
DISPLAY_NAME = "wuan"
TZ = timezone(timedelta(hours=8))

AUTH_DIR = pathlib.Path.home() / ".config" / "ones-wiki-okr"
AUTH_FILE = AUTH_DIR / "auth.json"
BACKUP_DIR = AUTH_DIR / "backups"
ONES_CLIENT_DIR = pathlib.Path("/Users/wa/fabu/code/psa-ahtfms/fms-server/.claude/skills/ones-issue-pull/scripts")

_ID_CHARS = string.ascii_letters + string.digits + "_"
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
DEFAULT_COLS_WIDTH = [250, 240, 360, 540, 90, 130]


def _rand_id(prefix: str = "K", length: int = 9) -> str:
    body = "".join(secrets.choice(_ID_CHARS) for _ in range(length - len(prefix)))
    return prefix + body


def _load_ro_token() -> str:
    sys.path.insert(0, str(ONES_CLIENT_DIR))
    import ones_client as oc  # noqa: PLC0415
    return oc.fetch_token()


def _headers(token: str, user_id: str = "") -> dict[str, str]:
    h = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
        "Ones-Auth-Token": token,
    }
    if user_id:
        h["Ones-User-Id"] = user_id
    return h


def _http_json(method: str, path: str, headers: dict[str, str], body: dict | None = None) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE_URL + path, data=data, method=method, headers=headers)
    try:
        with _NO_PROXY.open(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"ONES HTTP {e.code} on {method} {path}: {err_body}") from None


def _rsa_encrypt_b64(public_key_pem: str, plaintext: str) -> str:
    """使用系统 openssl 对密码做 RSA PKCS#1 v1.5 加密并 base64 编码（密码仅走 stdin，不进命令行参数）。"""
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as tf:
        tf.write(public_key_pem)
        pem_path = tf.name
    try:
        proc = subprocess.run(
            ["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", pem_path, "-pkeyopt", "rsa_padding_mode:pkcs1"],
            input=plaintext.encode("utf-8"),
            capture_output=True,
            check=True,
        )
        return base64.b64encode(proc.stdout).decode("ascii")
    finally:
        try:
            os.unlink(pem_path)
        except OSError:
            pass


def login_ldap(username: str, password: str) -> tuple[str, str, str]:
    """走 ONES 官方 LDAP 登录：/auth/login_support 取公钥 → /ldap/exchange_token 换票（必要时经 /sso/v2/login 换会话令牌）。"""
    sup = _http_json(
        "GET",
        "/project/api/project/auth/login_support",
        {"Accept": "application/json"},
    )
    org_uuid = str(sup.get("org_uuid") or "").strip()
    enc_cfg = ((sup.get("encryption") or {}).get("encrypt_config") or {})
    pub_key = str(enc_cfg.get("public_key") or "").strip()
    enc_pw = _rsa_encrypt_b64(pub_key, password.strip()) if pub_key else password.strip()

    ex = _http_json(
        "POST",
        "/project/api/project/ldap/exchange_token",
        {"Accept": "application/json", "Content-Type": "application/json"},
        body={
            "org_uuid": org_uuid,
            "auth_info": {
                "org_uuid": org_uuid,
                "username": username.strip(),
                "password": enc_pw,
            },
        },
    )
    ex_tok = str(ex.get("token") or (ex.get("user") or {}).get("token") or "").strip()
    if not ex_tok:
        raise RuntimeError(f"ONES LDAP exchange_token 响应缺少 token：{list(ex.keys())}")

    # 优先检验 ex_tok 是否直接可用；若需二段交换则调 /project/api/project/sso/v2/login
    uid = str((ex.get("user") or {}).get("uuid") or USER_UUID).strip()
    name = str((ex.get("user") or {}).get("name") or username or DISPLAY_NAME).strip()
    try:
        info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{OKR_PARENT_UUID}", _headers(ex_tok, uid))
        if info.get("is_can_edit") or (info.get("permissions") or {}).get("can_edit", -1) >= 1:
            return ex_tok, uid, name
    except RuntimeError:
        pass

    # 二段 SSO 登录：third_party_type=3 (LDAP) 换取 temporary_sid → login_region_sso 换取正式令牌
    sso = _http_json(
        "POST",
        "/project/api/project/sso/v2/login",
        {"Accept": "application/json", "Content-Type": "application/json"},
        body={
            "org_uuid": org_uuid,
            "third_party_type": 3,
            "auth_info": json.dumps({
                "token": ex_tok,
                "bindedOrgUUID": org_uuid,
                "third_party_type": "3",
            }, separators=(",", ":")),
        },
    )
    temp_sid = str(sso.get("temporary_sid") or "").strip()
    if not temp_sid:
        user = sso.get("user") or {}
        tok = str(user.get("token") or sso.get("token") or ex_tok).strip()
        uid = str(user.get("uuid") or uid).strip()
        name = str(user.get("name") or name).strip()
        return tok, uid, name

    # 三段：用 temporary_sid 换 org_users + ones-ids-sid cookie → 标准 OAuth2 PKCE 换 access_token
    import hashlib  # noqa: PLC0415
    import http.cookiejar  # noqa: PLC0415
    import urllib.parse  # noqa: PLC0415

    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(cj))
    req = urllib.request.Request(
        BASE_URL + "/identity/api/login_region_sso",
        data=json.dumps({"temporary_sid": temp_sid}).encode("utf-8"),
        method="POST",
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    with opener.open(req, timeout=20) as resp:
        reg = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    org_users = reg.get("org_users") or []
    entry = None
    for item in org_users:
        if isinstance(item, dict) and ((item.get("org") or {}).get("org_uuid") == org_uuid or item.get("org_uuid") == org_uuid):
            entry = item
            break
    if entry is None and org_users:
        entry = org_users[0]
    if not isinstance(entry, dict):
        raise RuntimeError(f"login_region_sso 未返回可用 org_users（keys={list(reg.keys())}）")

    org_info = entry.get("org") or {}
    org_user = entry.get("org_user") or {}
    region_uuid = str(org_info.get("region_uuid") or entry.get("region_uuid") or "").strip()
    org_user_uuid = str(org_user.get("org_user_uuid") or org_user.get("uuid") or "").strip()

    # 四段：OAuth2 PKCE (/identity/authorize -> code -> /identity/oauth/token)
    verifier_chars = string.ascii_letters + string.digits + "-._~"
    code_verifier = "".join(secrets.choice(verifier_chars) for _ in range(48))
    code_challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    redirect_uri = f"{BASE_URL}/auth/authorize/callback"
    scope = (
        f"openid offline_access ones:org:{region_uuid}:{org_uuid}:{org_user_uuid}"
        if (region_uuid and org_uuid and org_user_uuid)
        else "openid offline_access ones:org"
    )

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    no_redir_opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(cj),
        _NoRedirect(),
    )
    auth_form = urllib.parse.urlencode({
        "client_id": "ones.v1",
        "scope": scope,
        "response_type": "code",
        "code_challenge_method": "S256",
        "code_challenge": code_challenge,
        "redirect_uri": redirect_uri,
        "state": urllib.parse.urlencode({"org_uuid": org_uuid}),
    }).encode("utf-8")
    auth_req = urllib.request.Request(
        BASE_URL + "/identity/authorize",
        data=auth_form,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "text/html,application/json"},
    )
    location = ""
    try:
        with no_redir_opener.open(auth_req, timeout=20) as resp:
            location = resp.headers.get("Location") or ""
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            location = e.headers.get("Location") or ""
        else:
            raise RuntimeError(f"ONES OAuth authorize HTTP {e.code}: {e.read().decode('utf-8','replace')[:300]}") from None

    qs = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
    code = (qs.get("code") or [""])[0]
    if not code:
        raise RuntimeError(f"ONES OAuth authorize 未返回 code（Location={location[:200]}）")

    tok_form = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "client_id": "ones.v1",
        "code": code,
        "code_verifier": code_verifier,
        "redirect_uri": redirect_uri,
    }).encode("utf-8")
    tok_req = urllib.request.Request(
        BASE_URL + "/identity/oauth/token",
        data=tok_form,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    with opener.open(tok_req, timeout=20) as resp:
        tok_data = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    access_token = str(tok_data.get("access_token") or "").strip()
    if not access_token:
        raise RuntimeError(f"ONES /identity/oauth/token 未返回 access_token（keys={list(tok_data.keys())}）")
    # 解析 JWT payload 里的 user_uuid（若存在）
    try:
        parts = access_token.split(".")
        if len(parts) >= 2:
            pad = "=" * (-len(parts[1]) % 4)
            claims = json.loads(base64.urlsafe_b64decode(parts[1] + pad).decode("utf-8", "replace"))
            uid = str(claims.get("user_uuid") or claims.get("sub") or uid).strip()
    except Exception:
        pass
    return access_token, uid, name


def login_personal(email: str, password: str) -> tuple[str, str, str]:
    """直连 ONES Classic 登录接口换取个人 Ones-Auth-Token 与 Ones-User-Id。"""
    payload = {"email": email, "password": password}
    req = urllib.request.Request(
        BASE_URL + "/project/api/project/auth/login",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    try:
        with _NO_PROXY.open(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"ONES 个人登录失败 HTTP {e.code}: {body}") from None
    user = data.get("user") or {}
    token = str(user.get("token") or data.get("token") or "").strip()
    user_id = str(user.get("uuid") or "").strip()
    name = str(user.get("name") or DISPLAY_NAME).strip()
    if not token or not user_id:
        raise RuntimeError("ONES 登录响应缺少 user.token / user.uuid")
    return token, user_id, name


def load_personal_auth() -> tuple[str, str, str]:
    """从 0600 私有文件读取个人 ONES 凭据（支持已存 token、LDAP 登录或邮箱登录）。"""
    if not AUTH_FILE.exists():
        raise RuntimeError(
            f"未找到个人鉴权配置 {AUTH_FILE}。请先运行：\n"
            f"  python3 {__file__} setup-auth"
        )
    mode = AUTH_FILE.stat().st_mode & 0o777
    if mode & 0o077:
        os.chmod(AUTH_FILE, 0o600)
    cfg = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
    if cfg.get("token") and cfg.get("user_id"):
        tok, uid, name = str(cfg["token"]), str(cfg["user_id"]), str(cfg.get("name") or DISPLAY_NAME)
        try:
            info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{OKR_PARENT_UUID}", _headers(tok, uid))
            if info.get("is_can_edit") or (info.get("permissions") or {}).get("can_edit", -1) >= 1:
                return tok, uid, name
        except RuntimeError:
            pass
    auth_mode = str(cfg.get("auth_mode") or "ldap").strip().lower()
    if auth_mode == "ldap" and cfg.get("username") and cfg.get("password"):
        tok, uid, name = login_ldap(str(cfg["username"]), str(cfg["password"]))
        cfg["token"], cfg["user_id"], cfg["name"] = tok, uid, name
        _save_auth_cfg(cfg)
        return tok, uid, name
    if cfg.get("email") and cfg.get("password"):
        tok, uid, name = login_personal(str(cfg["email"]), str(cfg["password"]))
        cfg["token"], cfg["user_id"], cfg["name"] = tok, uid, name
        _save_auth_cfg(cfg)
        return tok, uid, name
    raise RuntimeError(f"{AUTH_FILE} 缺少有效 token+user_id、ldap username+password 或 email+password")


def _save_auth_cfg(cfg: dict) -> None:
    AUTH_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(AUTH_DIR, 0o700)
    tmp = AUTH_FILE.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, AUTH_FILE)
    os.chmod(AUTH_FILE, 0o600)


# ---------- 规格 JSON → 原生 ONES 协同文档 JSON + Markdown 预览 ----------

def _text_block(segments: list[dict], heading: int | None = None) -> dict:
    b: dict = {"id": _rand_id(), "type": "text", "text": segments}
    if heading is not None:
        b["heading"] = heading
    return b


def _list_block(segments: list[dict], group_id: str, *, ordered: bool = False, start: int = 1, level: int = 1) -> dict:
    return {
        "id": _rand_id(),
        "type": "list",
        "groupId": group_id,
        "ordered": ordered,
        "start": start,
        "level": level,
        "text": segments,
    }


def _cell_paragraphs(lines: list[str], *, bold: bool = False) -> list[dict]:
    clean = [ln for ln in lines if ln is not None and str(ln).strip() != ""]
    if not clean:
        return [{"id": _rand_id(), "type": "text", "text": []}]
    out = []
    for ln in clean:
        seg: dict = {"insert": str(ln)}
        if bold:
            seg["attributes"] = {"style-bold": True}
        out.append({"id": _rand_id(), "type": "text", "text": [seg]})
    return out


def build_ones_doc(spec: dict, *, user_id: str = USER_UUID, display_name: str = DISPLAY_NAME, version: int = 1) -> dict:
    """将结构化 OKR JSON 转为 ONES Wiki 原生 online_page 协同文档 JSON。"""
    now_ms = int(time.time() * 1000)
    doc: dict = {
        "blocks": [],
        "comments": {},
        "meta": {
            "version": int(version),
            "updatedBy": {"userId": user_id, "displayName": display_name},
            "ctime": now_ms,
            "mtime": now_ms,
        },
    }
    blocks = doc["blocks"]

    title = str(spec["title"]).strip()
    mi = spec.get("meta_info") or {}

    # 1. 文档主标题 & 基本信息
    blocks.append(_text_block([{"insert": title}], heading=1))
    blocks.append(_text_block([{"insert": "基本信息"}], heading=1))
    blocks.append(_text_block([
        {"insert": "团队名称：", "attributes": {"style-bold": True}},
        {"insert": str(mi.get("team") or "系统平台组（前后端）")},
    ]))
    blocks.append(_text_block([
        {"insert": "OKR 时间范围：", "attributes": {"style-bold": True}},
        {"insert": str(mi.get("period") or "")},
    ]))
    blocks.append(_text_block([
        {"insert": "汇报人：", "attributes": {"style-bold": True}},
        {"insert": str(mi.get("owner") or display_name)},
    ]))
    live_url = str(mi.get("live_url") or "").strip()
    if live_url:
        blocks.append(_text_block([
            {"insert": "线上地址：", "attributes": {"style-bold": True}},
            {"insert": live_url, "attributes": {"link": live_url}},
        ]))
    if mi.get("updated_note"):
        blocks.append(_text_block([
            {"insert": "更新时间：", "attributes": {"style-bold": True}},
            {"insert": str(mi["updated_note"])},
        ]))

    # 2. 本月总览
    overview = spec.get("overview") or []
    if overview:
        blocks.append(_text_block([{"insert": "总览"}], heading=1))
        for para in overview:
            blocks.append(_text_block([{"insert": str(para)}]))

    # 3. 6 列 OKR 明细总表
    blocks.append(_text_block([{"insert": "OKR"}], heading=1))
    headers = ["O（目标）", "KR（关键结果）", "衡量标准", "本期结果", "完成度", "状态"]
    rows_data: list[list[list[dict]]] = [
        [_cell_paragraphs([h], bold=True) for h in headers]
    ]
    for obj in spec.get("objectives") or []:
        o_title = str(obj.get("o") or "").strip()
        krs = obj.get("krs") or []
        for idx, kr in enumerate(krs):
            o_cell = _cell_paragraphs([o_title], bold=True) if idx == 0 else _cell_paragraphs([])
            kr_cell = _cell_paragraphs([str(kr.get("kr") or "")], bold=False)
            crit = kr.get("criteria") or []
            crit_cell = _cell_paragraphs(crit if isinstance(crit, list) else [str(crit)])
            res = kr.get("result") or []
            res_cell = _cell_paragraphs(res if isinstance(res, list) else [str(res)])
            prog_cell = _cell_paragraphs([str(kr.get("progress") or "0%")])
            stat_cell = _cell_paragraphs([str(kr.get("status") or "📋 计划中")])
            rows_data.append([o_cell, kr_cell, crit_cell, res_cell, prog_cell, stat_cell])

    cell_ids: list[str] = []
    for row in rows_data:
        for cell_blks in row:
            cid = _rand_id("C")
            cell_ids.append(cid)
            doc[cid] = cell_blks

    blocks.append({
        "id": _rand_id("T"),
        "type": "table",
        "cols": 6,
        "rows": len(rows_data),
        "colsWidth": DEFAULT_COLS_WIDTH,
        "children": cell_ids,
    })

    # 4. 关键调整与复盘说明
    notes = spec.get("notes") or []
    if notes:
        blocks.append(_text_block([{"insert": str(spec.get("notes_heading") or "关键调整与复盘说明")}], heading=2))
        grp = _rand_id("G")
        for idx, n in enumerate(notes, 1):
            ntitle = str(n.get("title") or "").strip()
            nbody = str(n.get("body") or "").strip()
            segs = []
            if ntitle:
                segs.append({"insert": f"{ntitle}：", "attributes": {"style-bold": True}})
            segs.append({"insert": nbody})
            blocks.append(_list_block(segs, grp, ordered=False, start=idx, level=1))

    # 5. 下月重点计划
    next_plan = spec.get("next_plan") or []
    if next_plan:
        blocks.append(_text_block([{"insert": str(spec.get("next_plan_heading") or "下月重点计划")}], heading=2))
        grp2 = _rand_id("G")
        for idx, item in enumerate(next_plan, 1):
            blocks.append(_list_block([{"insert": str(item)}], grp2, ordered=True, start=idx, level=1))

    return doc


def render_markdown_preview(spec: dict) -> str:
    """将结构化 OKR JSON 渲染为易读的 Markdown 预览。"""
    mi = spec.get("meta_info") or {}
    lines = [
        f"# {spec['title']}",
        "",
        "## 基本信息",
        f"- **团队名称**：{mi.get('team', '系统平台组（前后端）')}",
        f"- **OKR 时间范围**：{mi.get('period', '')}",
        f"- **汇报人**：{mi.get('owner', DISPLAY_NAME)}",
    ]
    if mi.get("live_url"):
        lines.append(f"- **线上地址**：{mi['live_url']}")
    if mi.get("updated_note"):
        lines.append(f"- **更新时间**：{mi['updated_note']}")
    if spec.get("overview"):
        lines += ["", "## 总览"] + [str(p) for p in spec["overview"]]

    lines += [
        "",
        "## OKR",
        "| O（目标） | KR（关键结果） | 衡量标准 | 本期结果 | 完成度 | 状态 |",
        "|---|---|---|---|---|---|",
    ]
    def _esc(xs) -> str:
        if isinstance(xs, list):
            s = "<br>".join(str(x).replace("|", "\\|") for x in xs if str(x).strip())
        else:
            s = str(xs or "").replace("|", "\\|")
        return s

    for obj in spec.get("objectives") or []:
        o_title = str(obj.get("o") or "").strip().replace("|", "\\|")
        for idx, kr in enumerate(obj.get("krs") or []):
            ocol = f"**{o_title}**" if idx == 0 else ""
            lines.append(
                f"| {ocol} | {_esc(kr.get('kr'))} | {_esc(kr.get('criteria'))} | "
                f"{_esc(kr.get('result'))} | {_esc(kr.get('progress'))} | {_esc(kr.get('status'))} |"
            )

    if spec.get("notes"):
        lines += ["", f"## {spec.get('notes_heading') or '关键调整与复盘说明'}"]
        for n in spec["notes"]:
            t = str(n.get("title") or "").strip()
            b = str(n.get("body") or "").strip()
            lines.append(f"- **{t}**：{b}" if t else f"- {b}")

    if spec.get("next_plan"):
        lines += ["", f"## {spec.get('next_plan_heading') or '下月重点计划'}"]
        for i, it in enumerate(spec["next_plan"], 1):
            lines.append(f"{i}. {it}")

    return "\n".join(lines)


# ---------- 纯标准库 RFC6455 WebSocket + Wiz ShareDB ot-json1 写入 ----------

class _SimpleWS:
    """最小纯标准库 RFC6455 WebSocket 客户端（仅用于内网 ONES Wiz ShareDB 文本帧通信）。"""

    def __init__(self, url: str, extra_headers: dict[str, str] | None = None, timeout: float = 20.0):
        u = urllib.parse.urlparse(url)
        use_tls = u.scheme == "wss"
        host = u.hostname or ""
        port = u.port or (443 if use_tls else 80)
        path = u.path + (f"?{u.query}" if u.query else "")
        raw_sock = socket.create_connection((host, port), timeout=timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw_sock, server_hostname=host) if use_tls else raw_sock
        self.sock.settimeout(timeout)
        self._buf = bytearray()

        ws_key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        host_hdr = f"{host}:{port}" if u.port else host
        hdr_lines = [
            f"GET {path} HTTP/1.1",
            f"Host: {host_hdr}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {ws_key}",
            "Sec-WebSocket-Version: 13",
            f"Origin: {BASE_URL}",
        ]
        for k, v in (extra_headers or {}).items():
            hdr_lines.append(f"{k}: {v}")
        req_bytes = ("\r\n".join(hdr_lines) + "\r\n\r\n").encode("utf-8")
        self.sock.sendall(req_bytes)

        # Read HTTP 101 response headers
        while b"\r\n\r\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket 握手中断")
            self._buf.extend(chunk)
        sep = self._buf.index(b"\r\n\r\n")
        head = bytes(self._buf[:sep]).decode("iso-8859-1", "replace")
        del self._buf[:sep + 4]
        status_line = head.splitlines()[0] if head else ""
        if "101" not in status_line:
            raise RuntimeError(f"WebSocket 握手失败: {status_line}")

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise EOFError("WebSocket 连接关闭")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        mask = secrets.token_bytes(4)
        n = len(payload)
        header = bytearray([0x81])  # FIN + text frame
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + mask + masked)

    def recv_text(self) -> str:
        msg_chunks: list[bytes] = []
        while True:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else b""
            data = self._recv_exact(length) if length else b""
            if masked:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if opcode == 0x8:  # close
                raise EOFError("WebSocket 服务端关闭连接")
            if opcode == 0x9:  # ping -> pong
                self._send_pong(data)
                continue
            if opcode == 0xA:  # pong
                continue
            msg_chunks.append(data)
            if fin:
                return b"".join(msg_chunks).decode("utf-8", "replace")

    def _send_pong(self, payload: bytes) -> None:
        mask = secrets.token_bytes(4)
        n = len(payload)
        hdr = bytes([0x8A, 0x80 | n]) if n < 126 else (bytes([0x8A, 0x80 | 126]) + struct.pack("!H", n))
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(hdr + mask + masked)

    def close(self) -> None:
        try:
            mask = secrets.token_bytes(4)
            self.sock.sendall(bytes([0x88, 0x80]) + mask)
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


def _build_json1_replace_op(old_data: dict, new_doc: dict) -> list:
    """构造 ShareDB ot-json1 根对象多键替换操作：保留 comments/authors/commentators，更新 blocks 与全部表格单元格键。"""
    preserve = {"comments", "meta", "authors", "commentators"}
    old_keys = set(old_data.keys()) - preserve
    new_keys = set(new_doc.keys()) - preserve

    ops = []
    for k in sorted(old_keys | new_keys):
        if k in old_keys and k in new_keys:
            ops.append([k, {"r": True, "i": new_doc[k]}])
        elif k in new_keys:
            ops.append([k, {"i": new_doc[k]}])
        else:
            ops.append([k, {"r": True}])
    if not ops:
        return []
    return ops[0] if len(ops) == 1 else ops


def write_wiz_doc(page_uuid: str, ref_uuid: str, new_doc: dict, hdrs: dict[str, str], *, user_id: str, display_name: str) -> int:
    """通过 ONES Wiz ShareDB WebSocket 将 new_doc 写入协同文档，返回写入后的 ShareDB 版本号。"""
    tok_resp = _http_json(
        "GET",
        f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{page_uuid}/token?action=edit",
        hdrs,
    )
    wiz_token = str(tok_resp.get("token") or "").strip()
    if not wiz_token:
        raise RuntimeError(f"获取协同文档编辑令牌失败（page={page_uuid}）")

    api_base = f"{BASE_URL}/wiki/api/wiki/editor/{TEAM_UUID}/{ref_uuid}"
    b64_base = base64.b64encode(api_base.encode("utf-8")).decode("ascii")
    # Step 1: HTTP auth check
    auth_req = urllib.request.Request(
        api_base + "/auth",
        headers={"x-live-editor-token": wiz_token, "x-live-editor-base-url": b64_base},
    )
    with _NO_PROXY.open(auth_req, timeout=15) as r:
        if r.status != 200:
            raise RuntimeError(f"Wiz /auth 校验失败 HTTP {r.status}")

    ws_url = api_base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    ws = _SimpleWS(ws_url, extra_headers={"x-live-editor-token": wiz_token, "x-live-editor-base-url": b64_base})
    try:
        # Step 2: ShareDB handshake (init -> hs -> hs)
        init_msg = json.loads(ws.recv_text())
        if init_msg.get("a") != "init":
            raise RuntimeError(f"ShareDB 期望 init，收到: {init_msg}")
        client_id = init_msg.get("id")
        ws.send_text(json.dumps({
            "a": "hs",
            "id": client_id,
            "auth": {
                "appId": TEAM_UUID,
                "docId": ref_uuid,
                "userId": user_id,
                "permission": "w",
                "token": wiz_token,
                "displayName": display_name,
                "avatarUrl": "",
            },
            "options": {"ping": {"interval": 10000, "timeout": 30000}},
        }, ensure_ascii=False))

        # Wait for hs ack
        for _ in range(10):
            m = json.loads(ws.recv_text())
            if m.get("error"):
                raise RuntimeError(f"ShareDB 握手失败: {m['error']}")
            if m.get("a") == "hs":
                break

        # Step 3: Fetch current document state
        ws.send_text(json.dumps({"a": "f", "c": TEAM_UUID, "d": ref_uuid}))
        fetched = None
        for _ in range(10):
            m = json.loads(ws.recv_text())
            if m.get("error"):
                raise RuntimeError(f"ShareDB fetch 失败: {m['error']}")
            if m.get("a") == "f" and m.get("d") == ref_uuid:
                fetched = m.get("data") or {}
                break
        if fetched is None:
            raise RuntimeError("ShareDB 未返回文档内容")

        ver = int(fetched.get("v") or 0)
        doc_type = fetched.get("type")
        old_data = fetched.get("data")

        # Step 4: Submit create or ot-json1 replace op
        if doc_type is None or not isinstance(old_data, dict):
            op_msg = {
                "a": "op",
                "c": TEAM_UUID,
                "d": ref_uuid,
                "v": ver,
                "seq": 1,
                "create": {"type": "ot-json1", "data": new_doc},
            }
        else:
            op = _build_json1_replace_op(old_data, new_doc)
            if not op:
                return ver
            op_msg = {
                "a": "op",
                "c": TEAM_UUID,
                "d": ref_uuid,
                "v": ver,
                "seq": 1,
                "op": op,
            }
        ws.send_text(json.dumps(op_msg, ensure_ascii=False))

        # Wait for op ack
        for _ in range(15):
            m = json.loads(ws.recv_text())
            if m.get("error"):
                raise RuntimeError(f"ShareDB op 被拒: {m['error']}")
            if m.get("a") == "op" and m.get("d") == ref_uuid:
                return int(m.get("v", ver)) + 1
        raise RuntimeError("ShareDB op 未收到确认")
    finally:
        ws.close()


def backup_page(tok: str, page_uuid: str, user_id: str = "") -> pathlib.Path:
    info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{page_uuid}", _headers(tok, user_id))
    content = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{page_uuid}/content", _headers(tok, user_id))
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(TZ).strftime("%Y%m%d-%H%M%S")
    out = BACKUP_DIR / f"{page_uuid}-{ts}.json"
    out.write_text(json.dumps({"info": info, "content": content}, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


# ---------- CLI 子命令 ----------

def cmd_list(_args) -> int:
    tok = _load_ro_token()
    data = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/space/{SPACE_UUID}/pages", _headers(tok))
    kids = [p for p in (data.get("pages") or []) if p.get("parent_uuid") == OKR_PARENT_UUID]
    print(f"Pages under 吴安 > OKR ({OKR_PARENT_UUID}):")
    for p in kids:
        print(f"  - {p['title']} | uuid={p['uuid']} | version={p.get('version', '?')} | url={BASE_URL}/wiki#/team/{TEAM_UUID}/page/{p['uuid']}")
    return 0


def cmd_read(args) -> int:
    tok = _load_ro_token()
    if args.backup:
        bpath = backup_page(tok, args.page)
        print(f"Backed up to: {bpath}")
    info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{args.page}", _headers(tok))
    raw = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{args.page}/content", _headers(tok))
    doc = json.loads(raw["content"])
    print(f"Title: {info.get('title')} (uuid={args.page}, version={info.get('version')}, blocks={len(doc.get('blocks') or [])})")
    return 0


def cmd_setup_auth(_args) -> int:
    print(f"配置个人 ONES LDAP 鉴权（写入 {AUTH_FILE}，权限 0600，绝不回显密码）")
    username = input("ONES LDAP 账号（如 wuan）: ").strip()
    password = getpass.getpass("ONES LDAP 密码: ")
    if not username or not password:
        raise RuntimeError("账号和密码不能为空")
    tok, uid, name = login_ldap(username, password)
    _save_auth_cfg({"auth_mode": "ldap", "username": username, "password": password, "token": tok, "user_id": uid, "name": name})
    print(f"LDAP 登录验证成功：user={name} ({uid})，已安全保存到 {AUTH_FILE} (0600)")
    return 0


def cmd_render(args) -> int:
    spec = json.loads(pathlib.Path(args.spec).read_text(encoding="utf-8"))
    print(render_markdown_preview(spec))
    if args.out_doc:
        doc = build_ones_doc(spec)
        pathlib.Path(args.out_doc).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        sys.stderr.write(f"Wrote ONES doc JSON to {args.out_doc}\n")
    return 0


def cmd_publish(args) -> int:
    spec = json.loads(pathlib.Path(args.spec).read_text(encoding="utf-8"))
    title = str(spec["title"]).strip()
    ro_tok = _load_ro_token()

    # Check existing children under parent
    tree = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/space/{SPACE_UUID}/pages", _headers(ro_tok))
    siblings = [p for p in (tree.get("pages") or []) if p.get("parent_uuid") == args.parent]
    same_title = [p for p in siblings if p.get("title", "").strip() == title]

    target_uuid = args.page
    if not target_uuid and same_title:
        target_uuid = same_title[0]["uuid"]

    if target_uuid:
        bpath = backup_page(ro_tok, target_uuid)
        print(f"[Backup] Existing page {target_uuid} saved to {bpath}")

    print("\n===== MARKDOWN PREVIEW =====\n")
    print(render_markdown_preview(spec))
    print("\n============================\n")

    if not args.apply:
        action = f"UPDATE existing page {target_uuid} ({title})" if target_uuid else f"CREATE new page under {args.parent} ({title})"
        print(f"[DRY-RUN] Planned action: {action}")
        print("[DRY-RUN] No changes written to ONES Wiki. Re-run with --apply after user confirmation.")
        return 0

    tok, uid, name = load_personal_auth()
    hdrs = _headers(tok, uid)

    if not target_uuid:
        if not args.create:
            raise RuntimeError(f"未找到同名页面 {title} 且未指定 --create")
        created = _http_json(
            "POST",
            f"/wiki/api/wiki/team/{TEAM_UUID}/online_pages/add",
            hdrs,
            body={
                "space_uuid": SPACE_UUID,
                "parent_uuid": args.parent,
                "title": title,
            },
        )
        page_obj = created.get("page") or created
        target_uuid = str(page_obj.get("uuid") or "").strip()
        if not target_uuid:
            raise RuntimeError(f"创建页面返回异常（缺少 uuid）：{json.dumps(created, ensure_ascii=False)[:300]}")
        info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{target_uuid}", hdrs)
        ref_uuid = str(info.get("ref_uuid") or page_obj.get("ref_uuid") or "").strip()
        if not ref_uuid:
            raise RuntimeError(f"新建页面 {target_uuid} 缺少 ref_uuid")
        doc = build_ones_doc(spec, user_id=uid, display_name=name, version=1)
        ws_ver = write_wiz_doc(target_uuid, ref_uuid, doc, hdrs, user_id=uid, display_name=name)
        _http_json(
            "POST",
            f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{target_uuid}/publish",
            hdrs,
            body={"title": title},
        )
        print(f"[APPLIED] Created & published (sharedb_v={ws_ver}): {title} -> {BASE_URL}/wiki#/team/{TEAM_UUID}/page/{target_uuid}")
    else:
        info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{target_uuid}", hdrs)
        ref_uuid = str(info.get("ref_uuid") or "").strip()
        if not ref_uuid:
            raise RuntimeError(f"目标页面 {target_uuid} 缺少 ref_uuid")
        doc = build_ones_doc(spec, user_id=uid, display_name=name, version=int(info.get("version") or 1) + 1)
        ws_ver = write_wiz_doc(target_uuid, ref_uuid, doc, hdrs, user_id=uid, display_name=name)
        if str(info.get("title") or "").strip() != title:
            _http_json(
                "POST",
                f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{target_uuid}/update_title",
                hdrs,
                body={"title": title},
            )
        _http_json(
            "POST",
            f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{target_uuid}/publish",
            hdrs,
            body={"title": title},
        )
        print(f"[APPLIED] Updated & published (sharedb_v={ws_ver}): {title} -> {BASE_URL}/wiki#/team/{TEAM_UUID}/page/{target_uuid}")

    # Read-back verification（核对真实落盘块数与表格）
    verify_info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{target_uuid}", hdrs)
    verify_raw = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{target_uuid}/content", hdrs)
    verify_doc = json.loads(verify_raw["content"])
    v_blocks = verify_doc.get("blocks") or []
    v_tables = [b for b in v_blocks if b.get("type") == "table"]
    if len(v_blocks) < 5 or not v_tables:
        raise RuntimeError(f"回读校验失败：正文未真正落地（blocks={len(v_blocks)}, tables={len(v_tables)}）")
    print(
        f"[VERIFIED] uuid={target_uuid}, title={verify_info.get('title')}, "
        f"version={verify_info.get('version')}, blocks={len(v_blocks)}, "
        f"table_rows={v_tables[0].get('rows')}, table_cols={v_tables[0].get('cols')}"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Read, render, backup, and publish monthly OKR pages in ONES Wiki.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List OKR pages under 吴安 > OKR")

    p_read = sub.add_parser("read", help="Read and optionally backup an ONES Wiki page")
    p_read.add_argument("--page", required=True)
    p_read.add_argument("--backup", action="store_true")

    sub.add_parser("setup-auth", help="Interactively configure personal ONES auth in ~/.config/ones-wiki-okr/auth.json (0600)")

    p_ren = sub.add_parser("render", help="Render OKR spec JSON to Markdown preview and optional ONES doc JSON")
    p_ren.add_argument("--spec", required=True)
    p_ren.add_argument("--out-doc", default="")

    p_pub = sub.add_parser("publish", help="Dry-run preview or --apply create/update ONES Wiki OKR page")
    p_pub.add_argument("--spec", required=True)
    p_pub.add_argument("--page", default="", help="Target existing page UUID (optional if same title exists)")
    p_pub.add_argument("--create", action="store_true", help="Allow creating a new page when target does not exist")
    p_pub.add_argument("--parent", default=OKR_PARENT_UUID, help="Parent page UUID (default Nr7wae6P)")
    p_pub.add_argument("--apply", action="store_true", help="Actually write to ONES Wiki (default is dry-run)")

    args = ap.parse_args()
    dispatch = {
        "list": cmd_list,
        "read": cmd_read,
        "setup-auth": cmd_setup_auth,
        "render": cmd_render,
        "publish": cmd_publish,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
