#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隔离虚拟 $HOME 沙箱 5 场景端到端回归测试（纯 stdlib unittest，离线可复跑）。

覆盖场景：
  T1: 新机首次 bootstrap（仅靠 ai-skill + 模拟 bare 远端，自动浅克隆、校验、铺链、audit=0）
  T2: 二次 bootstrap / sync 严格幂等（+0 新建, ~0 更新）
  T3: 显式 update 自动追踪远端新提交并更新 lockfile SHA
  T4: Fail-Closed 保护（上游删改白名单路径时，拒绝覆盖既有软链并返回非零 + 输出回滚命令）
  T5: 断网降级 + 同名实体目录保护 + 公司 Profile 隔离（不带 --profile 零公司路径、带 --profile 精准隔离 code-.claude）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ENGINE = REPO_ROOT / "scripts" / "ai_skill.py"


def _git(args: list[str], cwd: Path) -> None:
    r = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        },
    )
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stdout}\n{r.stderr}")


def _init_mock_upstream(root: Path, name: str, skill_rel_paths: list[str]) -> tuple[Path, Path]:
    """创建 bare 远端 + 可提交更新的 work 仓，返回 (bare_dir, work_dir)。"""
    bare = root / f"{name}.git"
    work = root / f"{name}-work"
    bare.mkdir(parents=True)
    work.mkdir(parents=True)
    _git(["init", "--bare", "-b", "main"], bare)
    _git(["init", "-b", "main"], work)
    for rel in skill_rel_paths:
        sd = work / "skills" / rel
        sd.mkdir(parents=True, exist_ok=True)
        (sd / "SKILL.md").write_text(
            f"---\nname: {sd.name}\ndescription: mock {sd.name}\n---\n\nbody v1\n",
            encoding="utf-8",
        )
    _git(["add", "."], work)
    _git(["commit", "-m", "init mock skills"], work)
    _git(["remote", "add", "origin", str(bare)], work)
    _git(["push", "-u", "origin", "main"], work)
    return bare, work


