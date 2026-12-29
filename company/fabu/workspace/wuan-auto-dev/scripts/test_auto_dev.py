#!/usr/bin/env python3
"""wuan-auto-dev 离线单元测试（纯 stdlib，零网络依赖）。"""
from __future__ import annotations

import json
import os
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import auto_dev as AD  # noqa: E402
import wecom_dm as WD  # noqa: E402


class WuanAutoDevTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_278470_real_comment_classifies_ready_dev(self):
        # 复刻截图 CPYF10-278470 评论原文
        discussions = [{
            "ts": 1766300000,
            "author": "PSA 诊断平台",
            "text": (
                "双20尺第一箱装完换第二箱时，FMS 给第二箱登记的选缓冲区定时任务 (bufferTask)，"
                "被第一箱旧选位任务收尾清理按同一个车号键误删，去缓冲区任务 (MOVE_BUFFER) 建不起来。\n"
                "归属：云端 fms-jobflow/fms-core 并发缺陷；12-16 17:51 现场日志完整实录该时序，"
                "12-21 14:43 报障为同一机制复发（当日云端日志未附、现场镜像相同），TOS 派工、选位、锁位各步均正常。"
                "下一步：修选位任务收尾清理（删除前核对本轮身份），随下版发布。"
            ),
        }]
        res = AD.classify_ticket({"key": "CPYF10-278470"}, discussions=discussions)
        self.assertEqual(res["route"], "READY_DEV")
        self.assertEqual(res["source"], "ones-comment")
        self.assertEqual(res["repos"], ["fms-server"])

    def test_pipeline_conclusion_routes_precedence(self):
        ps_ready = {
            "state": "answered",
            "conclusion": {
                "what": {"summary_zh": "fms-display 前端未刷新状态", "category": "代码缺陷"},
                "fix": {"repos": ["fms-display"]},
                "gaps": [],
            },
        }
        r1 = AD.classify_ticket({"key": "CPYF10-1"}, pipeline_summary=ps_ready)
        self.assertEqual(r1["route"], "READY_DEV")
        self.assertEqual(r1["source"], "psa-pipeline")
        self.assertEqual(r1["repos"], ["fms-display"])

        ps_gap = {
            "state": "needs_evidence",
            "conclusion": {
                "what": {"summary_zh": "缺少日志", "category": "待明确"},
                "fix": {"repos": []},
                "gaps": [{"blocks": "root_cause", "need": "请客户导出 LIVE jobflow 日志"}],
            },
        }
        r2 = AD.classify_ticket({"key": "CPYF10-2"}, pipeline_summary=ps_gap)
        self.assertEqual(r2["route"], "SKIP_NEEDS_EVIDENCE")

        ps_ok = {
            "state": "answered",
            "conclusion": {
                "what": {"summary_zh": "TOS 报文缺失配置，云控无需改代码", "category": "操作问题"},
                "fix": {"repos": []},
                "gaps": [],
            },
        }
        r3 = AD.classify_ticket({"key": "CPYF10-3"}, pipeline_summary=ps_ok)
        self.assertEqual(r3["route"], "SKIP_NON_CLOUD")

        r4 = AD.classify_ticket({"key": "CPYF10-4"}, discussions=[{"text": "收到，我来看一下"}])
        self.assertEqual(r4["route"], "NEED_DIAG")

    def test_ledger_persistence_and_circuit_breaker(self):
        lp = self.dir / "ledger.json"
        AD.save_ledger({"CPYF10-10": {"status": "BUILD_FAILED", "fail_count": 2, "note": "镜像推失败"}}, lp)
        AD.save_ledger({**AD.load_ledger(lp), "CPYF10-11": {"status": "DELIVERED", "fail_count": 0}}, lp)

        r_open = AD.classify_ticket({"key": "CPYF10-10"}, ledger_entry=AD.load_ledger(lp)["CPYF10-10"])
        self.assertEqual(r_open["route"], "SKIP_CIRCUIT_OPEN")

        r_done = AD.classify_ticket({"key": "CPYF10-11"}, ledger_entry=AD.load_ledger(lp)["CPYF10-11"])
        self.assertEqual(r_done["route"], "SKIP_DONE")

        # 同优先级下 READY_DEV 必须优先于 NEED_DIAG 被选中
        ordered, sel = AD.select_actionable([
            {"key": "CPYF10-278598", "number": 278598, "priority": "2", "route": "NEED_DIAG"},
            {"key": "CPYF10-278517", "number": 278517, "priority": "2", "route": "READY_DEV"},
            {"key": "CPYF10-278470", "number": 278470, "priority": "2", "route": "READY_DEV"},
        ], limit=2)
        self.assertEqual(sel, ["CPYF10-278517", "CPYF10-278470"])
        self.assertEqual([x["key"] for x in ordered], ["CPYF10-278517", "CPYF10-278470", "CPYF10-278598"])

    def test_preflight_fail_fast_on_unreachable_vpn(self):
        ok, items = AD.run_preflight(
            probe_http_fn=lambda url, **_kw: (False, "URLError: Connection refused") if "ones" in url else (True, "HTTP 200"),
            probe_ssh_fn=lambda _h, **_kw: (True, "SSH OK"),
        )
        self.assertFalse(ok)
        failed = [it["name"] for it in items if not it["ok"]]
        self.assertIn("ones", failed)

    def test_wait_gitlab_ci_success_and_failure(self):
        orig_http = AD._http_json
        seq = iter([
            (200, [{"id": 101, "status": "running", "sha": "abc", "web_url": "http://git/p/101"}]),
            (200, [{"id": 101, "status": "success", "sha": "abc", "web_url": "http://git/p/101"}]),
        ])
        AD._http_json = lambda *_a, **_kw: next(seq)
        try:
            ok, info = AD.wait_gitlab_ci(
                gitlab_url="http://git.fabu.ai",
                token="fake-token",
                project_slug="psa/ahtfms/fms-server",
                branch="test",
                sha="abc",
                timeout_s=30,
                interval_s=0.1,
                sleep_fn=lambda _s: None,
            )
            self.assertTrue(ok)
            self.assertEqual(info["status"], "success")
            self.assertEqual(info["pipeline_id"], 101)
        finally:
            AD._http_json = orig_http

    def test_init_config_creates_0600_and_never_overwrites(self):
        cfg_path = self.dir / "nested" / "config.json"
        p1, created1 = AD.init_config_file(cfg_path)
        self.assertTrue(created1)
        self.assertEqual(p1, cfg_path)
        self.assertEqual(stat.S_IMODE(cfg_path.stat().st_mode), 0o600)
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        for key in ("actor", "wecom_bot_id", "wecom_bot_secret", "wecom_dm_userid"):
            self.assertIn(key, data)

        # 写入已有内容后再次调用 init_config_file 绝不覆盖
        cfg_path.write_text(json.dumps({"wecom_bot_id": "keep-me"}), encoding="utf-8")
        p2, created2 = AD.init_config_file(cfg_path)
        self.assertFalse(created2)
        self.assertEqual(p2, cfg_path)
        self.assertEqual(json.loads(cfg_path.read_text(encoding="utf-8"))["wecom_bot_id"], "keep-me")

        # save_config_keys 原子补充字段且保持 0600 权限、不丢失已有字段
        AD.save_config_keys({"wecom_dm_userid": "WuAn"}, cfg_path)
        updated = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(updated["wecom_bot_id"], "keep-me")
        self.assertEqual(updated["wecom_dm_userid"], "WuAn")
        self.assertEqual(stat.S_IMODE(cfg_path.stat().st_mode), 0o600)

    def test_load_config_and_env_precedence_and_headers(self):
        cfg_path = self.dir / "config.json"
        cfg_path.write_text(
            json.dumps({
                "actor": "wuan",
                "psa_pipeline_url": "http://pipeline.local:30841",
                "psa_service_token": "cfg-tok",
                "psa_session_cookie": "raw-cookie-val",
                "gitlab_token": "cfg-gl",
            }),
            encoding="utf-8",
        )
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in (
                "PSA_PIPELINE_URL",
                "PSA_SERVICE_TOKEN",
                "PSA_PIPELINE_TOKEN",
                "PSA_SESSION_COOKIE",
                "GITLAB_URL",
                "GITLAB_TOKEN",
                "WUAN_AUTO_DEV_ACTOR",
            )
        }
        with mock.patch.dict(os.environ, clean_env, clear=True):
            cfg = AD.load_config(cfg_path)
            self.assertEqual(cfg["psa_service_token"], "cfg-tok")
            hdrs_tok = AD._pipeline_headers(config=cfg)
            self.assertEqual(hdrs_tok["Authorization"], "Bearer cfg-tok")
            self.assertEqual(hdrs_tok["X-Actor"], "wuan")
            self.assertNotIn("Cookie", hdrs_tok)

            # 无 service_token 时回退到 session_cookie 并自动补全名与 X-Requested-With
            cfg_cookie = {**cfg, "psa_service_token": ""}
            hdrs_ck = AD._pipeline_headers(config=cfg_cookie)
            self.assertEqual(hdrs_ck["Cookie"], "psa_pipeline_session=raw-cookie-val")
            self.assertEqual(hdrs_ck["X-Requested-With"], "psa-pipeline")

            # 已含 Cookie 名=值 时保持原样
            hdrs_ck_full = AD._pipeline_headers(config={**cfg_cookie, "psa_session_cookie": "psa_pipeline_session=abc"})
            self.assertEqual(hdrs_ck_full["Cookie"], "psa_pipeline_session=abc")

        with mock.patch.dict(os.environ, {**clean_env, "PSA_SERVICE_TOKEN": "env-tok", "GITLAB_TOKEN": "env-gl"}, clear=True):
            cfg_env = AD.load_config(cfg_path)
            self.assertEqual(cfg_env["psa_service_token"], "env-tok")
            self.assertEqual(cfg_env["gitlab_token"], "env-gl")

    def test_preflight_zero_config_default_passes_without_pipeline_auth(self):
        # 零配置默认只硬检 4 项内网连通，不强求 psa_pipeline_auth 或 gitlab_token
        seen_urls: list[str] = []

        def fake_probe(url, **_kw):
            seen_urls.append(url)
            return True, "HTTP 200"

        ok, items = AD.run_preflight(
            config={},
            probe_http_fn=fake_probe,
            probe_ssh_fn=lambda _h, **_kw: (True, "SSH OK"),
        )
        self.assertTrue(ok)
        self.assertEqual([it["name"] for it in items], ["ones", "ones_token_api", "gitlab", "remote_build_ssh"])
        self.assertFalse(any("/cases" in u for u in seen_urls))

    def test_preflight_pipeline_auth_opt_in_without_secret_leak(self):
        secret_tok = "super-secret-token-xyz-987"
        secret_gl = "glpat-secret-xyz-123"
        seen_headers: list[dict[str, str]] = []

        def fake_json_401(url, *, method="GET", headers=None, body=None, timeout=10.0):
            if url.endswith("/health"):
                return 200, {"ok": True, "version": "0.7.2"}
            if "/cases?" in url:
                return 401, {"error": "服务令牌不对或没带"}
            return 200, {}

        ok_fail, items_fail = AD.run_preflight(
            check_pipeline_auth=True,
            config={"psa_service_token": secret_tok, "gitlab_token": ""},
            probe_http_fn=lambda _u, **_kw: (True, "HTTP 200"),
            probe_ssh_fn=lambda _h, **_kw: (True, "SSH OK"),
            http_json_fn=fake_json_401,
        )
        self.assertFalse(ok_fail)
        pa_fail = next(it for it in items_fail if it["name"] == "psa_pipeline_auth")
        self.assertFalse(pa_fail["ok"])
        self.assertIn("401", pa_fail["detail"])
        self.assertNotIn(secret_tok, json.dumps(items_fail, ensure_ascii=False))

        def fake_json_200(url, *, method="GET", headers=None, body=None, timeout=10.0):
            seen_headers.append(dict(headers or {}))
            if url.endswith("/health"):
                return 200, {"ok": True, "version": "0.7.2"}
            if "/cases?" in url:
                return 200, {"items": []}
            if url.endswith("/api/v4/user"):
                return 200, {"username": "wuan"}
            return 200, {}

        ok_pass, items_pass = AD.run_preflight(
            check_pipeline_auth=True,
            config={"actor": "wuan", "psa_service_token": secret_tok, "gitlab_token": secret_gl},
            probe_http_fn=lambda _u, **_kw: (True, "HTTP 200"),
            probe_ssh_fn=lambda _h, **_kw: (True, "SSH OK"),
            http_json_fn=fake_json_200,
        )
        self.assertTrue(ok_pass)
        pa_pass = next(it for it in items_pass if it["name"] == "psa_pipeline_auth")
        self.assertTrue(pa_pass["ok"])
        self.assertIn("service_token", pa_pass["detail"])
        gl_pass = next(it for it in items_pass if it["name"] == "gitlab_auth")
        self.assertTrue(gl_pass["ok"])
        serialized = json.dumps(items_pass, ensure_ascii=False)
        self.assertNotIn(secret_tok, serialized)
        self.assertNotIn(secret_gl, serialized)
        self.assertTrue(any(h.get("Authorization") == f"Bearer {secret_tok}" for h in seen_headers))

    def test_ledger_skips_non_cloud_and_reopens_needs_evidence_on_new_comment(self):
        # SKIP_NON_CLOUD 直接被台账拦截，避免次日重扫重复分析
        r_nc = AD.classify_ticket(
            {"key": "CPYF10-278389"},
            ledger_entry={"status": "SKIP_NON_CLOUD", "note": "TT3 多岸线协议防错预期"},
            discussions=[{"text": "old comment"}],
        )
        self.assertEqual(r_nc["route"], "SKIP_NON_CLOUD")
        self.assertEqual(r_nc["source"], "ledger")

        # SKIP_NEEDS_EVIDENCE 在评论数未变时跳过
        r_gap_same = AD.classify_ticket(
            {"key": "CPYF10-278500"},
            ledger_entry={"status": "SKIP_NEEDS_EVIDENCE", "discussion_count": 1, "note": "缺 LIVE 日志"},
            discussions=[{"text": "等待导出日志"}],
        )
        self.assertEqual(r_gap_same["route"], "SKIP_NEEDS_EVIDENCE")
        self.assertEqual(r_gap_same["source"], "ledger")

        # 评论条数增加后自动解除跳过，重新进入判定
        r_gap_new = AD.classify_ticket(
            {"key": "CPYF10-278500"},
            ledger_entry={"status": "SKIP_NEEDS_EVIDENCE", "discussion_count": 1, "note": "缺 LIVE 日志"},
            discussions=[
                {"text": "等待导出日志"},
                {"text": "归属：云端 fms-jobflow 并发缺陷，下一步修复状态清理。"},
            ],
        )
        self.assertEqual(r_gap_new["route"], "READY_DEV")
        self.assertEqual(r_gap_new["source"], "ones-comment")

    def test_wecom_dm_frame_roundtrip_fragment_reassembly_and_846607_hint(self):
        # 1) 验证 RFC6455 FIN 分片拼装与 Ping/Pong 处理
        s_cli, s_srv = socket.socketpair()
        try:
            client = WD.WeComWsClient(s_cli)

            def _srv_send_raw(first_byte: int, payload: bytes) -> None:
                n = len(payload)
                hdr = bytearray([first_byte])
                if n < 126:
                    hdr.append(n)
                else:
                    hdr.append(126)
                    hdr.extend(struct.pack("!H", n))
                s_srv.sendall(bytes(hdr) + payload)

            def server_thread():
                # 读 client 发送的 subscribe JSON 帧（带 client mask）
                b1, b2 = s_srv.recv(1), s_srv.recv(1)
                self.assertEqual(b1[0] & 0x0F, 0x1)
                self.assertTrue(bool(b2[0] & 0x80))
                ln = b2[0] & 0x7F
                if ln == 126:
                    (ln,) = struct.unpack("!H", s_srv.recv(2))
                mask = s_srv.recv(4)
                enc = bytearray()
                while len(enc) < ln:
                    enc.extend(s_srv.recv(ln - len(enc)))
                raw = bytes(b ^ mask[i % 4] for i, b in enumerate(enc))
                req = json.loads(raw.decode("utf-8"))
                rid = req["headers"]["req_id"]
                # 先发 Ping 控制帧（client 必须自动回 Pong）
                _srv_send_raw(0x89, b"hb")
                # 读 client 自动回复的 Pong 帧
                pb1, pb2 = s_srv.recv(1), s_srv.recv(1)
                self.assertEqual(pb1[0] & 0x0F, 0xA)
                pln = pb2[0] & 0x7F
                pmask = s_srv.recv(4)
                penc = s_srv.recv(pln)
                self.assertEqual(bytes(b ^ pmask[i % 4] for i, b in enumerate(penc)), b"hb")
                # 再把回包 JSON 拆成 2 个 RFC6455 分片帧发送（FIN=0 + FIN=1）
                reply_bytes = json.dumps({"headers": {"req_id": rid}, "errcode": 0, "errmsg": "ok"}).encode("utf-8")
                mid = len(reply_bytes) // 2
                _srv_send_raw(0x01, reply_bytes[:mid])   # FIN=0, opcode=0x1
                _srv_send_raw(0x80, reply_bytes[mid:])   # FIN=1, opcode=0x0

            t = threading.Thread(target=server_thread, daemon=True)
            t.start()
            client.send_json({"cmd": "aibot_subscribe", "headers": {"req_id": "sub-1"}, "body": {}})
            got = client.recv_json(timeout=5.0)
            t.join(timeout=5.0)
            self.assertEqual(got, {"headers": {"req_id": "sub-1"}, "errcode": 0, "errmsg": "ok"})
            client.close()
        finally:
            s_srv.close()

        # 2) 验证 846607 可操作中文排障提示且不泄露 secret
        hint = WD.friendly_error(846607, "freq limit", "wuan")
        self.assertIn("846607", hint)
        self.assertIn("私聊", hint)
        self.assertEqual(WD._redact("err secret=TOPSECRET", "TOPSECRET"), "err secret=***")

    def test_summarize_sql_e2e_and_delivery_markdown(self):
        repo = self.dir / "fms-server"
        repo.mkdir()
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "wuan",
            "GIT_AUTHOR_EMAIL": "wuan@fabu.ai",
            "GIT_COMMITTER_NAME": "wuan",
            "GIT_COMMITTER_EMAIL": "wuan@fabu.ai",
        }
        subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "master"], check=True, env=env)
        (repo / "fms-core" / "src").mkdir(parents=True)
        (repo / "fms-core" / "src" / "A.java").write_text("class A {}\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "chore: init"], check=True, env=env)

        # 第一笔提交含 SQL 脚本，第二笔仅改文档，验证跨多提交扫描不漏 SQL
        mig = repo / "fms-core" / "src" / "main" / "resources" / "db" / "migration"
        mig.mkdir(parents=True)
        (mig / "V202612291000__add_charge_flag.sql").write_text(
            "ALTER TABLE t_vehicle ADD COLUMN st_charge_flag NUMBER(1) DEFAULT 0;\n",
            encoding="utf-8",
        )
        upg = repo / "scripts" / "db" / "upgrade"
        upg.mkdir(parents=True)
        (upg / "CPYF10-1_menu.sql").write_text(
            "INSERT INTO sys_menu (menu_name) VALUES ('Charge');\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "feat(core): CPYF10-1 增加字段与菜单SQL"], check=True, env=env)

        (repo / "docs" / "specs").mkdir(parents=True)
        (repo / "docs" / "specs" / "CPYF10-1_demo.md").write_text("# demo\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "docs(specs): CPYF10-1 补齐文档"], check=True, env=env)

        sqls = WD.summarize_sql_changes(repo, "auto", issue_key="CPYF10-1")
        self.assertEqual(len(sqls), 2)
        self.assertEqual(sqls[0]["repo_name"], "fms-server")
        self.assertEqual(sqls[0]["kind"], "Flyway")
        self.assertIn("ALTER TABLE t_vehicle", sqls[0]["summary"])
        self.assertEqual(sqls[1]["kind"], "增量升级")
        self.assertIn("INSERT INTO sys_menu", sqls[1]["summary"])

        # 无 SQL 改动提交应返回空列表，Markdown 中明确显示「无」；refs/heads/master 按单号也能扫全三笔提交
        empty_sqls = WD.summarize_sql_changes(repo, "HEAD", issue_key="CPYF10-1")
        self.assertEqual(empty_sqls, [])
        ref_sqls = WD.summarize_sql_changes(repo, "refs/heads/master", issue_key="CPYF10-1")
        self.assertEqual(len(ref_sqls), 2)

        # 工单 E2E 台账 + run_report 自动加载与链接渲染
        idir = repo / "issues" / "fms" / "1"
        (idir / ".console").mkdir(parents=True)
        (idir / "notes").mkdir(parents=True)
        (idir / "issue.md").write_text(
            "---\nones: CPYF10-1\ntitle: '选位测试'\nenv: sit4@fms-platform-13\nruns: 101,102\n---\n",
            encoding="utf-8",
        )
        (idir / "notes" / "testplan.json").write_text(
            json.dumps({"cases": [{"id": "adhoc.case-a"}]}, ensure_ascii=False),
            encoding="utf-8",
        )
        (idir / ".console" / "verify-ledger.jsonl").write_text(
            json.dumps({"slot": "adhoc.case-a", "verdict": "passed", "run_id": 101, "env": "sit4@fms-platform-13"}) + "\n",
            encoding="utf-8",
        )
        (idir / "notes" / "run_102_report.json").write_text(
            json.dumps({"caseId": "prod.chg.charge", "class": "PASS"}),
            encoding="utf-8",
        )
        e2e_env, e2e_runs, auto_title = WD.collect_e2e_runs(idir, claude_json_path=self.dir / "no_claude.json")
        self.assertEqual(e2e_env, "sit4@fms-platform-13")
        self.assertEqual(auto_title, "选位测试")
        self.assertEqual([r["run_id"] for r in e2e_runs], ["101", "102"])
        self.assertEqual(e2e_runs[0]["url"], "http://192.168.50.13:8100/runs/101")

        md = WD.build_delivery_markdown(
            "CPYF10-1",
            title=auto_title,
            summary_items=["`fms-server` → `master`（`abc1234`）：支持选位调度"],
            e2e_env=e2e_env,
            e2e_runs=e2e_runs,
            sql_changes=sqls,
        )
        self.assertNotIn("改动服务与模块", md)
        self.assertNotIn("目标分支", md)
        self.assertIn("**交付清单**", md)
        self.assertIn("**E2E 测试**（`sit4@fms-platform-13`）", md)
        self.assertIn("[run 101@13](http://192.168.50.13:8100/runs/101)", md)
        self.assertIn("[run 102@13](http://192.168.50.13:8100/runs/102)", md)
        self.assertIn("**SQL 变更**", md)
        self.assertIn("V202612291000__add_charge_flag.sql", md)

        md_no_sql = WD.build_delivery_markdown("CPYF10-1", summary_items=["`esb_bridge` → `test`"], sql_changes=[])
        self.assertIn("- **SQL 变更**：无", md_no_sql)

        # CLI notify-dm --dry-run 端到端自动汇总（工作流参数 + 自动标题/E2E/SQL）
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = AD.main([
                "notify-dm", "CPYF10-1",
                "--repo", str(repo),
                "--fms-repo", str(repo),
                "--item", "`fms-server` → `master`：选位调度",
                "--dry-run",
            ])
        self.assertEqual(rc, 0)
        cli_out = buf.getvalue()
        self.assertIn("> 选位测试", cli_out)
        self.assertIn("[run 101@13](http://192.168.50.13:8100/runs/101)", cli_out)
        self.assertIn("CPYF10-1_menu.sql", cli_out)

    def test_squash_branch_creates_single_compliant_commit_and_preserves_tree(self):
        repo = self.dir / "fms-server"
        repo.mkdir()
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "wuan",
            "GIT_AUTHOR_EMAIL": "wuan@fabu.ai",
            "GIT_COMMITTER_NAME": "wuan",
            "GIT_COMMITTER_EMAIL": "wuan@fabu.ai",
        }
        subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "master"], check=True, env=env)
        (repo / "fms-core").mkdir()
        (repo / "fms-core" / "Base.java").write_text("class Base {}\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "chore: init"], check=True, env=env)

        # 受保护分支必须拒绝压缩
        ok_prot, err_prot = AD.squash_branch_to_one(repo, "fms-server", "CPYF10-99999")
        self.assertFalse(ok_prot)
        self.assertIn("受保护分支", err_prot["error"])

        # 切出符合单号规范的分支并做 3 个过程提交
        subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "fix/CPYF10-99999_demo"], check=True, env=env)
        for idx in range(1, 4):
            (repo / "fms-core" / f"F{idx}.java").write_text(f"class F{idx} {{}}\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", f"wip step {idx}"], check=True, env=env)

        ok_sq, res_sq = AD.squash_branch_to_one(
            repo,
            "fms-server",
            "CPYF10-99999",
            summary="修复选位轮次保护",
            scope="jobflow",
            base_ref="master",
        )
        self.assertTrue(ok_sq, msg=res_sq)
        self.assertTrue(res_sq["squashed"])
        self.assertEqual(res_sq["old_count"], 3)

        cnt = subprocess.check_output(["git", "-C", str(repo), "rev-list", "--count", "master..HEAD"], text=True).strip()
        self.assertEqual(cnt, "1")
        msg = subprocess.check_output(["git", "-C", str(repo), "log", "-1", "--format=%B", "HEAD"], text=True).strip()
        self.assertTrue(msg.startswith("fix(jobflow): CPYF10-99999 修复选位轮次保护"))
        self.assertIn("合成自 3 个提交", msg)
        diff_rc = subprocess.run(["git", "-C", str(repo), "diff", "--quiet", res_sq["backup_ref"], "HEAD"]).returncode
        self.assertEqual(diff_rc, 0)

    def test_sync_upstream_skips_dirty_repo_and_checks_drift(self):
        # 创建带 dirty 文件的上游与本地空 fms-server 占位目录
        ones = self.dir / "ones-issue-analysis"
        ones.mkdir()
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "wuan",
            "GIT_AUTHOR_EMAIL": "wuan@fabu.ai",
            "GIT_COMMITTER_NAME": "wuan",
            "GIT_COMMITTER_EMAIL": "wuan@fabu.ai",
        }
        subprocess.run(["git", "-C", str(ones), "init", "-q", "-b", "cursor-console"], check=True, env=env)
        (ones / "README.md").write_text("hi\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(ones), "add", "-A"], check=True, env=env)
        subprocess.run(["git", "-C", str(ones), "commit", "-q", "-m", "init"], check=True, env=env)
        # 未提交改动：sync_upstream 绝不覆盖，应设 dirty_skipped_pull=True
        (ones / "README.md").write_text("dirty edit\n", encoding="utf-8")

        fms = self.dir / "fms-server"
        fms.mkdir()
        st_path = self.dir / "sync_state.json"

        res1 = AD.sync_upstream(ones_repo=ones, fms_repo=fms, state_path=st_path)
        self.assertTrue(res1["ok"])
        self.assertFalse(res1["skipped"])
        self.assertTrue(res1["ones_analysis"]["dirty_skipped_pull"])
        self.assertEqual((ones / "README.md").read_text(encoding="utf-8"), "dirty edit\n")

        # 节流门禁：min_interval_hours=12 内第二次调用跳过
        res2 = AD.sync_upstream(ones_repo=ones, fms_repo=fms, min_interval_hours=12, state_path=st_path)
        self.assertTrue(res2["ok"])
        self.assertTrue(res2["skipped"])

    def test_capture_dm_userid_supports_event_callback_and_body_userid(self):
        class FakeClient:
            def __init__(self):
                self.sent = []
                self.closed = False
                self._step = 0

            def send_json(self, obj):
                self.sent.append(obj)

            def recv_json(self, *, timeout=10.0):
                self._step += 1
                if self._step == 1:
                    sub_id = self.sent[0]["headers"]["req_id"]
                    return {"headers": {"req_id": sub_id}, "errcode": 0}
                if self._step == 2:
                    return {
                        "cmd": "aibot_event_callback",
                        "headers": {"req_id": "ev-1"},
                        "body": {"chattype": "single", "userid": "WuAnFromBody"},
                    }
                return None

            def close(self):
                self.closed = True

        fake = FakeClient()
        ok, res = WD.capture_dm_userid(
            "bot-1",
            "sec-1",
            timeout=5.0,
            client_factory=lambda _u, _t: fake,
        )
        self.assertTrue(ok)
        self.assertEqual(res["userid"], "WuAnFromBody")
        self.assertTrue(fake.closed)

    def test_ensure_attachment_symlink_migrates_and_heals_broken_link(self):
        att_root = self.dir / "ones-attachments"
        issue_dir = self.dir / "fms-server" / "issues" / "fms" / "278602-igv3009"
        old_att = issue_dir / "attachments"
        old_att.mkdir(parents=True)
        (old_att / ".index.json").write_text('{"id1": "09.json"}', encoding="utf-8")
        (old_att / "09.json").write_text("logdata\n", encoding="utf-8")

        res = AD.ensure_attachment_symlink(issue_dir, att_root)
        self.assertEqual(res["action"], "migrated")
        self.assertEqual(res["migrated_files"], 2)
        self.assertTrue(old_att.is_symlink())
        target = att_root / "278602-igv3009"
        self.assertEqual(os.path.realpath(old_att), os.path.realpath(target))
        self.assertEqual((target / "09.json").read_text(encoding="utf-8"), "logdata\n")
        self.assertTrue((target / ".index.json").is_file())

        # 用户手删 att_root/<slug> 后产生悬空软链：重调应自愈重建目标目录且仍保留软链
        import shutil
        shutil.rmtree(target)
        self.assertTrue(old_att.is_symlink())
        self.assertFalse(old_att.exists())
        res2 = AD.ensure_attachment_symlink(issue_dir, att_root)
        self.assertTrue(target.is_dir())
        self.assertTrue(old_att.is_symlink())
        self.assertTrue(old_att.exists())
        self.assertEqual(res2["action"], "ok")

    def test_migrate_existing_and_clean_attachments(self):
        att_root = self.dir / "ones-attachments"
        fms = self.dir / "fms-server"
        d1 = fms / "issues" / "fms" / "278602-igv3009" / "attachments"
        d2 = fms / "issues" / "fms" / "278598-igv3010" / "attachments"
        d1.mkdir(parents=True)
        d2.mkdir(parents=True)
        (d1 / "a.log").write_bytes(b"12345")
        (d2 / "b.zip").write_bytes(b"1234567890")

        mig = AD.migrate_existing_attachments(fms, att_root)
        self.assertEqual(mig["count"], 2)
        self.assertEqual(AD.migrate_existing_attachments(fms, att_root)["count"], 0)

        # 默认仅盘点不删除
        listed = AD.clean_attachments(att_root)
        self.assertEqual(len(listed["entries"]), 2)
        self.assertEqual(listed["removed"], [])
        self.assertEqual(listed["total_bytes"], 15)

        # dry-run 不删
        dry = AD.clean_attachments(att_root, key="CPYF10-278602", dry_run=True)
        self.assertEqual(len(dry["removed"]), 1)
        self.assertTrue((att_root / "278602-igv3009").is_dir())

        # 按单号精准清理
        cleaned = AD.clean_attachments(att_root, key="CPYF10-278602")
        self.assertEqual(len(cleaned["removed"]), 1)
        self.assertEqual(cleaned["freed_bytes"], 5)
        self.assertFalse((att_root / "278602-igv3009").exists())
        self.assertTrue((att_root / "278598-igv3010").is_dir())

        # 按天数清理（将 278598 mtime 改老 10 天）
        old_t = os.path.getmtime(att_root / "278598-igv3010") - 10 * 86400
        os.utime(att_root / "278598-igv3010", (old_t, old_t))
        aged = AD.clean_attachments(att_root, older_than_days=7)
        self.assertEqual(len(aged["removed"]), 1)
        self.assertFalse((att_root / "278598-igv3010").exists())

    def test_pull_ticket_with_logs_links_before_download(self):
        att_root = self.dir / "ones-attachments"
        fms = self.dir / "fms-server"
        pull_script = fms / ".claude" / "skills" / "ones-issue-pull" / "scripts" / "ones_issue_pull.py"
        pull_script.parent.mkdir(parents=True)
        pull_script.write_text("# stub\n", encoding="utf-8")
        issue_dir = fms / "issues" / "fms" / "278566-igv3010"
        calls: list[list[str]] = []

        def fake_runner(cmd, _cwd):
            calls.append(cmd)
            if "--download" not in cmd:
                (issue_dir / "attachments").mkdir(parents=True, exist_ok=True)
                md = issue_dir / "issue.md"
                md.write_text("---\nones: CPYF10-278566\n---\n", encoding="utf-8")
                return 0, f"已写入: {md}\n", ""
            # 第二段下载时，worktree 内的 attachments 必须已是指向 att_root/278566-igv3010 的软链
            self.assertTrue((issue_dir / "attachments").is_symlink())
            (issue_dir / "attachments" / "jobflow.json").write_text("{}\n", encoding="utf-8")
            (issue_dir / "attachments" / "screen.png").write_bytes(b"PNG")
            return 0, "ok\n", ""

        ok, res = AD.pull_ticket_with_logs(
            "CPYF10-278566",
            fms_repo=fms,
            attachments_root=att_root,
            max_mb=500,
            runner=fake_runner,
        )
        self.assertTrue(ok)
        self.assertEqual(len(calls), 2)
        self.assertIn("--download", calls[1])
        self.assertIn("--include-unknown-size", calls[1])
        self.assertEqual(res["attachments_real_dir"], str(att_root / "278566-igv3010"))
        self.assertTrue((att_root / "278566-igv3010" / "jobflow.json").is_file())
        self.assertEqual(len(res["log_files"]), 1)
        self.assertTrue(res["log_files"][0].endswith("jobflow.json"))

    def test_ledger_markdown_sync_closed_and_recheck_routes(self):
        lp = self.dir / "ledger.json"
        doc_p = self.dir / "PROCESSED_TICKETS.md"
        cases = {
            "CPYF10-278625": {
                "status": "CLOSED",
                "fail_count": 0,
                "discussion_count": 1,
                "last_run": "2026-12-29T10:55:00+08:00",
                "ones_action": "已评论并关闭",
                "note": "车辆到点未上报 | 已关单",
            },
            "CPYF10-278602": {
                "status": "SKIP_NON_CLOUD",
                "fail_count": 0,
                "discussion_count": 0,
                "last_run": "2026-12-29T10:11:29+08:00",
                "note": "NS 恢复首帧主动跳变",
            },
        }
        AD.save_ledger(cases, lp, doc_p)
        self.assertTrue(doc_p.is_file())
        md = doc_p.read_text(encoding="utf-8")
        self.assertIn("CPYF10-278625", md)
        self.assertIn("\\|", md)

        # 删除 ledger.json 后可由 PROCESSED_TICKETS.md 自动恢复
        lp.unlink()
        restored = AD.load_ledger(lp, doc_p)
        self.assertEqual(restored["CPYF10-278625"]["status"], "CLOSED")
        self.assertEqual(restored["CPYF10-278602"]["status"], "SKIP_NON_CLOUD")

        # CLOSED 自动跳过不重复扫描
        cls_closed = AD.classify_ticket({"key": "CPYF10-278625"}, ledger_entry=restored["CPYF10-278625"])
        self.assertEqual(cls_closed["route"], "SKIP_CLOSED")

        # recheck 重置为 RECHECK_PENDING 并保留原状态备注
        rc = AD.recheck_ticket("278625", ledger_path=lp, doc_path=doc_p, offline=True)
        self.assertEqual(rc["key"], "CPYF10-278625")
        self.assertEqual(rc["previous_status"], "CLOSED")
        self.assertEqual(rc["status"], "RECHECK_PENDING")
        reloaded = AD.load_ledger(lp, doc_p)
        cls_recheck = AD.classify_ticket({"key": "CPYF10-278625"}, ledger_entry=reloaded["CPYF10-278625"])
        self.assertEqual(cls_recheck["route"], "NEED_DIAG")

    def test_close_ones_ticket_dry_run_missing_key_and_send(self):
        fms = self.dir / "fms-server"
        wb = fms / ".claude" / "skills" / "issue-deliver" / "scripts" / "ones_writeback.py"
        wb.parent.mkdir(parents=True)
        wb.write_text("# stub\n", encoding="utf-8")
        lp = self.dir / "ledger.json"
        doc_p = self.dir / "PROCESSED_TICKETS.md"

        class FakeOnes:
            TEAM_UUID = "XFjaUSGp"

            def __init__(self, status_name="待处理", disc_count=0):
                self.status_name = status_name
                self.disc_count = disc_count

            def fetch_token(self):
                return "tok"

            def find_tasks(self, _tok, _num):
                return [{"uuid": "U-1"}]

            def choose_task(self, hits):
                return "ok", hits[0]

            def task_info(self, _tok, _uuids):
                return [{"uuid": "U-1", "status_uuid": "ST-1"}]

            def status_map(self, _tok):
                return {"ST-1": self.status_name}

            def req(self, _tok, _ep):
                return {"transitions": [{"name": "关闭"}, {"name": "挂起"}]}

            def discussions(self, _tok, _uuid):
                return [{"text": "c"} for _ in range(self.disc_count)]

        calls: list[tuple[list[str], str]] = []

        def fake_runner(cmd, _cwd, env):
            calls.append((cmd, env.get("ONES_OPENAPI_KEY", "")))
            if "check-key" in cmd:
                return 1, json.dumps({"ok": False}), ""
            return 0, json.dumps({"ok": True}), ""

        # 1) dry-run 无 key 仍可预览并给出配置提示，且不写入台账
        with mock.patch.dict(os.environ, {}, clear=True):
            ok_dry, res_dry = AD.close_ones_ticket(
                "278602",
                comment="经日志核实属 NS 上报跳变",
                fms_repo=fms,
                ledger_path=lp,
                doc_path=doc_p,
                config={},
                ones_client_module=FakeOnes("待处理", 0),
                runner=fake_runner,
            )
        self.assertTrue(ok_dry)
        self.assertTrue(res_dry["dry_run"])
        self.assertFalse(res_dry["openapi_configured"])
        self.assertIn("key_setup_hint", res_dry)
        self.assertFalse(lp.exists())

        # 2) --send 缺 key 必须 fail-closed
        with mock.patch.dict(os.environ, {}, clear=True):
            ok_nokey, res_nokey = AD.close_ones_ticket(
                "278602",
                comment="test",
                send=True,
                fms_repo=fms,
                ledger_path=lp,
                doc_path=doc_p,
                config={},
                ones_client_module=FakeOnes("待处理", 0),
                runner=fake_runner,
            )
        self.assertFalse(ok_nokey)

        # 3) --send 带 key：先评后关，key 仅走 env 透传不进 argv，且记入 CLOSED
        calls.clear()
        secret_key = "ones_secret_test_value"
        ok_send, res_send = AD.close_ones_ticket(
            "278602",
            comment="经 09-jobflow 实证非云控缺陷，关单",
            send=True,
            fms_repo=fms,
            ledger_path=lp,
            doc_path=doc_p,
            config={"ones_openapi_key": secret_key},
            ones_client_module=FakeOnes("待处理", 1),
            runner=fake_runner,
        )
        self.assertTrue(ok_send, msg=res_send)
        self.assertEqual(len(calls), 2)
        self.assertIn("comment", calls[0][0])
        self.assertIn("transit", calls[1][0])
        for cmd, env_key in calls:
            self.assertEqual(env_key, secret_key)
            self.assertNotIn(secret_key, " ".join(cmd))
        saved = AD.load_ledger(lp, doc_p)["CPYF10-278602"]
        self.assertEqual(saved["status"], "CLOSED")
        self.assertEqual(saved["ones_action"], "已评论并关闭")
        self.assertEqual(saved["discussion_count"], 1)


if __name__ == "__main__":
    unittest.main()
