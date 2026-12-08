#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ONES Wiki 周报文档实时读写与原生 Wiz 块发布脚本（纯标准库）。

目标目录：系统平台组 > 个人成长 > 吴安 > 周报 (G2BQJjwC) > {YYYY} > {M}月- 第{一二三四五}周

特性：
1. 复用 ~/.config/ones-wiki-okr/auth.json（0600 个人鉴权，与 monthly-okr 共享，绝不打印密钥）；
2. 自动检测本机代理 TUN 假 IP（198.18.0.0/15）并无缝回退直连内网 192.168.3.168 + Host: ones.fabu.ai
   （同时支持 HTTP API 与 ShareDB WebSocket）；
3. 原生 Markdown → ONES Wiz Block 转换，1:1 还原历史周报样式（H1 标题、H2 模块、hr 分隔线、
   跨二级子项连续编号的一级有序列表、二级无序列表、行内加粗/代码/加粗代码与引用块）；
4. 覆盖已有周报前强制备份原页面完整 JSON 至 ~/.config/ones-wiki-okr/backups/，写入后自动回读校验。

用法：
  python3 ones_wiki_weekly.py resolve [--date YYYY-MM-DD]
  python3 ones_wiki_weekly.py list [--year 2026]
  python3 ones_wiki_weekly.py read --page LaFzfPxB [--backup]
  python3 ones_wiki_weekly.py render --markdown report.md [--date YYYY-MM-DD] [--out-doc doc.json]
  python3 ones_wiki_weekly.py publish --markdown report.md [--date YYYY-MM-DD] [--title ...] [--apply]
  python3 ones_wiki_weekly.py setup-auth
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
import re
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
from datetime import date, datetime, timedelta, timezone

ONES_HOST = "ones.fabu.ai"
ONES_FALLBACK_IP = os.environ.get("ONES_WIKI_FALLBACK_IP", "192.168.3.168").strip()
PUBLIC_BASE_URL = f"http://{ONES_HOST}"

TEAM_UUID = "XFjaUSGp"
SPACE_UUID = "3YtWT8bx"
WEEKLY_ROOT_UUID = "G2BQJjwC"
USER_UUID = "UhR21gFD"
DISPLAY_NAME = "wuan"
TZ = timezone(timedelta(hours=8))
CN_WEEKS = ("一", "二", "三", "四", "五")

AUTH_DIR = pathlib.Path.home() / ".config" / "ones-wiki-okr"
AUTH_FILE = AUTH_DIR / "auth.json"
BACKUP_DIR = AUTH_DIR / "backups"

_ID_CHARS = string.ascii_letters + string.digits + "_"
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_CONNECT_HOST_CACHE: str | None = None


def _rand_id(prefix: str = "W", length: int = 9) -> str:
    body = "".join(secrets.choice(_ID_CHARS) for _ in range(length - len(prefix)))
    return prefix + body


