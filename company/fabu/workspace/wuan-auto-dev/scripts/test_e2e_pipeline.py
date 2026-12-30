#!/usr/bin/env python3
"""wuan-auto-dev 远程构镜像与 E2E 编排模块单元测试（零外网依赖）。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import e2e_pipeline as ep  # noqa: E402


def _init_git_repo(root: Path, *, branch: str = "feat/CPYF10-278631_test", with_origin: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", branch, str(root)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@fabu.ai"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True, capture_output=True)
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "README.md"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "commit", "-m", "init"], check=True, capture_output=True)
    if with_origin:
        sha = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
        subprocess.run(
            ["git", "-C", str(root), "update-ref", f"refs/remotes/origin/{branch}", sha],
            check=True,
            capture_output=True,
        )
    return root


class FakeE2EPlatformClient:
    """模拟 fms-e2e-platform REST 客户端，支持注入 403/失败/归还竞态。"""

    def __init__(
        self,
        *,
        channel: str = "v1.14",
        overrides: dict[str, str] | None = None,
        case_outcomes: dict[str, str] | None = None,
        fail_first_release: bool = False,
        active_runs_before_clear: int = 0,
    ) -> None:
        self.channel = channel
        self.overrides = dict(overrides or {})
        self.case_outcomes = dict(case_outcomes or {})
        self.fail_first_release = fail_first_release
        self.active_runs_before_clear = active_runs_before_clear
        self.calls: list[tuple[str, Any]] = []
        self.next_run_id = 5000
        self.run_case_map: dict[int, str] = {}
        self.release_attempts = 0
        self.list_runs_calls = 0
        self.reserved_by: str | None = None

    def list_environments(self, server: str) -> list[dict[str, Any]]:
        return [{"name": "sit4", "sceneId": "tuas", "status": "ready", "channel": self.channel}]

    def get_environment(self, server: str, name: str) -> dict[str, Any]:
        return {
            "environment": {
                "name": name,
                "sceneId": "tuas",
                "status": "ready",
                "channel": self.channel,
                "overrides": dict(self.overrides),
                "reservation": {"holder": self.reserved_by} if self.reserved_by else None,
            },
            "health": {
                "container": {"status": "healthy"},
                "service": {"status": "healthy"},
            },
            "liveFront": "http://192.168.50.13:31080/",
        }

    def list_deployments(self, server: str, name: str, limit: int = 10) -> list[dict[str, Any]]:
        return [{"id": 99, "status": "succeeded"}]

    def reserve_environment(self, server: str, name: str, holder: str, note: str = "", ttl_min: int = 30) -> dict[str, Any]:
        self.calls.append(("reserve", (server, name, holder)))
        self.reserved_by = holder
        return {"holder": holder, "env": name}

    def release_environment(self, server: str, name: str, holder: str | None = None, force: bool = False) -> dict[str, Any]:
        self.calls.append(("release", (server, name, holder)))
        self.release_attempts += 1
        if self.fail_first_release and self.release_attempts == 1:
            raise RuntimeError("transient 409 run winding down")
        self.reserved_by = None
        return {"released": True}

    def set_versions(self, server: str, name: str, channel: str | None = None, overrides: dict[str, str] | None = None, holder: str | None = None) -> dict[str, Any]:
        self.calls.append(("set_versions", (server, name, channel, dict(overrides or {}))))
        if channel:
            self.channel = channel
        self.overrides = dict(overrides or {})
        return {"ok": True, "deploymentId": 100}

    def submit_adhoc_case(self, server: str, name: str, yaml_text: str, note: str = "", files: Any = None, holder: str | None = None) -> dict[str, Any]:
        self.calls.append(("submit_adhoc", (server, name, note)))
        cid = note.split()[-1]
        return {"ok": True, "caseFile": f"adhoc/{cid}/case.yaml"}

    def validate_adhoc_case(self, server: str, name: str, case_id: str) -> dict[str, Any]:
        self.calls.append(("validate_adhoc", case_id))
        return {"ok": True, "caseId": case_id}

    def trigger_run(self, server: str, env: str, kind: str, arg: str | None = None, holder: str | None = None, **_: Any) -> dict[str, Any]:
        self.next_run_id += 1
        rid = self.next_run_id
        # extract case id from adhoc/<cid>/case.yaml or raw arg
        cid = arg.split("/")[1] if arg and arg.startswith("adhoc/") else str(arg or "")
        self.run_case_map[rid] = cid
        self.calls.append(("trigger_run", (rid, cid)))
        return {"id": rid}

    def get_run(self, server: str, run_id: int) -> dict[str, Any]:
        cid = self.run_case_map.get(run_id, "")
        cls = self.case_outcomes.get(cid, "PASS")
        return {"run": {"id": run_id, "status": "done" if cls == "PASS" else "failed"}}

    def get_case_report(self, server: str, run_id: int, case_id: str) -> dict[str, Any]:
        cls = self.case_outcomes.get(case_id, "PASS")
        return {"caseId": case_id, "class": cls, "steps": [{"kind": "check", "class": cls}]}

    def list_runs(self, server: str, env: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        self.list_runs_calls += 1
        if self.list_runs_calls <= self.active_runs_before_clear:
            return [{"id": self.next_run_id, "status": "running"}]
        return [{"id": self.next_run_id, "status": "done"}]


class E2EPipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_wuan_e2e_"))

    def tearDown(self) -> None:
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_compute_image_tag_matches_ci_rules(self) -> None:
        self.assertEqual(ep.compute_image_tag("master", "bbddec63477a"), "bbddec63")
        self.assertEqual(
            ep.compute_image_tag("feat/CPYF10-278631_st-charging", "a795bf1f4ffc"),
            "feat-cpyf10-278631-st-charging-a795bf1f",
        )
        self.assertEqual(
            ep.compute_image_tag("fix/test", "1234567890", dirty=True),
            "fix-test-12345678-dirty",
        )
        with self.assertRaises(ValueError):
            ep.compute_image_tag("HEAD", "12345678")

    def test_remote_build_blocks_dirty_push_even_with_allow_dirty(self) -> None:
        srv = _init_git_repo(self.tmp / "fms-server")
        (srv / "README.md").write_text("dirty change\n", encoding="utf-8")
        ok, res = ep.build_remote_images(
            server_repo=srv,
            server_modules=["fms-jobflow"],
            push=True,
            allow_dirty=True,
            dry_run=True,
        )
        self.assertFalse(ok)
        self.assertIn("拒绝推送", res["error"])

    def test_remote_build_reuses_harbor_hit_and_skips_ssh(self) -> None:
        srv = _init_git_repo(self.tmp / "fms-server")
        disp = _init_git_repo(self.tmp / "fms-display")
        ssh_called: list[Any] = []

        ok, res = ep.build_remote_images(
            server_repo=srv,
            server_modules=["fms-jobflow", "fms-system"],
            display_repo=disp,
            push=True,
            harbor_checker=lambda img: (True, "exists"),
            ssh_runner=lambda cmd, script: ssh_called.append((cmd, script)) or subprocess.CompletedProcess(cmd, 0, "", ""),
        )
        self.assertTrue(ok)
        self.assertEqual(len(ssh_called), 0)
        self.assertEqual(len(res["reused"]), 3)
        self.assertEqual(res["to_build"], [])

    def test_remote_build_script_hardens_toolchain_and_umask_permissions(self) -> None:
        srv = _init_git_repo(self.tmp / "fms-server")
        disp = _init_git_repo(self.tmp / "fms-display")
        scripts_run: list[str] = []

        def fake_ssh(cmd: list[str], script: str) -> subprocess.CompletedProcess[str]:
            scripts_run.append(script)
            return subprocess.CompletedProcess(cmd, 0, "OK", "")

        ok, res = ep.build_remote_images(
            server_repo=srv,
            server_modules=["fms-jobflow", "fms-system"],
            display_repo=disp,
            push=True,
            rebuild=True,
            harbor_checker=lambda img: (True, "exists"),
            ssh_runner=fake_ssh,
        )
        self.assertTrue(ok)
        self.assertEqual(len(scripts_run), 2)
        srv_script, disp_script = scripts_run[0], scripts_run[1]
        # 后端单次多模块打包 + JDK 17 + Maven 3.9 + umask 0022 + 拒 Maven 3.6 + trap cleanup
        self.assertIn("umask 0022", srv_script)
        self.assertIn("/home/portman/.local/jdk/current", srv_script)
        self.assertIn("/home/portman/.local/maven/current/bin", srv_script)
        self.assertIn("-gs ci/settings.xml -s ci/settings.xml", srv_script)
        self.assertIn("fms-jobflow,fms-system", srv_script)
        self.assertIn('*" 3.6."*', srv_script)
        self.assertIn("trap cleanup EXIT", srv_script)
        # 前端 umask 0022 + chmod -R a+rX + dist/index.html 权限断言
        self.assertIn("umask 0022", disp_script)
        self.assertIn("chmod -R a+rX dist ci/nginx-rootless.conf ci/key", disp_script)
        self.assertIn("dist/index.html", disp_script)
        self.assertIn("DOCKER_BUILDKIT=0 docker build", disp_script)
        self.assertEqual(len(res["built"]), 3)

    def test_discover_servers_falls_back_when_claude_json_missing(self) -> None:
        missing = str(self.tmp / "no_such_claude.json")
        servers, src = ep.discover_e2e_servers(config={}, claude_cfg_path=missing)
        self.assertEqual(src, "builtin_default")
        self.assertIn("fms-platform-13", servers)
        self.assertIn("fms-platform-16", servers)

        servers2, src2 = ep.discover_e2e_servers(
            config={"e2e_platforms": {"fms-platform-custom": "http://192.168.50.99:8100"}},
            claude_cfg_path=missing,
        )
        self.assertEqual(src2, "config")
        self.assertIn("fms-platform-custom", servers2)

    def test_master_compat_image_resolution_priority_and_cache(self) -> None:
        sample_yaml = """