class TestAiSkillEngine(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="ai-skill-test-")
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        # 模拟本机已装 dsh、claude 两个客户端根目录
        (self.home / ".dsh").mkdir()
        (self.home / ".claude").mkdir()

        # 构造模拟外部远端（mattpocock 带 2 项白名单 + 1 项非白名单；superpowers 带 1 项）
        self.mp_bare, self.mp_work = _init_mock_upstream(
            self.tmp, "mattpocock", ["productivity/grilling", "engineering/tdd", "misc/noise-skill"]
        )
        self.sp_bare, self.sp_work = _init_mock_upstream(self.tmp, "superpowers", ["brainstorming"])

        self.manifest = self.tmp / "manifest.json"
        self.manifest.write_text(
            json.dumps(
                {
                    "version": 1,
                    "cache_dir": "~/.agents/upstreams",
                    "lock_file": "~/.agents/.upstreams-lock.json",
                    "stale_warning_days": 14,
                    "local_sources": [
                        {
                            "id": "pstack",
                            "label": "pstack",
                            "path": "pstack/skills",
                            "priority": 30,
                            "pointer": "~/.agents/pstack/skills",
                        },
                        {
                            "id": "personal-portable",
                            "label": "portable",
                            "path": "personal/skills",
                            "priority": 40,
                            "optional": True,
                        },
                        {
                            "id": "home-personal",
                            "label": "home",
                            "path": "~/.agents/skills",
                            "priority": 50,
                            "optional": True,
                            "skip_symlinks": True,
                        },
                    ],
                    "upstreams": [
                        {
                            "id": "mattpocock-skills",
                            "label": "mp",
                            "role": "runtime",
                            "url": str(self.mp_bare),
                            "branch": "main",
                            "clone_mode": "shallow",
                            "skills_subdir": "skills",
                            "legacy_path": "~/.agents/mattpocock-skills",
                            "priority": 20,
                            "allowlist": ["productivity/grilling", "engineering/tdd"],
                        },
                        {
                            "id": "superpowers",
                            "label": "sp",
                            "role": "runtime",
                            "url": str(self.sp_bare),
                            "branch": "main",
                            "clone_mode": "shallow",
                            "skills_subdir": "skills",
                            "legacy_path": "~/.agents/superpowers",
                            "priority": 10,
                        },
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, *args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(self.home),
        }
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(ENGINE), *args, "--manifest", str(self.manifest)],
            env=env,
            capture_output=True,
            text=True,
        )

    def test_t1_t2_t3_bootstrap_idempotent_and_update(self) -> None:
        # T1: 首次新机一键自举
        r1 = self._run("bootstrap")
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        dsh_skills = self.home / ".dsh" / "skills"
        self.assertTrue((dsh_skills / "wuan-mode" / "SKILL.md").is_file())
        self.assertTrue((dsh_skills / "ask-wuan" / "SKILL.md").is_file())
        self.assertTrue((dsh_skills / "bro" / "SKILL.md").is_file())
        self.assertTrue((dsh_skills / "vibehub" / "SKILL.md").is_file())
        self.assertTrue((dsh_skills / "grilling" / "SKILL.md").is_file())
        self.assertTrue((dsh_skills / "tdd" / "SKILL.md").is_file())
        self.assertTrue((dsh_skills / "brainstorming" / "SKILL.md").is_file())
        # 白名单外的 misc/noise-skill 不得泄漏
        self.assertFalse((dsh_skills / "noise-skill").exists())

        # audit 必须返回 0
        ra = self._run("audit")
        self.assertEqual(ra.returncode, 0, ra.stdout + ra.stderr)

        # lockfile 已落盘
        lock = json.loads((self.home / ".agents" / ".upstreams-lock.json").read_text(encoding="utf-8"))
        old_sha = lock["upstreams"]["mattpocock-skills"]["sha"]
        self.assertTrue(old_sha)

        # T2: 二次重跑严格幂等
        r2 = self._run("bootstrap")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("+0 新建, ~0 更新", r2.stdout)

        # T3: 远端推新提交后 update 自动拉新并推进 lockfile SHA
        (self.mp_work / "skills" / "productivity" / "grilling" / "SKILL.md").write_text(
            "---\nname: grilling\ndescription: mock grilling v2\n---\n\nbody v2\n",
            encoding="utf-8",
        )
        _git(["add", "."], self.mp_work)
        _git(["commit", "-m", "update grilling to v2"], self.mp_work)
        _git(["push", "origin", "main"], self.mp_work)

        ru = self._run("update")
        self.assertEqual(ru.returncode, 0, ru.stdout + ru.stderr)
        new_lock = json.loads((self.home / ".agents" / ".upstreams-lock.json").read_text(encoding="utf-8"))
        self.assertNotEqual(old_sha, new_lock["upstreams"]["mattpocock-skills"]["sha"])
        self.assertIn("body v2", (dsh_skills / "grilling" / "SKILL.md").read_text(encoding="utf-8"))

    def test_t4_fail_closed_on_upstream_allowlist_break(self) -> None:
        self.assertEqual(self._run("bootstrap").returncode, 0)
        dsh_skills = self.home / ".dsh" / "skills"
        self.assertTrue((dsh_skills / "tdd").is_symlink())

        # 模拟上游把白名单项 productivity/grilling 删掉并推送
        (self.mp_work / "skills" / "productivity" / "grilling" / "SKILL.md").unlink()
        _git(["add", "-A"], self.mp_work)
        _git(["commit", "-m", "remove grilling"], self.mp_work)
        _git(["push", "origin", "main"], self.mp_work)

        ru = self._run("update")
        self.assertNotEqual(ru.returncode, 0, "上游白名单缺件必须返回非零")
        self.assertIn("FAIL-CLOSED", ru.stderr)
        self.assertIn("reset --hard", ru.stderr)
        # 既有其他有效软链未遭破坏
        self.assertTrue((dsh_skills / "wuan-mode" / "SKILL.md").is_file())
        self.assertTrue((dsh_skills / "tdd" / "SKILL.md").is_file())

    def test_t5_offline_degradation_entity_guard_and_company_profile(self) -> None:
        # 预放一个同名实体目录，断言绝不被覆盖
        real_keep = self.home / ".dsh" / "skills" / "vibehub"
        real_keep.mkdir(parents=True)
        (real_keep / "SKILL.md").write_text("USER LOCAL ENTITY", encoding="utf-8")

        # 修改 manifest 让 mattpocock URL 指向不可达路径，模拟断网/防火墙失败
        m = json.loads(self.manifest.read_text(encoding="utf-8"))
        m["upstreams"][0]["url"] = str(self.tmp / "nonexistent-remote.git")
        self.manifest.write_text(json.dumps(m), encoding="utf-8")

        r = self._run("bootstrap")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # 断网外部源跳过并提示，但仓内自带技能依然完整铺平
        self.assertIn("跳过实体=1", r.stdout)
        self.assertEqual((real_keep / "SKILL.md").read_text(encoding="utf-8"), "USER LOCAL ENTITY")
        self.assertTrue((self.home / ".dsh" / "skills" / "wuan-mode" / "SKILL.md").is_file())
        self.assertTrue((self.home / ".dsh" / "skills" / "ask-wuan" / "SKILL.md").is_file())
        # 不带公司 profile 时绝不出现公司强绑定技能
        self.assertFalse((self.home / ".dsh" / "skills" / "baoxiao").exists())

        # 构造模拟公司 Profile 与独立 code-.claude 目录，验证精准隔离投递
        ws_src = self.tmp / "company-ws-skills"
        (ws_src / "ws-only-skill").mkdir(parents=True)
        (ws_src / "ws-only-skill" / "SKILL.md").write_text("---\nname: ws-only-skill\n---\n")
        code_claude = self.tmp / "code-claude-skills"
        (code_claude / "keep-existing").mkdir(parents=True)
        (code_claude / "keep-existing" / "hosts.conf").write_text("KEEP", encoding="utf-8")

        prof = self.tmp / "company-profile.json"
        prof.write_text(
            json.dumps(
                {
                    "name": "mock-company",
                    "local_sources": [
                        {"id": "fabu-personal", "path": "company/fabu/personal", "priority": 55},
                        {"id": "fabu-workspace", "path": str(ws_src), "priority": 60},
                    ],
                    "extra_targets": [
                        {"label": "code-.claude", "path": str(code_claude), "source_ids": ["fabu-workspace"]}
                    ],
                }
            ),
            encoding="utf-8",
        )
        rp = self._run("bootstrap", "--profile", str(prof), "--offline")
        self.assertEqual(rp.returncode, 0, rp.stdout + rp.stderr)
        # 全局 Agent 拿到公司技能
        self.assertTrue((self.home / ".dsh" / "skills" / "baoxiao" / "SKILL.md").is_file())
        self.assertTrue((self.home / ".dsh" / "skills" / "ws-only-skill" / "SKILL.md").is_file())
        # code-.claude 仅收工作区技能，绝不混入个人/pstack/不删原有实体
        self.assertTrue((code_claude / "ws-only-skill" / "SKILL.md").is_file())
        self.assertFalse((code_claude / "wuan-mode").exists())
        self.assertFalse((code_claude / "baoxiao").exists())
        self.assertEqual((code_claude / "keep-existing" / "hosts.conf").read_text(encoding="utf-8"), "KEEP")


if __name__ == "__main__":
    unittest.main()
