#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隔离虚拟 $HOME 沙箱 5 场景端到端回归测试（纯 stdlib unittest，离线可复跑）。

覆盖场景：
  T1: 新机首次 bootstrap（仅靠 ai-skill + 模拟 bare 远端，自动浅克隆、校验、铺链、audit=0）
  T2: 二次 bootstrap / sync 严格幂等（+0 新建, ~0 更新）
  T3: 显式 update 自动追踪远端新提交并更新 lockfile SHA
  T4: Fail-Closed 保护（上游删改白名单路径时，拒绝覆盖既有软链并返回非零 + 输出回滚命令）
  T5: 断网降级 + 同名实体目录保护 + 公司 Profile 隔离（不带 --profile 零公司路径、带 --profile 精准隔离 code-.claude）
  T6: 独占全局机 + 共享账号隔离机双回执写盘与无参 self-update 精准复现（共享全局 HOME 零污染）
  T7: ai-skill 自身远端推进新提交（manifest 新增白名单项 + 引擎打印新版标记）→ self-update 自动 pull + os.execv 重入一次铺到位
  T8: ai-skill 本地工作区有未提交改动（脏仓）→ self-update 跳过自身 pull 保留改动、继续更新外部源与软链
  T9: 无回执 + 存在 <home>/users/ 共享账号特征目录 → self-update Fail-Closed 停机报错且零文件写入
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ENGINE = REPO_ROOT / "scripts" / "ai_skill.py"
IS_WINDOWS = sys.platform == "win32"


def _is_link(p: Path) -> bool:
    """symlink 与 Windows junction 统一判为链接（与引擎 _is_link 对齐）。"""
    if p.is_symlink():
        return True
    if IS_WINDOWS:
        import stat

        try:
            return bool(p.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        except OSError:
            return False
    return False


def _git(args: list[str], cwd: Path) -> None:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_TERMINAL_PROMPT": "0",
    }
    for var in ("SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "SystemDrive", "USERPROFILE", "HOME"):
        val = os.environ.get(var)
        if val is not None:
            env[var] = val
    r = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stdout}\n{r.stderr}")


