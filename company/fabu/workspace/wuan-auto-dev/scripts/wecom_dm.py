#!/usr/bin/env python3
"""独立个人企微智能机器人短连私信与 git 改动模块汇总（纯 stdlib，遵循 wecom-aibot-ws）。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Callable

DEFAULT_WECOM_WS_URL = "wss://openws.work.weixin.qq.com"
_MAX_MARKDOWN_BYTES = 3600
_PING_INTERVAL_S = 25.0


class WeComDmError(RuntimeError):
    """企微短连通信异常（消息中绝不携带 secret）。"""


def _redact(text: str, secret: str) -> str:
    s = str(text or "")
    if secret:
        s = s.replace(secret, "***")
    return s


def friendly_error(errcode: int | None, errmsg: str = "", userid: str = "") -> str:
    """将企微返回错误码转为可操作中文排障说明。"""
    if errcode == 846607:
        who = f"（目标：{userid}）" if userid else ""
        return (
            f"企微拦截（846607）：私聊尚未建立交互上下文或触发频控{who}。"
            "请先在企微给本机专属机器人私聊发任意一句消息激活，再重试。"
        )
    if errcode is not None:
        return f"企微返回错误 errcode={errcode}: {errmsg or '未知错误'}"
    return errmsg or "企微返回异常响应"


def truncate_utf8_bytes(text: str, max_bytes: int = _MAX_MARKDOWN_BYTES) -> str:
    raw = str(text or "").encode("utf-8")
    if len(raw) <= max_bytes:
        return str(text or "")
    suffix = "\n…(已截断)"
    budget = max(0, max_bytes - len(suffix.encode("utf-8")))
    cut = raw[:budget].decode("utf-8", errors="ignore").rstrip()
    return cut + suffix


class WeComWsClient:
    """最小纯 stdlib RFC6455 客户端（支持 Client Masking、FIN 分片拼装与 Ping/Pong）。"""

    def __init__(self, sock: socket.socket):
        self._sock = sock
        self._wlock = threading.Lock()
        self._closed = False
        self._rx_buf = bytearray()

    @classmethod
    def connect(cls, ws_url: str = DEFAULT_WECOM_WS_URL, *, timeout: float = 12.0) -> "WeComWsClient":
        parsed = urllib.parse.urlparse(ws_url)
        if parsed.scheme not in ("ws", "wss"):
            raise WeComDmError(f"不支持的 WebSocket 协议: {parsed.scheme}")
        host = parsed.hostname or ""
        if not host:
            raise WeComDmError("WebSocket 地址缺少主机名")
        port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        raw_sock = socket.create_connection((host, port), timeout=timeout)
        sock: socket.socket = raw_sock
        if parsed.scheme == "wss":
            ctx = ssl.create_default_context()
            sock = ctx.wrap_socket(raw_sock, server_hostname=host)
        sock.settimeout(timeout)

        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_hdr = host if parsed.port is None else f"{host}:{port}"
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host_hdr}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        ).encode("ascii")
        sock.sendall(req)

        hdr_buf = bytearray()
        while b"\r\n\r\n" not in hdr_buf:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise WeComDmError("WebSocket 握手失败：对端提前关闭连接")
            hdr_buf.extend(chunk)
            if len(hdr_buf) > 32768:
                sock.close()
                raise WeComDmError("WebSocket 握手响应头过长")

        sep = hdr_buf.index(b"\r\n\r\n")
        head_text = bytes(hdr_buf[:sep]).decode("iso-8859-1", errors="replace")
        rest = bytes(hdr_buf[sep + 4 :])
        lines = head_text.split("\r\n")
        if not lines or "101" not in lines[0]:
            sock.close()
            raise WeComDmError(f"WebSocket 握手被拒绝: {lines[0] if lines else '空响应'}")

        expected_accept = base64.b64encode(
            hashlib.sha1((ws_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        headers_map = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers_map[k.strip().lower()] = v.strip()
        if headers_map.get("sec-websocket-accept") != expected_accept:
            sock.close()
            raise WeComDmError("WebSocket Sec-WebSocket-Accept 校验失败")

        client = cls(sock)
        if rest:
            client._rx_buf.extend(rest)
        return client

    def _read_exact(self, n: int) -> bytes:
        while len(self._rx_buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._rx_buf)))
            if not chunk:
                raise EOFError("WebSocket 连接已断开")
            self._rx_buf.extend(chunk)
        out = bytes(self._rx_buf[:n])
        del self._rx_buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask_key = os.urandom(4)
        header = bytearray([0x80 | (opcode & 0x0F)])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
        with self._wlock:
            if self._closed:
                raise WeComDmError("WebSocket 已关闭")
            self._sock.sendall(bytes(header) + masked)

    def send_json(self, obj: dict[str, Any]) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_frame(0x1, raw)

    def recv_json(self, *, timeout: float = 10.0) -> dict[str, Any] | None:
        """读取下一条 JSON 消息；严格按 FIN 位拼装分片帧，遇到 Ping 自动回 Pong。"""
        self._sock.settimeout(timeout)
        frag_buf = bytearray()
        frag_opcode = 0
        while True:
            try:
                b1, b2 = self._read_exact(2)
            except EOFError:
                return None
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", self._read_exact(2))
            elif length == 127:
                (length,) = struct.unpack("!Q", self._read_exact(8))
            mask_key = self._read_exact(4) if masked else b""
            payload = self._read_exact(length) if length else b""
            if masked:
                payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))

            if opcode == 0x8:
                return None
            if opcode == 0x9:
                self._send_frame(0xA, payload[:125])
                continue
            if opcode == 0xA:
                continue
            if opcode in (0x1, 0x2):
                if not fin:
                    frag_buf = bytearray(payload)
                    frag_opcode = opcode
                    continue
                frag_buf.clear()
                frag_opcode = 0
                raw_bytes = payload
            elif opcode == 0x0:
                if not frag_opcode:
                    continue
                frag_buf.extend(payload)
                if not fin:
                    continue
                raw_bytes = bytes(frag_buf)
                frag_buf.clear()
                frag_opcode = 0
            else:
                continue

            try:
                data = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                continue
            if isinstance(data, dict):
                return data

    def close(self) -> None:
        with self._wlock:
            if self._closed:
                return
            try:
                mask_key = os.urandom(4)
                self._sock.sendall(bytes([0x88, 0x80]) + mask_key)
            except OSError:
                pass
            self._closed = True
            try:
                self._sock.close()
            except OSError:
                pass


def _next_req_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _wait_reply(
    client: WeComWsClient,
    req_id: str,
    *,
    timeout: float,
    secret: str,
    userid: str = "",
) -> tuple[bool, dict[str, Any]]:
    deadline = time.monotonic() + timeout
    while True:
        rem = deadline - time.monotonic()
        if rem <= 0:
            return False, {"error": f"等待企微回包超时 ({req_id})"}
        try:
            msg = client.recv_json(timeout=rem)
        except TimeoutError:
            return False, {"error": f"等待企微回包超时 ({req_id})"}
        except OSError as exc:
            return False, {"error": _redact(f"读取企微回包失败: {exc}", secret)}
        if msg is None:
            return False, {"error": "企微 WebSocket 对端已关闭连接"}
        hdr = msg.get("headers") if isinstance(msg.get("headers"), dict) else {}
        if str(hdr.get("req_id") or "") != req_id:
            continue
        code = msg.get("errcode")
        errmsg = _redact(str(msg.get("errmsg") or ""), secret)
        if code in (None, 0):
            return True, {"errcode": 0, "errmsg": errmsg or "ok"}
        return False, {"errcode": int(code), "error": friendly_error(int(code), errmsg, userid)}


def send_dm_markdown(
    bot_id: str,
    bot_secret: str,
    userid: str,
    content: str,
    *,
    ws_url: str = DEFAULT_WECOM_WS_URL,
    timeout: float = 15.0,
    client_factory: Callable[[str, float], WeComWsClient] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """短连订阅独立 Bot 并发送一条私聊 Markdown 通知（chat_type=1）。"""
    bid = str(bot_id or "").strip()
    sec = str(bot_secret or "").strip()
    uid = str(userid or "").strip()
    if not bid or not sec:
        return False, {"error": "未配置 wecom_bot_id 或 wecom_bot_secret（请在 ~/.config/wuan-auto-dev/config.json 填入）"}
    if not uid:
        return False, {"error": "未配置 wecom_dm_userid（请先私聊机器人后运行 listen-dm 自动绑定，或在 config.json 填入）"}

    text = truncate_utf8_bytes(content, _MAX_MARKDOWN_BYTES)
    factory = client_factory or (lambda u, t: WeComWsClient.connect(u, timeout=t))
    client: WeComWsClient | None = None
    try:
        client = factory(ws_url, timeout)
        sub_id = _next_req_id("sub")
        client.send_json({
            "cmd": "aibot_subscribe",
            "headers": {"req_id": sub_id},
            "body": {"bot_id": bid, "secret": sec},
        })
        ok_sub, sub_res = _wait_reply(client, sub_id, timeout=timeout, secret=sec)
        if not ok_sub:
            return False, sub_res

        msg_id = _next_req_id("dm")
        client.send_json({
            "cmd": "aibot_send_msg",
            "headers": {"req_id": msg_id},
            "body": {
                "chatid": uid,
                "chat_type": 1,
                "msgtype": "markdown",
                "markdown": {"content": text},
            },
        })
        return _wait_reply(client, msg_id, timeout=timeout, secret=sec, userid=uid)
    except Exception as exc:  # noqa: BLE001
        return False, {"error": _redact(f"发送企微私信失败: {exc}", sec)}
    finally:
        if client is not None:
            client.close()


def capture_dm_userid(
    bot_id: str,
    bot_secret: str,
    *,
    ws_url: str = DEFAULT_WECOM_WS_URL,
    timeout: float = 120.0,
    client_factory: Callable[[str, float], WeComWsClient] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """建连并等待首条私聊消息，捕获发送方 userid 并发回绑定确认。"""
    bid = str(bot_id or "").strip()
    sec = str(bot_secret or "").strip()
    if not bid or not sec:
        return False, {"error": "未配置 wecom_bot_id 或 wecom_bot_secret（请在 ~/.config/wuan-auto-dev/config.json 填入）"}

    factory = client_factory or (lambda u, t: WeComWsClient.connect(u, timeout=min(15.0, t)))
    client: WeComWsClient | None = None
    try:
        client = factory(ws_url, timeout)
        sub_id = _next_req_id("sub")
        client.send_json({
            "cmd": "aibot_subscribe",
            "headers": {"req_id": sub_id},
            "body": {"bot_id": bid, "secret": sec},
        })
        ok_sub, sub_res = _wait_reply(client, sub_id, timeout=min(15.0, timeout), secret=sec)
        if not ok_sub:
            return False, sub_res
        print("已连上企微长连接，等待私聊消息中...", file=sys.stderr, flush=True)

        deadline = time.monotonic() + float(timeout)
        last_ping = time.monotonic()
        while True:
            now = time.monotonic()
            if now >= deadline:
                return False, {"error": f"在 {int(timeout)} 秒内未收到私聊消息（请在企微给机器人发任意一句消息）"}
            if now - last_ping >= _PING_INTERVAL_S:
                client.send_json({"cmd": "ping", "headers": {"req_id": _next_req_id("ping")}, "body": {}})
                last_ping = now

            step_to = max(0.5, min(5.0, deadline - now))
            try:
                msg = client.recv_json(timeout=step_to)
            except TimeoutError:
                continue
            if msg is None:
                return False, {"error": "企微 WebSocket 连接已关闭"}

            cmd_name = str(msg.get("cmd") or "")
            if cmd_name not in ("aibot_msg_callback", "aibot_event_callback"):
                continue
            body = msg.get("body") if isinstance(msg.get("body"), dict) else {}
            if str(body.get("chattype") or "").lower() == "group":
                continue
            sender = body.get("from") if isinstance(body.get("from"), dict) else {}
            uid = str(sender.get("userid") or body.get("userid") or "").strip()
            if not uid:
                continue

            req_hdr = msg.get("headers") if isinstance(msg.get("headers"), dict) else {}
            in_req_id = str(req_hdr.get("req_id") or "")
            if in_req_id and cmd_name == "aibot_msg_callback":
                try:
                    client.send_json({
                        "cmd": "aibot_respond_msg",
                        "headers": {"req_id": in_req_id},
                        "body": {
                            "msgtype": "stream",
                            "stream": {
                                "id": f"bind-{uuid.uuid4().hex[:8]}",
                                "finish": True,
                                "content": f"已绑定 wuan-auto-dev 本机通知账号（`{uid}`）。",
                            },
                        },
                    })
                except OSError:
                    pass
            return True, {"userid": uid}
    except Exception as exc:  # noqa: BLE001
        return False, {"error": _redact(f"监听企微私聊失败: {exc}", sec)}
    finally:
        if client is not None:
            client.close()


def _classify_module(rel_path: str) -> str:
    parts = [p for p in str(rel_path or "").strip("/").split("/") if p]
    if len(parts) <= 1:
        return "root"
    if parts[0] == "docs" and len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    if parts[0].startswith(".") and len(parts) >= 3:
        return f"{parts[0]}/{parts[1]}/{parts[2]}"
    return parts[0]


def _git_repo_name(repo_path: str | Path) -> str:
    p = str(repo_path)
    proc = subprocess.run(
        ["git", "-C", p, "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        common = Path(proc.stdout.strip())
        if not common.is_absolute():
            common = (Path(p) / common).resolve()
        else:
            common = common.resolve()
        if common.name == ".git" and common.parent.name:
            return common.parent.name
    return Path(os.path.realpath(p)).name


def parse_repo_spec(spec: str, *, default_rev: str = "auto") -> tuple[str, str]:
    """解析 `<repo_path>` 或 `<repo_path>@<rev_or_range>`（目录本身存在时不拆分 `@`）。"""
    raw = str(spec or "").strip()
    if Path(raw).exists() or "@" not in raw:
        return raw, default_rev
    left, right = raw.rsplit("@", 1)
    if left and right and Path(left).exists():
        return left, right
    return raw, default_rev


def summarize_git_modules(repo_path: str | Path, sha: str = "HEAD") -> dict[str, Any]:
    """统计指定提交改动的服务/模块及文件数，并返回短 SHA 与标题。"""
    p = str(repo_path)
    meta = subprocess.run(
        ["git", "-C", p, "show", "-s", "--format=%h%n%s", sha],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if meta.returncode != 0:
        raise WeComDmError(f"读取提交信息失败: {(meta.stderr or meta.stdout).strip()}")
    meta_lines = meta.stdout.splitlines()
    short_sha = meta_lines[0].strip() if meta_lines else sha[:8]
    subject = meta_lines[1].strip() if len(meta_lines) > 1 else ""

    files_proc = subprocess.run(
        ["git", "-C", p, "show", "--name-only", "--pretty=", sha],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if files_proc.returncode != 0:
        raise WeComDmError(f"读取提交改动文件失败: {(files_proc.stderr or files_proc.stdout).strip()}")
    files = [line.strip() for line in files_proc.stdout.splitlines() if line.strip()]
    counts: Counter[str] = Counter(_classify_module(f) for f in files)
    modules = [{"name": k, "files": v} for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {
        "repo_name": _git_repo_name(p),
        "sha": short_sha,
        "subject": subject,
        "total_files": len(files),
        "modules": modules,
    }


def _classify_sql_kind(rel_path: str) -> str:
    norm = str(rel_path or "").replace("\\", "/")
    if "/db/migration/" in norm or norm.startswith("db/migration/"):
        return "Flyway"
    if "/db/upgrade/" in norm or norm.startswith("scripts/db/upgrade/"):
        return "增量升级"
    if "/db/init/" in norm or norm.startswith("scripts/db/init/"):
        return "初始化脚本"
    return "SQL"


_SQL_OP_PATTERNS = (
    (re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([`\w.\"]+)", re.I), "CREATE TABLE"),
    (re.compile(r"\bALTER\s+TABLE\s+([`\w.\"]+)", re.I), "ALTER TABLE"),
    (re.compile(r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?([`\w.\"]+)", re.I), "CREATE INDEX"),
    (re.compile(r"\bINSERT\s+(?:IGNORE\s+)?INTO\s+([`\w.\"]+)", re.I), "INSERT INTO"),
    (re.compile(r"\bMERGE\s+INTO\s+([`\w.\"]+)", re.I), "MERGE INTO"),
    (re.compile(r"\bUPDATE\s+([`\w.\"]+)", re.I), "UPDATE"),
    (re.compile(r"\bDELETE\s+FROM\s+([`\w.\"]+)", re.I), "DELETE FROM"),
    (re.compile(r"\bDROP\s+(?:TABLE|COLUMN|INDEX)\s+(?:IF\s+EXISTS\s+)?([`\w.\"]+)", re.I), "DROP"),
)


def _summarize_sql_text(sql_text: str) -> str:
    ops: list[str] = []
    seen: set[str] = set()
    for pat, label in _SQL_OP_PATTERNS:
        for m in pat.finditer(sql_text or ""):
            item = f"{label} {m.group(1).strip('`\"')}"
            if item not in seen:
                seen.add(item)
                ops.append(item)
            if len(ops) >= 3:
                return "、".join(ops)
    if ops:
        return "、".join(ops)
    non_empty = [ln for ln in (sql_text or "").splitlines() if ln.strip() and not ln.strip().startswith("--")]
    return f"{len(non_empty)} 行 SQL" if non_empty else "仅注释/空脚本"


def _resolve_sql_commit_range(repo_path: str, rev: str, issue_key: str) -> tuple[str, list[str]]:
    """返回 `(diff_range, commit_shas)`；`diff_range` 非空时直接 `git diff --name-status` 。"""
    if ".." in rev:
        return rev, []
    is_remote_ref = rev.startswith("origin/") or rev.startswith("refs/")
    if rev and rev != "auto" and not is_remote_ref:
        return "", [rev]

    search_ref = rev if is_remote_ref else "HEAD"
    if issue_key:
        log_proc = subprocess.run(
            ["git", "-C", repo_path, "log", "-n", "40", search_ref, "--fixed-strings", f"--grep={issue_key}", "--format=%H"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if log_proc.returncode == 0:
            shas = [ln.strip() for ln in log_proc.stdout.splitlines() if ln.strip()]
            if shas:
                return "", list(reversed(shas))

    if is_remote_ref:
        return "", [rev]

    br_proc = subprocess.run(
        ["git", "-C", repo_path, "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    branch = br_proc.stdout.strip() if br_proc.returncode == 0 else ""
    if branch and branch not in ("HEAD", "master", "test", "release"):
        for base in ("origin/master", "origin/test", "origin/release", "master", "test"):
            mb = subprocess.run(
                ["git", "-C", repo_path, "merge-base", base, "HEAD"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if mb.returncode == 0 and mb.stdout.strip():
                return f"{mb.stdout.strip()}..HEAD", []
    return "", ["HEAD"]


def _read_sql_snippet_for_commit(repo_path: str, ref: str, rel_path: str, status: str) -> str:
    if status.startswith("D"):
        return "删除脚本"
    if status.startswith("A"):
        show = subprocess.run(
            ["git", "-C", repo_path, "show", f"{ref}:{rel_path}"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return _summarize_sql_text(show.stdout if show.returncode == 0 else "")
    diff = subprocess.run(
        ["git", "-C", repo_path, "diff", f"{ref}^..{ref}", "--unified=0", "--", rel_path],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if diff.returncode == 0 and diff.stdout:
        added = "\n".join(
            ln[1:] for ln in diff.stdout.splitlines() if ln.startswith("+") and not ln.startswith("+++")
        )
        if added.strip():
            return _summarize_sql_text(added)
    show = subprocess.run(
        ["git", "-C", repo_path, "show", f"{ref}:{rel_path}"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    return _summarize_sql_text(show.stdout if show.returncode == 0 else "")


def summarize_sql_changes(repo_path: str | Path, rev: str = "auto", *, issue_key: str = "") -> list[dict[str, Any]]:
    """扫描指定仓库提交/区间中的 `.sql` 文件变更，提取类型与 DDL/DML 摘要。"""
    p = str(repo_path)
    repo_name = _git_repo_name(p)
    diff_range, shas = _resolve_sql_commit_range(p, rev, issue_key)
    changes: dict[str, dict[str, Any]] = {}

    if diff_range:
        proc = subprocess.run(
            ["git", "-C", p, "diff", "--name-status", diff_range, "--", "*.sql"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            raise WeComDmError(f"读取 SQL 变更失败: {(proc.stderr or proc.stdout).strip()}")
        target_ref = diff_range.split("..")[-1] or "HEAD"
        for line in proc.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            status, rel_path = parts[0].strip(), parts[-1].strip()
            snippet = _read_sql_snippet_for_commit(p, target_ref, rel_path, status)
            changes[rel_path] = {
                "repo_name": repo_name,
                "path": rel_path,
                "status": status[:1],
                "kind": _classify_sql_kind(rel_path),
                "summary": snippet,
            }
    else:
        for sha in shas:
            proc = subprocess.run(
                ["git", "-C", p, "show", "--name-status", "--pretty=", sha, "--", "*.sql"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode != 0:
                raise WeComDmError(f"读取提交 SQL 变更失败: {(proc.stderr or proc.stdout).strip()}")
            for line in proc.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) < 2:
                    continue
                status, rel_path = parts[0].strip(), parts[-1].strip()
                snippet = _read_sql_snippet_for_commit(p, sha, rel_path, status)
                changes[rel_path] = {
                    "repo_name": repo_name,
                    "path": rel_path,
                    "status": status[:1],
                    "kind": _classify_sql_kind(rel_path),
                    "summary": snippet,
                }
    return [changes[k] for k in sorted(changes)]


def _read_simple_frontmatter(issue_md: Path) -> dict[str, str]:
    if not issue_md.is_file():
        return {}
    lines = issue_md.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out: dict[str, str] = {}
    for ln in lines[1:]:
        if ln.strip() == "---":
            break
        if ":" not in ln or ln.startswith((" ", "\t")):
            continue
        k, v = ln.split(":", 1)
        out[k.strip()] = v.strip().strip("'\"")
    return out


def resolve_issue_dir(fms_repo: str | Path, issue_key: str) -> Path | None:
    """按工单编号从 `fms-server` 主仓定位 `issues/fms/<slug>` 目录。"""
    m = re.search(r"(\d+)$", str(issue_key or "").strip())
    if not m:
        return None
    slug = m.group(1)
    base = Path(fms_repo)
    candidates = [base / "issues" / "fms" / slug]
    common = subprocess.run(
        ["git", "-C", str(base), "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if common.returncode == 0 and common.stdout.strip():
        cp = Path(common.stdout.strip())
        if not cp.is_absolute():
            cp = (base / cp).resolve()
        if cp.name == ".git":
            candidates.append(cp.parent / "issues" / "fms" / slug)
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def _discover_platform_urls(claude_json_path: Path | None = None) -> dict[str, str]:
    p = claude_json_path or (Path.home() / ".claude.json")
    found: dict[str, str] = {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return found

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            ms = node.get("mcpServers")
            if isinstance(ms, dict):
                for k, v in ms.items():
                    if str(k).startswith("fms-platform") and isinstance(v, dict) and v.get("url"):
                        u = str(v["url"]).strip().rstrip("/")
                        for suf in ("/api/v1/mcp", "/mcp"):
                            if u.endswith(suf):
                                u = u[: -len(suf)].rstrip("/")
                        found[str(k)] = u
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(data)
    return found


def resolve_e2e_base_url(env_str: str = "", *, base_override: str = "", claude_json_path: Path | None = None) -> tuple[str, str]:
    """将 `sit4@fms-platform-13` 解析为 `(平台缩写, E2E 基址 URL)`。"""
    if base_override:
        u = str(base_override).strip().rstrip("/")
        m = re.search(r"\.(\d+)(?::\d+)?$", urllib.parse.urlparse(u).netloc)
        return (m.group(1) if m else "e2e"), u
    plat_name = env_str.split("@", 1)[1].strip() if "@" in str(env_str) else str(env_str).strip()
    if plat_name:
        discovered = _discover_platform_urls(claude_json_path)
        if plat_name in discovered:
            m = re.search(r"(\d+)$", plat_name)
            return (m.group(1) if m else plat_name), discovered[plat_name]
        m = re.search(r"fms-platform-(\d+)$", plat_name) or re.fullmatch(r"(\d+)", plat_name)
        if m:
            num = m.group(1)
            return num, f"http://192.168.50.{num}:8100"
    return "", ""


def _normalize_verdict(raw: str) -> str:
    low = str(raw or "").strip().lower()
    if low in ("passed", "green", "pass"):
        return "PASS"
    if low in ("failed", "red", "fail"):
        return "FAIL"
    return raw.strip().upper() if raw else "-"


def format_e2e_run(
    run_id: int | str,
    *,
    env: str = "",
    case_id: str = "",
    verdict: str = "",
    base_url: str = "",
    claude_json_path: Path | None = None,
) -> dict[str, Any]:
    plat, resolved_base = resolve_e2e_base_url(env, base_override=base_url, claude_json_path=claude_json_path)
    rid = str(run_id).strip()
    url = f"{resolved_base}/runs/{rid}" if resolved_base and rid else ""
    label = f"run {rid}@{plat}" if plat else f"run {rid}"
    return {
        "run_id": rid,
        "env": env,
        "case_id": case_id or label,
        "verdict": _normalize_verdict(verdict),
        "plat": plat,
        "label": label,
        "url": url,
    }


def parse_e2e_run_arg(spec: str, *, default_env: str = "", base_url: str = "") -> dict[str, Any]:
    """解析 `--e2e-run <id>[@<plat>][:<case_id>][:<verdict>]` 。"""
    parts = str(spec or "").split(":")
    head = parts[0].strip()
    case_id = parts[1].strip() if len(parts) > 1 else ""
    verdict = parts[2].strip() if len(parts) > 2 else "PASS"
    env = default_env
    rid = head
    if "@" in head:
        rid, plat = head.split("@", 1)
        env = plat if plat.startswith("fms-platform-") else f"fms-platform-{plat}"
    return format_e2e_run(rid, env=env, case_id=case_id, verdict=verdict, base_url=base_url)


def collect_e2e_runs(
    issue_dir: str | Path,
    *,
    base_url: str = "",
    claude_json_path: Path | None = None,
) -> tuple[str, list[dict[str, Any]], str]:
    """从工单目录读取 `verify-ledger.jsonl` / `testplan.json` / `run_*_report.json` / `issue.md` 生成 E2E 链接列表。"""
    idir = Path(issue_dir)
    fm = _read_simple_frontmatter(idir / "issue.md")
    default_env = fm.get("env", "")
    title = fm.get("title", "")

    planned_order: list[str] = []
    tp_path = idir / "notes" / "testplan.json"
    if tp_path.is_file():
        try:
            tp = json.loads(tp_path.read_text(encoding="utf-8"))
            planned_order = [str(c.get("id") or "") for c in (tp.get("cases") or []) if c.get("id")]
        except (OSError, ValueError):
            pass

    latest_by_slot: dict[str, dict[str, Any]] = {}
    ledger_path = idir / ".console" / "verify-ledger.jsonl"
    if ledger_path.is_file():
        for raw in ledger_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            slot = str(rec.get("slot") or "").strip()
            if slot:
                latest_by_slot[slot] = rec

    ordered_slots = [s for s in planned_order if s in latest_by_slot] + [
        s for s in latest_by_slot if s not in planned_order
    ]
    runs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    e2e_env = default_env

    for slot in ordered_slots:
        rec = latest_by_slot[slot]
        rid = str(rec.get("run_id") or "").strip()
        if not rid:
            continue
        rec_env = str(rec.get("env") or default_env).strip()
        if rec_env and not e2e_env:
            e2e_env = rec_env
        seen_ids.add(rid)
        runs.append(
            format_e2e_run(
                rid,
                env=rec_env,
                case_id=slot,
                verdict=str(rec.get("verdict") or ""),
                base_url=base_url,
                claude_json_path=claude_json_path,
            )
        )

    raw_runs = [x.strip() for x in (fm.get("runs") or "").split(",") if x.strip()]
    for rid in raw_runs:
        if rid in seen_ids:
            continue
        rep_path = idir / "notes" / f"run_{rid}_report.json"
        case_id = ""
        verdict = ""
        if rep_path.is_file():
            try:
                rep = json.loads(rep_path.read_text(encoding="utf-8"))
                case_id = str(rep.get("caseId") or "").strip()
                verdict = str(rep.get("class") or "").strip()
            except (OSError, ValueError):
                pass
        seen_ids.add(rid)
        runs.append(
            format_e2e_run(
                rid,
                env=default_env,
                case_id=case_id,
                verdict=verdict,
                base_url=base_url,
                claude_json_path=claude_json_path,
            )
        )

    return e2e_env, runs, title


def build_delivery_markdown(
    issue_key: str,
    *,
    title: str = "",
    branch: str = "",
    summary: str = "",
    summary_items: list[str] | None = None,
    ones_status: str = "已提测",
    e2e_env: str = "",
    e2e_runs: list[dict[str, Any]] | None = None,
    e2e_note: str = "",
    sql_changes: list[dict[str, Any]] | None = None,
    sql_notes: list[str] | None = None,
) -> str:
    """生成提测完成后的企微私信 Markdown（交付列表 + E2E 链接 + SQL 变更）。"""
    lines = [f"**【wuan-auto-dev {ones_status}】{issue_key}**"]
    if title:
        lines.append(f"> {title}")
    lines.append(f"- **ONES 状态**：{ones_status}（http://ones.fabu.ai/project/#/team/XFjaUSGp/issue/{issue_key}）")

    items = [str(it).strip() for it in (summary_items or []) if str(it).strip()]
    if summary:
        for ln in str(summary).splitlines():
            clean = ln.strip().lstrip("-*• ").strip()
            if clean:
                items.append(clean)
    if not items and branch:
        items.append(f"目标分支：`{branch}`")
    if items:
        lines.append("- **交付清单**：")
        for it in items:
            lines.append(f"  - {it}")

    runs_list = list(e2e_runs or [])
    if runs_list:
        env_hdr = f"（`{e2e_env}`）" if e2e_env else ""
        lines.append(f"- **E2E 测试**{env_hdr}：")
        for r in runs_list:
            cid = r.get("case_id") or r.get("label") or "-"
            verdict = r.get("verdict") or "-"
            label = r.get("label") or f"run {r.get('run_id', '-')}"
            url = r.get("url") or ""
            link = f"[{label}]({url})" if url else f"`{label}`"
            lines.append(f"  - `{cid}`：{verdict}（{link}）")
    elif e2e_note:
        lines.append(f"- **E2E 测试**：{e2e_note}")

    sql_items: list[str] = []
    for sc in sql_changes or []:
        repo = sc.get("repo_name") or "repo"
        kind = sc.get("kind") or "SQL"
        path = sc.get("path") or ""
        op = sc.get("summary") or ""
        detail = f"（{op}）" if op else ""
        sql_items.append(f"`{repo}` [`{kind}`] `{path}`{detail}")
    for note in sql_notes or []:
        if str(note).strip():
            sql_items.append(str(note).strip())
    if sql_items:
        lines.append("- **SQL 变更**：")
        for si in sql_items:
            lines.append(f"  - {si}")
    else:
        lines.append("- **SQL 变更**：无")

    return truncate_utf8_bytes("\n".join(lines), _MAX_MARKDOWN_BYTES)
