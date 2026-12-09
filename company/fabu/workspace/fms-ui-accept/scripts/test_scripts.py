#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fms-ui-accept 脚本的单测（只用标准库，不连网、不开浏览器）：
    python3 -m unittest discover -s .claude/skills/fms-ui-accept/scripts -p "test_*.py"
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import accept_report  # noqa: E402
import common as C  # noqa: E402
import ticket_facts as tf  # noqa: E402


def run(script, *args):
    r = subprocess.run([sys.executable, os.path.join(HERE, script)] + list(args), capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


FAKE_TOOL = r'''
import sys
print("env:", sys.argv[sys.argv.index("--env") + 1] if "--env" in sys.argv else "-")
print("ARGS", " ".join(a for a in sys.argv[1:] if a != "--dry-run"))
print("DRYRUN" if "--dry-run" in sys.argv else "SENT")
sys.exit(0)
'''


class Common(unittest.TestCase):
    def test_tag_sha(self):
        self.assertEqual(C.tag_sha("test-4bda0428"), ("test", "4bda0428"))
        self.assertEqual(C.tag_sha("346b4ad0"), ("", "346b4ad0"))
        self.assertEqual(C.tag_sha("latest"), (None, None))


class TicketFacts(unittest.TestCase):
    def row(self, phase, publish):
        return {"meta": {"phase": phase, "fms_branch": None}, "deliver": ({"publish-test": publish} if publish else {})}

    def test_publish_ok_needs_delivered_and_clean_publish_test(self):
        ok = {"at": "t", "done": ["fms-server 已推送"], "skipped": [], "errors": []}
        self.assertTrue(tf.publish_ok(self.row("delivered", ok)))
        self.assertFalse(tf.publish_ok(self.row("verified", ok)), "没 delivered 不算")
        self.assertFalse(tf.publish_ok(self.row("delivered", dict(ok, errors=["x"]))), "publish-test 出错不算")
        self.assertFalse(tf.publish_ok(self.row("delivered", dict(ok, done=[], skipped=[]))), "publish-test 什么都没做不算")
        self.assertFalse(tf.publish_ok(self.row("delivered", None)), "没走到 publish-test 不算")

    def test_touched_repos_from_deliver_lines(self):
        row = {"meta": {"fms_branch": None}, "deliver": {"publish-test": {"done": ["fms-server 已 cherry-pick 1 个提交到 master 并推送（bbcf78c7）"],
                                                                          "skipped": ["fms-display → test：改动已在 test 上"]}}}
        self.assertEqual(tf.touched_repos(row), ["fms-display", "fms-server"])
        self.assertEqual(tf.touched_repos({"meta": {"fms_branch": "feature/x"}, "deliver": {}}), ["fms-server"])

    def test_parse_tags(self):
        y = "    fms-front:\n      image: docker.fabu.ai:5000/psa/fms-front:test-4bda0428\n      fms-system:\n      image: docker.fabu.ai:5000/psa/fms-system:346b4ad0\n"
        self.assertEqual(tf.parse_tags(y), {"fms-front": "test-4bda0428", "fms-system": "346b4ad0"})

    def test_repo_state_verdicts(self):
        tags = {"fms-system": "11111111", "fms-jobflow": "22222222", "fms-gateway": "11111111", "fms-routing": "feat-x-33333333"}
        inc = {"11111111": "yes", "22222222": "no"}
        commits = [("a" * 40, "feat: x"), ("b" * 40, "fix: x")]
        orig = (tf.ticket_commits, tf.touched_modules, tf.includes)
        try:
            tf.ticket_commits = lambda name, number: commits
            tf.touched_modules = lambda name, cs: ["fms-core"]
            tf.includes = lambda name, c, sha: inc.get(sha, "unknown")
            r = tf.repo_state("fms-server", "1", tags)
            # 公共组件改了：所有服务都要核；fms-routing 被别的分支覆盖，不算「没跟上」也不算过；jobflow 不含 → 没跟上
            self.assertEqual(r["verdict"], "pending")
            self.assertTrue(all(s["need"] for s in r["services"].values()))
            self.assertEqual(r["services"]["fms-routing"]["includes"], "overridden")
            inc["22222222"] = "yes"
            self.assertEqual(tf.repo_state("fms-server", "1", tags)["verdict"], "deployed")
            del inc["22222222"]
            tf.touched_modules = lambda name, cs: ["docs", "fms-system"]
            self.assertEqual(tf.repo_state("fms-server", "1", tags)["verdict"], "deployed", "只改 fms-system 时 jobflow / routing 不用核")
            tf.touched_modules = lambda name, cs: ["docs"]
            self.assertEqual(tf.repo_state("fms-server", "1", tags)["verdict"], "no-service")
            tf.ticket_commits = lambda name, number: []
            self.assertEqual(tf.repo_state("fms-server", "1", tags)["verdict"], "no-commit")
        finally:
            tf.ticket_commits, tf.touched_modules, tf.includes = orig

    def test_list_and_facts_fail_cleanly_without_host(self):
        rc, out = run("ticket_facts.py", "facts", "277814", "--host", "no-such-host.invalid")
        self.assertEqual(rc, 1)
        self.assertIn("拉不到单子", out)


class SolaceSim(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="ui-accept-test-")
        with open(os.path.join(self.d, "facts.json"), "w") as f:
            f.write("{}")
        self.tool = os.path.join(self.d, "fake_tool.py")
        with open(self.tool, "w") as f:
            f.write(FAKE_TOOL)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def sim(self, *args, **kw):
        # --send 是封装层自己的开关，必须放在 -- 之前；-- 之后原样给 simulate 脚本
        pre = ["--send"] if kw.get("send") else []
        return run("solace_sim.py", "--dir", self.d, "--tool", "htms", "--python", sys.executable, "--tool-script", self.tool, *pre, "--", *args)

    def index(self):
        with open(os.path.join(self.d, "sent", "index.jsonl")) as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_send_refused_until_same_args_passed_dry_run(self):
        rc, out = self.sim("--trans-id", "call_in", "--vehicle", "IGV7001", send=True)
        self.assertEqual(rc, 1)
        self.assertIn("拒绝发送", out)
        rc, out = self.sim("--trans-id", "call_in", "--vehicle", "IGV7001")
        self.assertEqual(rc, 0)
        self.assertIn("DRYRUN", out)
        rc, out = self.sim("--trans-id", "call_in", "--vehicle", "IGV7002", send=True)
        self.assertEqual(rc, 1, "参数变了要重新 dry-run")
        rc, out = self.sim("--trans-id", "call_in", "--vehicle", "IGV7001", send=True)
        self.assertEqual(rc, 0)
        self.assertIn("SENT", out)
        e = self.index()
        self.assertEqual(len(e), 1, "同样的参数只记一条")
        self.assertEqual(e[0]["dryrun"]["rc"], 0)
        self.assertEqual(e[0]["send"]["rc"], 0)
        self.assertTrue(os.path.isfile(os.path.join(self.d, e[0]["send"]["file"])))

    def test_default_env_is_test_and_written_to_record(self):
        rc, out = self.sim("--trans-id", "asgn")
        self.assertEqual(rc, 0)
        self.assertIn("env: test", out)
        self.assertEqual(self.index()[0]["env"], "test")
        rc, out = self.sim("--env", "stress", "--trans-id", "asgn")
        self.assertIn("发的不是 test 环境", out)

    def test_refuses_dir_without_facts(self):
        d = tempfile.mkdtemp(prefix="ui-accept-test-")
        try:
            rc, out = run("solace_sim.py", "--dir", d, "--tool", "htms", "--python", sys.executable, "--tool-script", self.tool, "--", "--x")
            self.assertEqual(rc, 1)
            self.assertIn("先跑 ticket_facts.py facts", out)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class AcceptReport(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="ui-accept-test-")
        pts = os.path.join(self.d, "points.json")
        with open(pts, "w") as f:
            f.write(json.dumps([{"id": "1", "page": "p", "action": "a", "expect": "e"}, {"id": "2", "page": "p", "action": "a", "expect": "e"}]))
        self.pts = pts
        os.makedirs(os.path.join(self.d, "shots"))
        with open(os.path.join(self.d, "shots", "ok.png"), "w") as f:
            f.write("png")
        with open(os.path.join(self.d, "shots", "empty.png"), "w") as f:
            f.write("")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def rep(self, *args):
        return run("accept_report.py", *args)

    def test_pass_needs_real_evidence_and_check_gates(self):
        self.assertEqual(self.rep("check", "--dir", self.d)[0], 1, "没 init 不能过")
        self.assertEqual(self.rep("init", "--dir", self.d, "--points", self.pts)[0], 0)
        self.assertEqual(self.rep("check", "--dir", self.d)[0], 1, "还没验不能过")
        self.assertEqual(self.rep("set", "--dir", self.d, "1", "--status", "pass")[0], 1, "没证据不能标过")
        self.assertEqual(self.rep("set", "--dir", self.d, "1", "--status", "pass", "--evidence", "shots/empty.png,shots/nope.png")[0], 1)
        self.assertEqual(self.rep("set", "--dir", self.d, "1", "--status", "not-reached")[0], 1, "没触达要写定位")
        self.assertEqual(self.rep("set", "--dir", self.d, "1", "--status", "pass", "--evidence", "shots/ok.png")[0], 0)
        self.assertEqual(self.rep("set", "--dir", self.d, "2", "--status", "fail", "--note", "按钮没出来")[0], 0)
        self.assertEqual(self.rep("check", "--dir", self.d)[0], 0)
        os.remove(os.path.join(self.d, "shots", "ok.png"))
        self.assertEqual(self.rep("check", "--dir", self.d)[0], 1, "证据文件没了就不再完整")

    def test_render_lists_points_and_sent_messages(self):
        self.rep("init", "--dir", self.d, "--points", self.pts)
        self.rep("set", "--dir", self.d, "1", "--status", "pass", "--evidence", "shots/ok.png")
        self.rep("set", "--dir", self.d, "2", "--status", "fail", "--note", "按钮没出来")
        os.makedirs(os.path.join(self.d, "sent"))
        with open(os.path.join(self.d, "sent", "index.jsonl"), "w") as f:
            f.write(json.dumps({"n": 1, "fp": "x", "tool": "htms", "env": "test", "args": ["--trans-id", "call_in"],
                                "dryrun": {"file": "sent/01-dryrun-htms.txt", "at": "t", "rc": 0}}) + "\n")
        rc, out = self.rep("render", "--dir", self.d)
        self.assertEqual(rc, 0)
        with open(os.path.join(self.d, "accept.md"), encoding="utf-8") as f:
            md = f.read()
        self.assertIn("过 1", md)
        self.assertIn("shots/ok.png", md)
        self.assertIn("--trans-id call_in", md)
        self.assertIn("只 dry-run", md)
        self.assertIn("观感不判", md)
        self.assertNotIn("## 未决", md)


if __name__ == "__main__":
    unittest.main()