tad:
  services:
    fms-routing:
      image: docker.fabu.ai:5000/psa/fms-routing:master-5d7d759f
      replicas: 1
    fms-scheduling:
      image: docker.fabu.ai:5000/scheduling/fms_scheduling:065e88fb
      replicas: 1
"""
        parsed = ep.parse_global_fms_compat_yaml(sample_yaml)
        self.assertEqual(parsed["FMS_ROUTING_IMAGE"], "docker.fabu.ai:5000/psa/fms-routing:master-5d7d759f")
        self.assertEqual(parsed["FMS_SCHEDULING_IMAGE"], "docker.fabu.ai:5000/scheduling/fms_scheduling:065e88fb")

        cache_file = self.tmp / "compat_cache.json"
        fetch_calls = 0

        def fake_fetch() -> tuple[dict[str, str], str]:
            nonlocal fetch_calls
            fetch_calls += 1
            return parsed, "fabu_deploy_global_fms"

        # 第 1 次走 git_fetcher 并写缓存
        r1 = ep.resolve_master_compat_images(
            base_branch="feat/CPYF10-278631_test",
            env_channel="v1.14",
            cache_path=cache_file,
            git_fetcher=fake_fetch,
            harbor_checker=lambda img: (True, "exists"),
        )
        self.assertEqual(r1["source"], "fabu_deploy_global_fms")
        self.assertEqual(fetch_calls, 1)
        self.assertTrue(cache_file.is_file())

        # 第 2 次命中缓存不再调用 git_fetcher
        r2 = ep.resolve_master_compat_images(
            base_branch="master",
            env_channel="v1.14",
            cache_path=cache_file,
            git_fetcher=fake_fetch,
            harbor_checker=lambda img: (True, "exists"),
        )
        self.assertEqual(r2["source"], "cache")
        self.assertEqual(fetch_calls, 1)

        # release 分支不触发 master 兼容覆盖
        r3 = ep.resolve_master_compat_images(
            base_branch="release-fms-1.14",
            env_channel="v1.14",
            cache_path=cache_file,
            git_fetcher=fake_fetch,
            harbor_checker=lambda img: (True, "exists"),
        )
        self.assertFalse(r3["needed"])

        # 关闭开关时不触发
        r4 = ep.resolve_master_compat_images(
            base_branch="master",
            env_channel="v1.14",
            auto_compat=False,
        )
        self.assertEqual(r4["source"], "disabled")

    def test_order_testplan_cases_fast_before_long(self) -> None:
        idir = self.tmp / "issue_tier"
        (idir / "cases").mkdir(parents=True)
        (idir / "notes").mkdir(parents=True)
        (idir / "cases" / "long_drive.yaml").write_text("steps:\n  - jobFlow:\n      flow: job-chg-prod\n", encoding="utf-8")
        (idir / "cases" / "long_arrived.yaml").write_text("steps:\n  - htms:\n      trans: AHT_ASGN_NEW_JOB\n    until: ARRIVED\n    timeout: 1200s\n", encoding="utf-8")
        (idir / "cases" / "fast_ui.yaml").write_text("steps:\n  - browser:\n      actions: []\n", encoding="utf-8")
        # 含 expectLogs service: jobflow 绝不可误判为 Tier 3
        (idir / "cases" / "fast_neg.yaml").write_text(
            "steps:\n  - htms:\n      trans: AHT_SWITCH_AVAIL_MODE\nexpectLogs:\n  - service: jobflow\n    pattern: 'guard'\n",
            encoding="utf-8",
        )
        plan = {
            "cases": [
                {"id": "adhoc.long-drive", "file": "cases/long_drive.yaml", "phase": "after"},
                {"id": "adhoc.long-arrived", "file": "cases/long_arrived.yaml", "phase": "after"},
                {"id": "adhoc.fast-ui", "file": "cases/fast_ui.yaml", "phase": "after"},
                {"id": "adhoc.fast-neg", "file": "cases/fast_neg.yaml", "phase": "after"},
            ]
        }
        (idir / "notes" / "testplan.json").write_text(json.dumps(plan), encoding="utf-8")
        ordered = ep.order_testplan_cases(idir)
        self.assertEqual(
            [c["id"] for c in ordered],
            ["adhoc.fast-neg", "adhoc.fast-ui", "adhoc.long-drive", "adhoc.long-arrived"],
        )
        self.assertEqual([c["tier"] for c in ordered], [1, 2, 3, 3])

    def test_reserved_env_hard_blocked(self) -> None:
        idir = self.tmp / "issue_resv"
        (idir / "cases").mkdir(parents=True)
        (idir / "notes").mkdir(parents=True)
        (idir / "cases" / "c1.yaml").write_text("steps: []\n", encoding="utf-8")
        (idir / "notes" / "testplan.json").write_text(
            json.dumps({"cases": [{"id": "adhoc.c1", "file": "cases/c1.yaml", "phase": "after"}]}),
            encoding="utf-8",
        )
        fake = FakeE2EPlatformClient()
        ok, res = ep.run_e2e_suite(
            idir,
            env_key="multi-routing@fms-platform-16",
            client_override=fake,
            sleep_fn=lambda _: None,
        )
        self.assertFalse(ok)
        self.assertEqual(res["stage"], "reserved_guard")
        self.assertEqual(fake.calls, [])

    def test_front_403_smoke_aborts_before_cases_and_restores(self) -> None:
        idir = self.tmp / "issue_403"
        (idir / "cases").mkdir(parents=True)
        (idir / "notes").mkdir(parents=True)
        (idir / "cases" / "c1.yaml").write_text("steps:\n  - kind: browser\n", encoding="utf-8")
        (idir / "notes" / "testplan.json").write_text(
            json.dumps({"cases": [{"id": "adhoc.c1", "file": "cases/c1.yaml", "phase": "after"}]}),
            encoding="utf-8",
        )
        fake = FakeE2EPlatformClient()
        ok, res = ep.run_e2e_suite(
            idir,
            env_key="sit4@fms-platform-13",
            images={"FMS_DISPLAY_IMAGE": "docker.fabu.ai:5000/psa/fms-front:feat-12345678"},
            auto_compat=False,
            client_override=fake,
            front_probe_fn=lambda detail: ep.probe_front_http_200(detail, http_get=lambda url, timeout=6.0: (403, "Forbidden")),
            sleep_fn=lambda _: None,
        )
        self.assertFalse(ok)
        self.assertEqual(res["stage"], "front_http_smoke")
        self.assertIn("403", res["error"])
        self.assertEqual(res["runs"], [])
        self.assertTrue(res["release"]["restored"])
        self.assertEqual(res["pending_restores"], {})

    def test_fast_fail_and_ledger_passed_and_release_retry(self) -> None:
        idir = self.tmp / "issue_ff"
        (idir / "cases").mkdir(parents=True)
        (idir / "notes").mkdir(parents=True)
        (idir / "cases" / "fast.yaml").write_text("steps:\n  - kind: htms\n", encoding="utf-8")
        (idir / "cases" / "long.yaml").write_text("steps:\n  - kind: jobFlow\n    flow: job-chg-prod\n", encoding="utf-8")
        (idir / "notes" / "testplan.json").write_text(
            json.dumps(
                {
                    "cases": [
                        {"id": "adhoc.long", "file": "cases/long.yaml", "phase": "after"},
                        {"id": "adhoc.fast", "file": "cases/fast.yaml", "phase": "after"},
                    ]
                }
            ),
            encoding="utf-8",
        )

        # 场景 1：Tier 1 失败触发 Fast-Fail，不跑 Tier 3，且首次释放竞态自动重试还原
        fake_fail = FakeE2EPlatformClient(
            case_outcomes={"adhoc.fast": "FAIL", "adhoc.long": "PASS"},
            fail_first_release=True,
            active_runs_before_clear=1,
        )
        ok1, res1 = ep.run_e2e_suite(
            idir,
            env_key="sit4@fms-platform-13",
            images={"FMS_JOBFLOW_IMAGE": "docker.fabu.ai:5000/psa/fms-jobflow:feat-12345678"},
            auto_compat=False,
            client_override=fake_fail,
            sleep_fn=lambda _: None,
        )
        self.assertFalse(ok1)
        self.assertTrue(res1["stopped_early"])
        self.assertEqual([r["id"] for r in res1["runs"]], ["adhoc.fast"])
        self.assertEqual(res1["runs"][0]["verdict"], "failed")
        self.assertEqual(fake_fail.release_attempts, 2)
        self.assertTrue(res1["release"]["ok"])
        self.assertEqual(res1["pending_restores"], {})

        # 场景 2：全绿执行写入规范 verdict="passed"，经 headless/ledger.py check_ledger_status 验证 ok=True
        fake_pass = FakeE2EPlatformClient(case_outcomes={"adhoc.fast": "PASS", "adhoc.long": "PASS"})
        ok2, res2 = ep.run_e2e_suite(
            idir,
            env_key="sit4@fms-platform-13",
            images={"FMS_JOBFLOW_IMAGE": "docker.fabu.ai:5000/psa/fms-jobflow:feat-12345678"},
            auto_compat=False,
            client_override=fake_pass,
            sleep_fn=lambda _: None,
        )
        self.assertTrue(ok2)
        self.assertEqual([r["id"] for r in res2["runs"]], ["adhoc.fast", "adhoc.long"])
        self.assertEqual([r["verdict"] for r in res2["runs"]], ["passed", "passed"])
        self.assertTrue(res2["release"]["restored"])
        self.assertEqual(res2["pending_restores"], {})

        _, ledger_mod, _, _, _, _, _ = ep._load_headless_modules()
        st = ledger_mod.check_ledger_status(str(idir))
        self.assertTrue(st["ok"])
        self.assertEqual(st["unpassed"], [])
        self.assertEqual(st["stale"], [])


if __name__ == "__main__":
    unittest.main()