def _subprocess_env(home: Path, *, ceiling_dirs: list[Path] | None = None) -> dict[str, str]:
    """子进程环境保持白名单隔离：GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE/PYTHONPATH 等
    父进程注入会让测试的 git clone/pull 与 import 静默改道（已实证），必须剥离；
    PYTHONIOENCODING 保证 Windows GBK 管道下子进程输出不炸编码；
    AI_SKILL_CEILING_DIRS 封死向上查找回执的沙箱边界，阻断 Temp 子树穿透宿主真实 HOME。"""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "PYTHONIOENCODING": "utf-8",
    }
    if ceiling_dirs:
        env["AI_SKILL_CEILING_DIRS"] = os.pathsep.join(str(p) for p in ceiling_dirs)
    for var in ("SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "SystemDrive", "USERPROFILE"):
        val = os.environ.get(var)
        if val is not None:
            env[var] = val
    return env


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
        env = _subprocess_env(self.home, ceiling_dirs=[self.tmp])
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(ENGINE), *args, "--manifest", str(self.manifest)],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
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

        # T3: 远端推新提交后 update 自动拉新并推进 lockfile SHA（用未被 pstack 覆写的 engineering/tdd 验透传，并验证 pstack 优先级覆写 grilling）
        (self.mp_work / "skills" / "engineering" / "tdd" / "SKILL.md").write_text(
            "---\nname: tdd\ndescription: mock tdd v2\n---\n\nbody v2\n",
            encoding="utf-8",
        )
        _git(["add", "."], self.mp_work)
        _git(["commit", "-m", "update tdd to v2"], self.mp_work)
        _git(["push", "origin", "main"], self.mp_work)

        ru = self._run("update")
        self.assertEqual(ru.returncode, 0, ru.stdout + ru.stderr)
        new_lock = json.loads((self.home / ".agents" / ".upstreams-lock.json").read_text(encoding="utf-8"))
        self.assertNotEqual(old_sha, new_lock["upstreams"]["mattpocock-skills"]["sha"])
        self.assertIn("body v2", (dsh_skills / "tdd" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("pstack", (dsh_skills / "grilling" / "SKILL.md").read_text(encoding="utf-8"))

    def test_t4_fail_closed_on_upstream_allowlist_break(self) -> None:
        self.assertEqual(self._run("bootstrap").returncode, 0)
        dsh_skills = self.home / ".dsh" / "skills"
        self.assertTrue(_is_link(dsh_skills / "tdd"))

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

    def _create_mock_ai_skill_repo(self) -> tuple[Path, Path, Path]:
        """构造 bare 远端 + 作者开发仓 + 目标机克隆仓，用于真实测试 self-update / re-exec / 脏仓。"""
        bare = self.tmp / "ai-skill-remote.git"
        author = self.tmp / "ai-skill-author"
        installed = self.tmp / "ai-skill-installed"
        bare.mkdir()
        author.mkdir()
        _git(["init", "--bare", "-b", "main"], bare)
        _git(["init", "-b", "main"], author)

        # 复制真实 scripts/ai_skill.py + 最小 pstack 技能 + 指向 mock 外部远端的 manifest.json
        (author / "scripts").mkdir()
        shutil.copy2(ENGINE, author / "scripts" / "ai_skill.py")
        (author / "pstack" / "skills" / "wuan-mode").mkdir(parents=True)
        (author / "pstack" / "skills" / "wuan-mode" / "SKILL.md").write_text(
            "---\nname: wuan-mode\ndescription: mock\ndisable-model-invocation: true\n---\n",
            encoding="utf-8",
        )
        (author / "manifest.json").write_text(self.manifest.read_text(encoding="utf-8"), encoding="utf-8")
        _git(["add", "."], author)
        _git(["commit", "-m", "init mock ai-skill"], author)
        _git(["remote", "add", "origin", str(bare)], author)
        _git(["push", "-u", "origin", "main"], author)

        _git(["clone", "--depth", "1", str(bare), str(installed)], self.tmp)
        return bare, author, installed

    def test_t6_receipt_discovery_shared_workspace_and_global_mode(self) -> None:
        # 模拟共享账号 /tmp/.../shared-home，含 users/wuan/workspace
        shared_home = self.tmp / "shared-home"
        ws = shared_home / "users" / "wuan" / "workspace"
        subproj = ws / "psa-pipeline"
        subproj.mkdir(parents=True)
        (shared_home / ".claude" / "skills").mkdir(parents=True)
        (shared_home / ".claude" / "skills" / "colleague-skill").mkdir()

        # 以工作区隔离模式 bootstrap（HOME=ws, --no-superpowers, --no-prune）
        env_ws = _subprocess_env(ws, ceiling_dirs=[self.tmp])
        r_boot = subprocess.run(
            [
                sys.executable,
                str(ENGINE),
                "bootstrap",
                "--manifest",
                str(self.manifest),
                "--agents",
                "claude,codex,cursor,agents-home",
                "--create-missing",
                "--no-superpowers",
                "--no-prune",
            ],
            env=env_ws,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(r_boot.returncode, 0, r_boot.stdout + r_boot.stderr)
        receipt_path = ws / ".agents" / ".ai-skill-install.json"
        self.assertTrue(receipt_path.is_file())
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual(receipt["mode"], "workspace-isolated")
        self.assertTrue(receipt["no_superpowers"])
        self.assertTrue(receipt["no_prune"])

        # 在子项目目录中、系统 HOME 仍是共享账号 shared_home，跑无参 self-update（离线跳过自身 pull）
        env_shared = _subprocess_env(shared_home, ceiling_dirs=[self.tmp])
        r_su = subprocess.run(
            [
                sys.executable,
                str(ENGINE),
                "self-update",
                "--manifest",
                str(self.manifest),
                "--cwd",
                str(subproj),
                "--offline",
            ],
            env=env_shared,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(r_su.returncode, 0, r_su.stdout + r_su.stderr)
        self.assertIn("mode=workspace-isolated", r_su.stdout)
        # 断言共享目录完全零污染（没把 wuan-mode 铺进 shared_home/.claude/skills）
        self.assertFalse((shared_home / ".claude" / "skills" / "wuan-mode").exists())
        self.assertTrue((ws / ".claude" / "skills" / "wuan-mode" / "SKILL.md").is_file())
        self.assertFalse((ws / ".claude" / "skills" / "brainstorming").exists())

    def test_t7_self_update_reexec_picks_up_new_manifest_and_code(self) -> None:
        _, author, installed = self._create_mock_ai_skill_repo()
        eng = installed / "scripts" / "ai_skill.py"
        env = _subprocess_env(self.home, ceiling_dirs=[self.tmp])

        # 先 bootstrap 落回执
        rb = subprocess.run(
            [sys.executable, str(eng), "bootstrap"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(rb.returncode, 0, rb.stdout + rb.stderr)
        self.assertFalse((self.home / ".dsh" / "skills" / "noise-skill").exists())

        # 远端 ai-skill 推送新提交：1) manifest 白名单新增 misc/noise-skill；2) ai_skill.py 增加新版本输出标记
        m = json.loads((author / "manifest.json").read_text(encoding="utf-8"))
        m["upstreams"][0]["allowlist"].append("misc/noise-skill")
        (author / "manifest.json").write_text(json.dumps(m, indent=2), encoding="utf-8")
        old_code = (author / "scripts" / "ai_skill.py").read_text(encoding="utf-8")
        new_code = old_code.replace(
            'print(f"=== ai-skill self-update',
            'print("REEXEC_NEW_ENGINE_V2_ACTIVE")\n    print(f"=== ai-skill self-update',
            1,
        )
        (author / "scripts" / "ai_skill.py").write_text(new_code, encoding="utf-8")
        _git(["add", "."], author)
        _git(["commit", "-m", "v2 add noise-skill and reexec marker"], author)
        _git(["push", "origin", "main"], author)

        # 单次无参 self-update 必须拉新 + re-exec 新引擎 + 一次把 noise-skill 铺到位
        rsu = subprocess.run(
            [sys.executable, str(eng), "self-update", "--cwd", str(self.home)],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(rsu.returncode, 0, rsu.stdout + rsu.stderr)
        self.assertIn("[RE-EXEC]", rsu.stdout)
        self.assertIn("REEXEC_NEW_ENGINE_V2_ACTIVE", rsu.stdout)
        self.assertTrue((self.home / ".dsh" / "skills" / "noise-skill" / "SKILL.md").is_file())

    def test_t8_dirty_ai_skill_skips_self_pull_and_keeps_local_edits(self) -> None:
        _, author, installed = self._create_mock_ai_skill_repo()
        eng = installed / "scripts" / "ai_skill.py"
        env = _subprocess_env(self.home, ceiling_dirs=[self.tmp])
        self.assertEqual(
            subprocess.run(
                [sys.executable, str(eng), "bootstrap"],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            ).returncode,
            0,
        )

        # 在本地 installed 仓制造未提交改动，同时远端外部源 mattpocock 推送新版本
        dirty_file = installed / "pstack" / "skills" / "wuan-mode" / "SKILL.md"
        dirty_file.write_text("---\nname: wuan-mode\ndescription: local wip\n---\nLOCAL_WIP_KEEP\n", encoding="utf-8")
        (self.mp_work / "skills" / "productivity" / "grilling" / "SKILL.md").write_text(
            "---\nname: grilling\ndescription: v3\n---\nGRILLING_V3\n", encoding="utf-8"
        )
        _git(["add", "."], self.mp_work)
        _git(["commit", "-m", "grilling v3"], self.mp_work)
        _git(["push", "origin", "main"], self.mp_work)

        rsu = subprocess.run(
            [sys.executable, str(eng), "self-update", "--cwd", str(self.home)],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(rsu.returncode, 0, rsu.stdout + rsu.stderr)
        self.assertIn("存在未提交改动", rsu.stdout)
        # 本地未提交改动 100% 保留，且外部源已照常更新到 v3
        self.assertIn("LOCAL_WIP_KEEP", dirty_file.read_text(encoding="utf-8"))
        self.assertIn("GRILLING_V3", (self.home / ".dsh" / "skills" / "grilling" / "SKILL.md").read_text(encoding="utf-8"))

    def test_t9_missing_receipt_on_shared_account_fails_closed(self) -> None:
        # 通过 AI_SKILL_CEILING_DIRS 将祖先回执查找封死在沙箱根 self.tmp 内，
        # 无论 Windows Temp 是否在 %USERPROFILE% 子树，都不可能穿透命中真实回执，全平台必跑。
        shared_home = self.tmp / "shared-no-receipt"
        (shared_home / "users" / "colleague").mkdir(parents=True)
        outside = self.tmp / "random-tmp-dir"
        outside.mkdir()

        env = _subprocess_env(shared_home, ceiling_dirs=[self.tmp])
        rsu = subprocess.run(
            [sys.executable, str(ENGINE), "self-update", "--cwd", str(outside)],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertNotEqual(rsu.returncode, 0)
        self.assertIn("FAIL-CLOSED", rsu.stderr)
        self.assertIn("共享账号", rsu.stderr)
        # 严禁往共享全局 HOME 写任何东西
        self.assertFalse((shared_home / ".agents").exists())
        self.assertFalse((shared_home / ".claude").exists())

    def test_t10_ceiling_boundary_cross_root_and_mode_purity(self) -> None:
        # 1) 天花板防劫持：即使沙箱外祖先（模拟 %USERPROFILE%）存在真实回执，也严禁穿透命中
        host_like = self.tmp / "host-profile"
        (host_like / ".agents").mkdir(parents=True)
        (host_like / ".agents" / ".ai-skill-install.json").write_text('{"version":1}', encoding="utf-8")
        sandbox_root = host_like / "AppData" / "Local" / "Temp" / "sandbox"
        sub_cwd = sandbox_root / "proj"
        sub_cwd.mkdir(parents=True)
        shared_home = self.tmp / "shared-ceiling"
        (shared_home / "users" / "colleague").mkdir(parents=True)

        env_ceil = _subprocess_env(shared_home, ceiling_dirs=[sandbox_root])
        r_ceil = subprocess.run(
            [sys.executable, str(ENGINE), "self-update", "--cwd", str(sub_cwd), "--offline", "--dry-run"],
            env=env_ceil,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertNotEqual(r_ceil.returncode, 0)
        self.assertIn("FAIL-CLOSED", r_ceil.stderr)

        # 2) extra_env 覆盖生效 + 跨独立根目录/盘符拓扑（cwd 在 vol-d，user_home 在 vol-c）
        user_home = self.tmp / "vol-c" / "Users" / "alice"
        (user_home / ".dsh").mkdir(parents=True)
        vol_d_cwd = self.tmp / "vol-d" / "workspace-repo"
        vol_d_cwd.mkdir(parents=True)
        rb = self._run("bootstrap", extra_env={"HOME": str(user_home)})
        self.assertEqual(rb.returncode, 0, rb.stdout + rb.stderr)
        self.assertTrue((user_home / ".agents" / ".ai-skill-install.json").is_file())

        r_cross = subprocess.run(
            [
                sys.executable,
                str(ENGINE),
                "self-update",
                "--manifest",
                str(self.manifest),
                "--cwd",
                str(vol_d_cwd),
                "--offline",
            ],
            env=_subprocess_env(user_home, ceiling_dirs=[self.tmp]),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(r_cross.returncode, 0, r_cross.stdout + r_cross.stderr)
        self.assertIn(str(user_home.resolve()), r_cross.stdout)

        # 3) _infer_install_mode 依赖倒置纯函数验证（不受宿主 ~/users 存在与否干扰）
        sys.path.insert(0, str(ENGINE.parent))
        try:
            import ai_skill
        finally:
            sys.path.pop(0)
        sys_home = Path("/Users/alice")
        self.assertEqual(ai_skill._infer_install_mode(Path("/Users/alice/proj"), system_home=sys_home, shared_account=False), "global")
        self.assertEqual(ai_skill._infer_install_mode(Path("/home/alice"), system_home=sys_home, shared_account=False), "global")
        self.assertEqual(ai_skill._infer_install_mode(Path("/Users/alice/proj"), system_home=sys_home, shared_account=True), "workspace-isolated")
        self.assertEqual(ai_skill._infer_install_mode(Path("/home/shared/users/alice/workspace"), system_home=sys_home, shared_account=False), "workspace-isolated")

    def test_t11_local_source_allowlist_and_extra_target_sync(self) -> None:
        # 模拟项目内含多个 skill，但 profile 仅通过 allowlist 暴露指定核心子集，并同步到全局 Agent + extra_targets
        repo_skills = self.tmp / "subrepo" / ".claude" / "skills"
        for name in ("issue-workflow", "issue-analysis", "internal-only"):
            d = repo_skills / name
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {name}\n---\nbody\n", encoding="utf-8")

        extra_claude = self.tmp / "workspace-code" / ".claude" / "skills"
        extra_claude.mkdir(parents=True)

        profile = self.tmp / "profile-allowlist.json"
        profile.write_text(
            json.dumps(
                {
                    "name": "allowlist-test",
                    "local_sources": [
                        {
                            "id": "subrepo-core",
                            "label": "子仓核心套件",
                            "path": str(repo_skills),
                            "priority": 55,
                            "optional": True,
                            "skip_symlinks": True,
                            "allowlist": ["issue-workflow", "issue-analysis", "nonexistent-optional"],
                        }
                    ],
                    "extra_targets": [
                        {
                            "label": "code-.claude",
                            "path": str(extra_claude),
                            "source_ids": ["subrepo-core"],
                            "only_if_exists": True,
                        }
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        r = self._run("bootstrap", "--offline", "--profile", str(profile))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

        # 白名单内同步到位，非白名单严禁同步
        self.assertTrue(_is_link(self.home / ".dsh" / "skills" / "issue-workflow"))
        self.assertTrue(_is_link(self.home / ".dsh" / "skills" / "issue-analysis"))
        self.assertFalse((self.home / ".dsh" / "skills" / "internal-only").exists())

        self.assertTrue(_is_link(extra_claude / "issue-workflow"))
        self.assertTrue(_is_link(extra_claude / "issue-analysis"))
        self.assertFalse((extra_claude / "internal-only").exists())


if __name__ == "__main__":
    unittest.main()