def resolve_week(date_str: str | None = None) -> dict:
    """按周五归属法计算周次与标题（与 collect_weekly_work.py 完全一致）。"""
    target = date.fromisoformat(date_str.strip()) if date_str else datetime.now(TZ).date()
    monday = target - timedelta(days=target.weekday())
    friday = monday + timedelta(days=4)
    year = str(friday.year)
    month = friday.month
    week_index = min(5, max(1, (friday.day - 1) // 7 + 1))
    title = f"{month}月- 第{CN_WEEKS[week_index - 1]}周"
    return {
        "target_date": target.isoformat(),
        "monday": monday.isoformat(),
        "friday": friday.isoformat(),
        "year": year,
        "month": month,
        "week_index": week_index,
        "title": title,
        "date_range": f"{monday:%Y.%m.%d} – {friday:%Y.%m.%d}",
    }


# ---------- 内网直连与 TUN 假 IP 穿透 ----------

def _connect_host() -> str:
    """若本机 TUN 代理把 ones.fabu.ai 解析成 198.18/19 假 IP，自动回退直连内网 192.168.3.168。"""
    global _CONNECT_HOST_CACHE
    if _CONNECT_HOST_CACHE:
        return _CONNECT_HOST_CACHE
    try:
        ip = socket.gethostbyname(ONES_HOST)
        if ip.startswith(("198.18.", "198.19.")):
            _CONNECT_HOST_CACHE = ONES_FALLBACK_IP
        else:
            _CONNECT_HOST_CACHE = ONES_HOST
    except OSError:
        _CONNECT_HOST_CACHE = ONES_FALLBACK_IP
    return _CONNECT_HOST_CACHE


def _api_base() -> str:
    return f"http://{_connect_host()}"


def _headers(token: str, user_id: str = "") -> dict[str, str]:
    h = {
        "Host": ONES_HOST,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
        "Ones-Auth-Token": token,
    }
    if user_id:
        h["Ones-User-Id"] = user_id
    return h


def _http_json(method: str, path: str, headers: dict[str, str], body: dict | None = None) -> dict:
    global _CONNECT_HOST_CACHE
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    hdrs = {"Host": ONES_HOST, **headers}
    for attempt in range(2):
        req = urllib.request.Request(_api_base() + path, data=data, method=method, headers=hdrs)
        try:
            with _NO_PROXY.open(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", "replace")[:400]
            raise RuntimeError(f"ONES HTTP {e.code} on {method} {path}: {err_body}") from None
        except Exception:
            if attempt == 0 and _connect_host() != ONES_FALLBACK_IP:
                _CONNECT_HOST_CACHE = ONES_FALLBACK_IP
                continue
            raise
    return {}


# ---------- 个人鉴权（复用 ~/.config/ones-wiki-okr/auth.json） ----------

def _rsa_encrypt_b64(public_key_pem: str, plaintext: str) -> str:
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


def _save_auth_cfg(cfg: dict) -> None:
    AUTH_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(AUTH_DIR, 0o700)
    tmp = AUTH_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(AUTH_FILE)


def login_ldap(username: str, password: str) -> tuple[str, str, str]:
    sup = _http_json("GET", "/project/api/project/auth/login_support", {"Accept": "application/json"})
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
            "auth_info": {"org_uuid": org_uuid, "username": username.strip(), "password": enc_pw},
        },
    )
    ex_tok = str(ex.get("token") or (ex.get("user") or {}).get("token") or "").strip()
    if not ex_tok:
        raise RuntimeError(f"ONES LDAP exchange_token 缺少 token：{list(ex.keys())}")
    uid = str((ex.get("user") or {}).get("uuid") or USER_UUID).strip()
    name = str((ex.get("user") or {}).get("name") or username or DISPLAY_NAME).strip()
    try:
        info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{WEEKLY_ROOT_UUID}", _headers(ex_tok, uid))
        if info.get("is_can_edit") or (info.get("permissions") or {}).get("can_edit", -1) >= 1:
            return ex_tok, uid, name
    except RuntimeError:
        pass

    sso = _http_json(
        "POST",
        "/project/api/project/sso/v2/login",
        {"Accept": "application/json", "Content-Type": "application/json"},
        body={
            "org_uuid": org_uuid,
            "third_party_type": 3,
            "auth_info": json.dumps({"token": ex_tok, "bindedOrgUUID": org_uuid, "third_party_type": "3"}, separators=(",", ":")),
        },
    )
    temp_sid = str(sso.get("temporary_sid") or "").strip()
    if not temp_sid:
        user = sso.get("user") or {}
        return str(user.get("token") or sso.get("token") or ex_tok).strip(), str(user.get("uuid") or uid).strip(), str(user.get("name") or name).strip()

    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(cj))
    req = urllib.request.Request(
        _api_base() + "/identity/api/login_region_sso",
        data=json.dumps({"temporary_sid": temp_sid}).encode("utf-8"),
        method="POST",
        headers={"Host": ONES_HOST, "Accept": "application/json", "Content-Type": "application/json"},
    )
    with opener.open(req, timeout=20) as resp:
        reg = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    org_users = reg.get("org_users") or []
    entry = next(
        (it for it in org_users if isinstance(it, dict) and ((it.get("org") or {}).get("org_uuid") == org_uuid or it.get("org_uuid") == org_uuid)),
        org_users[0] if org_users else None,
    )
    if not isinstance(entry, dict):
        raise RuntimeError(f"login_region_sso 未返回可用 org_users（keys={list(reg.keys())}）")

    org_info = entry.get("org") or {}
    org_user = entry.get("org_user") or {}
    region_uuid = str(org_info.get("region_uuid") or entry.get("region_uuid") or "").strip()
    org_user_uuid = str(org_user.get("org_user_uuid") or org_user.get("uuid") or "").strip()

    verifier_chars = string.ascii_letters + string.digits + "-._~"
    code_verifier = "".join(secrets.choice(verifier_chars) for _ in range(48))
    code_challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    redirect_uri = f"{PUBLIC_BASE_URL}/auth/authorize/callback"
    scope = (
        f"openid offline_access ones:org:{region_uuid}:{org_uuid}:{org_user_uuid}"
        if (region_uuid and org_uuid and org_user_uuid)
        else "openid offline_access ones:org"
    )

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    no_redir = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(cj), _NoRedirect())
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
        _api_base() + "/identity/authorize",
        data=auth_form,
        method="POST",
        headers={"Host": ONES_HOST, "Content-Type": "application/x-www-form-urlencoded", "Accept": "text/html,application/json"},
    )
    location = ""
    try:
        with no_redir.open(auth_req, timeout=20) as resp:
            location = resp.headers.get("Location") or ""
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            location = e.headers.get("Location") or ""
        else:
            raise RuntimeError(f"ONES OAuth authorize HTTP {e.code}") from None

    qs = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
    code = (qs.get("code") or [""])[0]
    if not code:
        raise RuntimeError("ONES OAuth authorize 未返回 code")

    tok_form = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "client_id": "ones.v1",
        "code": code,
        "code_verifier": code_verifier,
        "redirect_uri": redirect_uri,
    }).encode("utf-8")
    tok_req = urllib.request.Request(
        _api_base() + "/identity/oauth/token",
        data=tok_form,
        method="POST",
        headers={"Host": ONES_HOST, "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    with opener.open(tok_req, timeout=20) as resp:
        tok_data = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    access_token = str(tok_data.get("access_token") or "").strip()
    if not access_token:
        raise RuntimeError("ONES /identity/oauth/token 未返回 access_token")
    try:
        parts = access_token.split(".")
        if len(parts) >= 2:
            pad = "=" * (-len(parts[1]) % 4)
            claims = json.loads(base64.urlsafe_b64decode(parts[1] + pad).decode("utf-8", "replace"))
            uid = str(claims.get("user_uuid") or claims.get("sub") or uid).strip()
    except Exception:
        pass
    return access_token, uid, name


def load_personal_auth() -> tuple[str, str, str]:
    if not AUTH_FILE.exists():
        raise RuntimeError(f"未找到个人鉴权配置 {AUTH_FILE}。请先运行：\n  python3 {__file__} setup-auth")
    cfg = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
    tok = str(cfg.get("token") or "").strip()
    uid = str(cfg.get("user_id") or USER_UUID).strip()
    name = str(cfg.get("name") or DISPLAY_NAME).strip()
    if tok:
        try:
            info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{WEEKLY_ROOT_UUID}", _headers(tok, uid))
            if info.get("uuid"):
                return tok, uid, name
        except RuntimeError:
            pass
    if cfg.get("username") and cfg.get("password"):
        tok, uid, name = login_ldap(str(cfg["username"]), str(cfg["password"]))
        cfg.update({"token": tok, "user_id": uid, "name": name})
        _save_auth_cfg(cfg)
        return tok, uid, name
    raise RuntimeError(f"{AUTH_FILE} 中令牌已失效且缺少可自动刷新的凭据，请重新运行 setup-auth")


# ---------- Markdown → 原生 ONES Wiz Block 转换 ----------

_INLINE_TOKEN_RE = re.compile(r"(\*\*.*?\*\*|`[^`]+`)")


def _parse_inline(text: str, *, bold: bool = False) -> list[dict]:
    """解析行内 **加粗**、`行内代码` 以及嵌套 **...`code`...** 为 ONES Wiz Delta ops。"""
    if not text:
        return [{"insert": ""}]
    ops: list[dict] = []
    pos = 0
    for m in _INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            plain = text[pos:m.start()]
            ops.append({"insert": plain, "attributes": {"style-bold": True}} if bold else {"insert": plain})
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            ops.extend(_parse_inline(tok[2:-2], bold=True))
        elif tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
            attrs = {"style-code": True}
            if bold:
                attrs = {"style-bold": True, "style-code": True}
            ops.append({"insert": tok[1:-1], "attributes": attrs})
        else:
            ops.append({"insert": tok, "attributes": {"style-bold": True}} if bold else {"insert": tok})
        pos = m.end()
    if pos < len(text):
        tail = text[pos:]
        ops.append({"insert": tail, "attributes": {"style-bold": True}} if bold else {"insert": tail})
    return ops or [{"insert": ""}]


def markdown_to_wiz_doc(
    markdown_text: str,
    title: str,
    *,
    user_id: str = USER_UUID,
    display_name: str = DISPLAY_NAME,
    version: int = 1,
) -> dict:
    """将标准周报 Markdown 1:1 转换为 ONES Wiki 原生 Wiz 文档 JSON（严格对齐 FAmGFzfQ / LaFzfPxB）。"""
    blocks: list[dict] = [
        {
            "id": _rand_id("W"),
            "type": "text",
            "text": [{"insert": title}],
            "heading": 1,
            "quoted": False,
        }
    ]

    # 跟踪当前小节内的有序列表 groupId（跨二级无序子项保持连续编号 1, 2, 3）
    cur_ord_group: str | None = None
    cur_ord_idx: int = 0
    cur_ul_l1_group: str | None = None
    cur_ul_l1_idx: int = 0
    cur_ul_l2_group: str | None = None
    cur_ul_l2_idx: int = 0

    def reset_ul_l1() -> None:
        nonlocal cur_ul_l1_group, cur_ul_l1_idx
        cur_ul_l1_group, cur_ul_l1_idx = None, 0

    def reset_ul_l2() -> None:
        nonlocal cur_ul_l2_group, cur_ul_l2_idx
        cur_ul_l2_group, cur_ul_l2_idx = None, 0

    def reset_all_lists() -> None:
        nonlocal cur_ord_group, cur_ord_idx
        cur_ord_group, cur_ord_idx = None, 0
        reset_ul_l1()
        reset_ul_l2()

    lines = markdown_text.splitlines()
    for idx, raw in enumerate(lines):
        stripped = raw.strip()
        if not stripped:
            reset_ul_l2()
            continue

        # 跳过文档最顶部的 H1（已统一由页面标题生成 Block 0）
        if stripped.startswith("# ") and not stripped.startswith("## "):
            if idx <= 2:
                continue
            reset_all_lists()
            blocks.append({
                "id": _rand_id("W"),
                "type": "text",
                "text": _parse_inline(stripped[2:].strip()),
                "heading": 1,
                "quoted": False,
            })
            continue

        # 水平分隔线 ---
        if re.fullmatch(r"[-*_]{3,}", stripped):
            reset_all_lists()
            blocks.append({
                "id": _rand_id("W"),
                "type": "embed",
                "embedType": "hr",
                "embedData": {},
            })
            continue

        # H2 / H3 标题
        m_h = re.match(r"^(#{2,4})\s+(.+)$", stripped)
        if m_h:
            reset_all_lists()
            level = len(m_h.group(1))
            blocks.append({
                "id": _rand_id("W"),
                "type": "text",
                "text": _parse_inline(m_h.group(2).strip()),
                "heading": level,
            })
            continue

        # 引用块 > ...
        if stripped.startswith(">"):
            reset_all_lists()
            qtext = stripped[1:].strip()
            blocks.append({
                "id": _rand_id("W"),
                "type": "text",
                "text": _parse_inline(qtext),
                "quoted": True,
            })
            continue

        indent = len(raw) - len(raw.lstrip(" \t"))
        # 一级有序列表 1. ...
        m_ol = re.match(r"^\d+\.\s+(.+)$", stripped)
        if m_ol and indent < 2:
            reset_ul_l1()
            reset_ul_l2()
            if cur_ord_group is None:
                cur_ord_group = _rand_id("G")
                cur_ord_idx = 0
            cur_ord_idx += 1
            blocks.append({
                "id": _rand_id("W"),
                "type": "list",
                "groupId": cur_ord_group,
                "ordered": True,
                "start": cur_ord_idx,
                "text": _parse_inline(m_ol.group(1).strip()),
                "level": 1,
            })
            continue

        # 无序列表 - / * （支持一级与缩进二级）
        m_ul = re.match(r"^[-*•]\s+(.+)$", stripped)
        if m_ul:
            content = m_ul.group(1).strip()
            if indent >= 2:
                reset_ul_l1()
                if cur_ul_l2_group is None:
                    cur_ul_l2_group = _rand_id("G")
                    cur_ul_l2_idx = 0
                cur_ul_l2_idx += 1
                blocks.append({
                    "id": _rand_id("W"),
                    "type": "list",
                    "groupId": cur_ul_l2_group,
                    "ordered": False,
                    "start": cur_ul_l2_idx,
                    "text": _parse_inline(content),
                    "level": 2,
                })
            else:
                cur_ord_group, cur_ord_idx = None, 0
                reset_ul_l2()
                if cur_ul_l1_group is None:
                    cur_ul_l1_group = _rand_id("G")
                    cur_ul_l1_idx = 0
                cur_ul_l1_idx += 1
                blocks.append({
                    "id": _rand_id("W"),
                    "type": "list",
                    "groupId": cur_ul_l1_group,
                    "ordered": False,
                    "start": cur_ul_l1_idx,
                    "text": _parse_inline(content),
                    "level": 1,
                })
            continue

        # 普通段落
        reset_all_lists()
        blocks.append({
            "id": _rand_id("W"),
            "type": "text",
            "text": _parse_inline(stripped),
        })

    now_ms = int(time.time() * 1000)
    return {
        "blocks": blocks,
        "comments": {},
        "meta": {
            "version": version,
            "updatedBy": {"userId": user_id, "displayName": display_name},
            "ctime": now_ms,
            "mtime": now_ms,
        },
        "authors": [user_id],
        "commentators": [],
    }


# ---------- 纯标准库 RFC6455 WebSocket + ShareDB ot-json1 写入 ----------

class _SimpleWS:
    def __init__(self, url: str, extra_headers: dict[str, str] | None = None, *, host_header: str = ONES_HOST, timeout: float = 20.0):
        u = urllib.parse.urlparse(url)
        use_tls = u.scheme == "wss"
        connect_host = u.hostname or ""
        port = u.port or (443 if use_tls else 80)
        path = u.path + (f"?{u.query}" if u.query else "")
        raw_sock = socket.create_connection((connect_host, port), timeout=timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw_sock, server_hostname=host_header) if use_tls else raw_sock
        self.sock.settimeout(timeout)
        self._buf = bytearray()

        ws_key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        hdr_lines = [
            f"GET {path} HTTP/1.1",
            f"Host: {host_header}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {ws_key}",
            "Sec-WebSocket-Version: 13",
            f"Origin: {PUBLIC_BASE_URL}",
        ]
        for k, v in (extra_headers or {}).items():
            hdr_lines.append(f"{k}: {v}")
        self.sock.sendall(("\r\n".join(hdr_lines) + "\r\n\r\n").encode("utf-8"))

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
        header = bytearray([0x81])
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
        chunks: list[bytes] = []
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
            if opcode == 0x8:
                raise EOFError("WebSocket 服务端关闭连接")
            if opcode == 0x9:
                self._send_pong(data)
                continue
            if opcode == 0xA:
                continue
            chunks.append(data)
            if fin:
                return b"".join(chunks).decode("utf-8", "replace")

    def _send_pong(self, payload: bytes) -> None:
        mask = secrets.token_bytes(4)
        n = len(payload)
        hdr = bytes([0x8A, 0x80 | n]) if n < 126 else (bytes([0x8A, 0x80 | 126]) + struct.pack("!H", n))
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(hdr + mask + masked)

    def close(self) -> None:
        try:
            self.sock.sendall(bytes([0x88, 0x80]) + secrets.token_bytes(4))
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


def _build_json1_replace_op(old_data: dict, new_doc: dict) -> list:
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
    tok_resp = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{page_uuid}/token?action=edit", hdrs)
    wiz_token = str(tok_resp.get("token") or "").strip()
    if not wiz_token:
        raise RuntimeError(f"获取协同文档编辑令牌失败（page={page_uuid}）")

    public_editor_base = f"{PUBLIC_BASE_URL}/wiki/api/wiki/editor/{TEAM_UUID}/{ref_uuid}"
    connect_editor_base = f"{_api_base()}/wiki/api/wiki/editor/{TEAM_UUID}/{ref_uuid}"
    b64_base = base64.b64encode(public_editor_base.encode("utf-8")).decode("ascii")

    auth_req = urllib.request.Request(
        connect_editor_base + "/auth",
        headers={"Host": ONES_HOST, "x-live-editor-token": wiz_token, "x-live-editor-base-url": b64_base},
    )
    with _NO_PROXY.open(auth_req, timeout=15) as r:
        if r.status != 200:
            raise RuntimeError(f"Wiz /auth 校验失败 HTTP {r.status}")

    ws_url = connect_editor_base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    ws = _SimpleWS(
        ws_url,
        extra_headers={"x-live-editor-token": wiz_token, "x-live-editor-base-url": b64_base},
        host_header=ONES_HOST,
    )
    try:
        init_msg = json.loads(ws.recv_text())
        if init_msg.get("a") != "init":
            raise RuntimeError(f"ShareDB 期望 init，收到: {init_msg}")
        ws.send_text(json.dumps({
            "a": "hs",
            "id": init_msg.get("id"),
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

        for _ in range(10):
            m = json.loads(ws.recv_text())
            if m.get("error"):
                raise RuntimeError(f"ShareDB 握手失败: {m['error']}")
            if m.get("a") == "hs":
                break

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
        if doc_type is None or not isinstance(old_data, dict):
            op_msg = {"a": "op", "c": TEAM_UUID, "d": ref_uuid, "v": ver, "seq": 1, "create": {"type": "ot-json1", "data": new_doc}}
        else:
            op = _build_json1_replace_op(old_data, new_doc)
            if not op:
                return ver
            op_msg = {"a": "op", "c": TEAM_UUID, "d": ref_uuid, "v": ver, "seq": 1, "op": op}
        ws.send_text(json.dumps(op_msg, ensure_ascii=False))

        for _ in range(15):
            m = json.loads(ws.recv_text())
            if m.get("error"):
                raise RuntimeError(f"ShareDB op 被拒: {m['error']}")
            if m.get("a") == "op" and m.get("d") == ref_uuid:
                return int(m.get("v", ver)) + 1
        raise RuntimeError("ShareDB op 未收到确认")
    finally:
        ws.close()


def backup_page(hdrs: dict[str, str], page_uuid: str) -> pathlib.Path:
    info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{page_uuid}", hdrs)
    content = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{page_uuid}/content", hdrs)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(TZ).strftime("%Y%m%d-%H%M%S")
    out = BACKUP_DIR / f"weekly-{page_uuid}-{ts}.json"
    out.write_text(json.dumps({"info": info, "content": content}, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _page_url(page_uuid: str) -> str:
    return f"{PUBLIC_BASE_URL}/wiki/#/team/{TEAM_UUID}/space/{SPACE_UUID}/page/{page_uuid}"


def _find_weekly_nodes(hdrs: dict[str, str], year: str, title: str) -> tuple[dict | None, dict | None, list[dict]]:
    tree = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/space/{SPACE_UUID}/pages", hdrs)
    pages = tree.get("pages") or []
    year_nodes = [p for p in pages if p.get("parent_uuid") == WEEKLY_ROOT_UUID and str(p.get("title") or "").strip() == year]
    year_node = year_nodes[0] if year_nodes else None
    siblings = [p for p in pages if year_node and p.get("parent_uuid") == year_node["uuid"]]
    target_node = next((p for p in siblings if str(p.get("title") or "").strip() == title), None)
    return year_node, target_node, siblings


# ---------- CLI 子命令 ----------

def cmd_resolve(args) -> int:
    wk = resolve_week(args.date or None)
    year = args.year or wk["year"]
    title = args.title or wk["title"]
    tok, uid, _ = load_personal_auth()
    hdrs = _headers(tok, uid)
    year_node, target_node, siblings = _find_weekly_nodes(hdrs, year, title)
    out = {
        **wk,
        "year": year,
        "title": title,
        "root_uuid": WEEKLY_ROOT_UUID,
        "year_uuid": year_node["uuid"] if year_node else "",
        "page_uuid": target_node["uuid"] if target_node else "",
        "exists": bool(target_node),
        "url": _page_url(target_node["uuid"]) if target_node else "",
        "existing_weeks": [{"title": p["title"], "uuid": p["uuid"]} for p in siblings],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_list(args) -> int:
    tok, uid, _ = load_personal_auth()
    hdrs = _headers(tok, uid)
    tree = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/space/{SPACE_UUID}/pages", hdrs)
    pages = tree.get("pages") or []
    years = [p for p in pages if p.get("parent_uuid") == WEEKLY_ROOT_UUID]
    if args.year:
        years = [p for p in years if str(p.get("title") or "").strip() == args.year]
    print(f"吴安 > 周报 ({WEEKLY_ROOT_UUID}):")
    for yn in years:
        print(f"  [{yn['title']}] uuid={yn['uuid']}")
        for wp in [p for p in pages if p.get("parent_uuid") == yn["uuid"]]:
            print(f"    - {wp['title']} | uuid={wp['uuid']} | url={_page_url(wp['uuid'])}")
    return 0


def cmd_read(args) -> int:
    tok, uid, _ = load_personal_auth()
    hdrs = _headers(tok, uid)
    if args.backup:
        bpath = backup_page(hdrs, args.page)
        print(f"Backed up to: {bpath}")
    info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{args.page}", hdrs)
    raw = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{args.page}/content", hdrs)
    doc = json.loads(raw["content"])
    print(f"Title: {info.get('title')} (uuid={args.page}, version={info.get('version')}, blocks={len(doc.get('blocks') or [])})")
    return 0


def cmd_render(args) -> int:
    wk = resolve_week(args.date or None)
    title = args.title or wk["title"]
    md = pathlib.Path(args.markdown).read_text(encoding="utf-8")
    doc = markdown_to_wiz_doc(md, title)
    if args.out_doc:
        pathlib.Path(args.out_doc).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Rendered '{title}': blocks={len(doc['blocks'])}")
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


def cmd_publish(args) -> int:
    wk = resolve_week(args.date or None)
    year = args.year or wk["year"]
    title = args.title or wk["title"]
    md = pathlib.Path(args.markdown).read_text(encoding="utf-8")

    tok, uid, name = load_personal_auth()
    hdrs = _headers(tok, uid)
    year_node, target_node, _ = _find_weekly_nodes(hdrs, year, title)
    target_uuid = args.page or (target_node["uuid"] if target_node else "")

    if target_uuid:
        bpath = backup_page(hdrs, target_uuid)
        print(f"[Backup] Existing page {target_uuid} saved to {bpath}")

    preview_doc = markdown_to_wiz_doc(md, title, user_id=uid, display_name=name)
    print(f"[Plan] Path: 系统平台组 > 个人成长 > 吴安 > 周报 > {year} > {title} (blocks={len(preview_doc['blocks'])})")

    if not args.apply:
        action = f"UPDATE existing page {target_uuid}" if target_uuid else f"CREATE new page under {year} ({year_node['uuid'] if year_node else 'new year folder'})"
        print(f"[DRY-RUN] {action}")
        print("[DRY-RUN] Re-run with --apply to write to ONES Wiki.")
        return 0

    # 确保年份目录存在（跨年自动新建）
    year_uuid = year_node["uuid"] if year_node else ""
    if not year_uuid:
        created_year = _http_json(
            "POST",
            f"/wiki/api/wiki/team/{TEAM_UUID}/online_pages/add",
            hdrs,
            body={"space_uuid": SPACE_UUID, "parent_uuid": WEEKLY_ROOT_UUID, "title": year},
        )
        yobj = created_year.get("page") or created_year
        year_uuid = str(yobj.get("uuid") or "").strip()
        if not year_uuid:
            raise RuntimeError(f"创建年份目录 {year} 失败：{json.dumps(created_year, ensure_ascii=False)[:300]}")
        _http_json("POST", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{year_uuid}/publish", hdrs, body={"title": year})
        print(f"[Created Year] {year} (uuid={year_uuid})")

    if not target_uuid:
        created = _http_json(
            "POST",
            f"/wiki/api/wiki/team/{TEAM_UUID}/online_pages/add",
            hdrs,
            body={"space_uuid": SPACE_UUID, "parent_uuid": year_uuid, "title": title},
        )
        page_obj = created.get("page") or created
        target_uuid = str(page_obj.get("uuid") or "").strip()
        if not target_uuid:
            raise RuntimeError(f"创建周报页面失败（缺少 uuid）：{json.dumps(created, ensure_ascii=False)[:300]}")
        info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{target_uuid}", hdrs)
        ref_uuid = str(info.get("ref_uuid") or page_obj.get("ref_uuid") or "").strip()
        if not ref_uuid:
            raise RuntimeError(f"新建页面 {target_uuid} 缺少 ref_uuid")
        doc = markdown_to_wiz_doc(md, title, user_id=uid, display_name=name, version=1)
        ws_ver = write_wiz_doc(target_uuid, ref_uuid, doc, hdrs, user_id=uid, display_name=name)
        _http_json("POST", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{target_uuid}/publish", hdrs, body={"title": title})
        action_verb = "CREATED"
    else:
        info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{target_uuid}", hdrs)
        ref_uuid = str(info.get("ref_uuid") or "").strip()
        if not ref_uuid:
            raise RuntimeError(f"目标页面 {target_uuid} 缺少 ref_uuid")
        doc = markdown_to_wiz_doc(md, title, user_id=uid, display_name=name, version=int(info.get("version") or 1) + 1)
        ws_ver = write_wiz_doc(target_uuid, ref_uuid, doc, hdrs, user_id=uid, display_name=name)
        if str(info.get("title") or "").strip() != title:
            _http_json("POST", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{target_uuid}/update_title", hdrs, body={"title": title})
        _http_json("POST", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{target_uuid}/publish", hdrs, body={"title": title})
        action_verb = "UPDATED"

    # 回读校验
    v_info = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/page/{target_uuid}", hdrs)
    v_raw = _http_json("GET", f"/wiki/api/wiki/team/{TEAM_UUID}/online_page/{target_uuid}/content", hdrs)
    v_doc = json.loads(v_raw["content"])
    v_blocks = v_doc.get("blocks") or []
    if len(v_blocks) < 3:
        raise RuntimeError(f"回读校验失败：正文块数异常（blocks={len(v_blocks)}）")
    url = _page_url(target_uuid)
    print(f"[{action_verb}] {year} > {title} (uuid={target_uuid}, sharedb_v={ws_ver}, version={v_info.get('version')}, blocks={len(v_blocks)})")
    print(f"[URL] {url}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Read, render, backup, and real-time upsert weekly reports in ONES Wiki.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_res = sub.add_parser("resolve", help="Resolve target year/week title and check if page exists")
    p_res.add_argument("--date", default="")
    p_res.add_argument("--year", default="")
    p_res.add_argument("--title", default="")

    p_ls = sub.add_parser("list", help="List weekly report pages under 吴安 > 周报")
    p_ls.add_argument("--year", default="")

    p_rd = sub.add_parser("read", help="Read and optionally backup a weekly report page")
    p_rd.add_argument("--page", required=True)
    p_rd.add_argument("--backup", action="store_true")

    p_ren = sub.add_parser("render", help="Render Markdown to ONES Wiz doc JSON")
    p_ren.add_argument("--markdown", required=True)
    p_ren.add_argument("--date", default="")
    p_ren.add_argument("--title", default="")
    p_ren.add_argument("--out-doc", default="")

    p_pub = sub.add_parser("publish", help="Dry-run or --apply upsert weekly report page in ONES Wiki")
    p_pub.add_argument("--markdown", required=True)
    p_pub.add_argument("--date", default="")
    p_pub.add_argument("--year", default="")
    p_pub.add_argument("--title", default="")
    p_pub.add_argument("--page", default="", help="Optional explicit page UUID")
    p_pub.add_argument("--apply", action="store_true", help="Actually write and publish to ONES Wiki")

    sub.add_parser("setup-auth", help="Interactively configure personal ONES auth in ~/.config/ones-wiki-okr/auth.json (0600)")

    args = ap.parse_args()
    return {
        "resolve": cmd_resolve,
        "list": cmd_list,
        "read": cmd_read,
        "render": cmd_render,
        "publish": cmd_publish,
        "setup-auth": cmd_setup_auth,
    }[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
