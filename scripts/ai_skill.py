#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai-skill 单仓驱动统一自举 / 更新 / 同步 / 体检引擎（纯 Python 3 标准库，零外部依赖）。

设计目标：
  - 以后换电脑或换公司，只需 git clone ai-skill 一个仓库，运行 1 条命令即可全自动拉取
    manifest.json 声明的 runtime 外部上游仓、通过白名单校验，并将所有 Skill 纯净软链到本机全部已装 Agent。
  - 默认零公司耦合；公司强绑定技能与工作区权威源通过可选 --profile <company/profile.json> 叠加。
  - Fail-Closed 保护：update 拉取外部源前记录 prev_sha，拉后校验白名单 100% 完整且含有效 SKILL.md，
    校验失败时拒绝破坏既有软链并直接输出 1 行回滚命令；断网或离线时保留既有缓存与软链优雅降级。
  - 实体保护红线：绝不删除或覆盖任何目标目录下的「实体目录」，仅管理软链接。

常用命令：
  python3 scripts/ai_skill.py bootstrap   [--profile company/fabu/profile.json] [--offline] [--dry-run]
  python3 scripts/ai_skill.py self-update [--receipt <path>] [--dry-run] [--offline]
  python3 scripts/ai_skill.py update      [--profile company/fabu/profile.json] [--dry-run]
  python3 scripts/ai_skill.py sync        [--profile company/fabu/profile.json] [--dry-run]
  python3 scripts/ai_skill.py audit       [--profile company/fabu/profile.json]
  python3 scripts/ai_skill.py check-upstream
  python3 scripts/ai_skill.py uninstall   [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import pwd  # Unix 专属；Windows 下由 _real_system_home 回退 Path.home()
except ImportError:  # pragma: no cover - Windows
    pwd = None


SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
DEFAULT_MANIFEST = REPO_ROOT / "manifest.json"
RECEIPT_FILENAME = ".ai-skill-install.json"


@dataclass(frozen=True)
class LocalSourceSpec:
    id: str
    label: str
    raw_path: str
    priority: int
    env: str | None = None
    optional: bool = False
    skip_symlinks: bool = False
    pointer: str | None = None
    allowlist: tuple[str, ...] = ()


@dataclass(frozen=True)
class UpstreamSpec:
    id: str
    label: str
    role: str  # "runtime" | "reference"
    url: str
    branch: str
    clone_mode: str  # "shallow" | "sparse"
    skills_subdir: str
    priority: int = 0
    env: str | None = None
    legacy_path: str | None = None
    allowlist: tuple[str, ...] = ()
    sparse_paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExtraTargetSpec:
    label: str
    raw_path: str
    source_ids: tuple[str, ...]
    only_if_exists: bool = True


@dataclass
class EngineConfig:
    cache_dir: Path
    lock_file: Path
    stale_warning_days: int
    local_sources: list[LocalSourceSpec]
    upstreams: list[UpstreamSpec]
    extra_targets: list[ExtraTargetSpec] = field(default_factory=list)
    observed_extra_roots: list[tuple[str, Path]] = field(default_factory=list)


def _expand_path(raw: str, *, home: Path, repo_root: Path) -> Path:
    if raw.startswith("~/"):
        return home / raw[2:]
    if raw == "~":
        return home
    p = Path(raw)
    return p if p.is_absolute() else (repo_root / p)


def _agent_targets(home: Path) -> list[tuple[str, Path]]:
    return [
        ("magpie", home / ".config" / "magpie" / "library" / "skills"),
        ("claude", home / ".claude" / "skills"),
        ("codex", home / ".codex" / "skills"),
        ("cursor", home / ".cursor" / "skills"),
        ("gemini", home / ".gemini" / "config" / "skills"),
        ("dsh", home / ".dsh" / "skills"),
        ("zcode", home / ".zcode" / "skills"),
        ("cc-switch", home / ".cc-switch" / "skills"),
    ]


def _load_config(manifest_path: Path, profile_path: Path | None, *, home: Path, repo_root: Path) -> EngineConfig:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    local_sources = [
        LocalSourceSpec(
            id=item["id"],
            label=item.get("label", item["id"]),
            raw_path=item["path"],
            priority=int(item.get("priority", 50)),
            env=item.get("env"),
            optional=bool(item.get("optional", False)),
            skip_symlinks=bool(item.get("skip_symlinks", False)),
            pointer=item.get("pointer"),
            allowlist=tuple(item.get("allowlist", [])),
        )
        for item in data.get("local_sources", [])
    ]
    upstreams = [
        UpstreamSpec(
            id=item["id"],
            label=item.get("label", item["id"]),
            role=item.get("role", "runtime"),
            url=item["url"],
            branch=item.get("branch", "main"),
            clone_mode=item.get("clone_mode", "shallow"),
            skills_subdir=item.get("skills_subdir", "skills"),
            priority=int(item.get("priority", 10)),
            env=item.get("env"),
            legacy_path=item.get("legacy_path"),
            allowlist=tuple(item.get("allowlist", [])),
            sparse_paths=tuple(item.get("sparse_paths", [])),
        )
        for item in data.get("upstreams", [])
    ]
    extra_targets: list[ExtraTargetSpec] = []
    observed_extra_roots: list[tuple[str, Path]] = []

    if profile_path is not None:
        pdata = json.loads(profile_path.read_text(encoding="utf-8"))
        for item in pdata.get("local_sources", []):
            local_sources.append(
                LocalSourceSpec(
                    id=item["id"],
                    label=item.get("label", item["id"]),
                    raw_path=item["path"],
                    priority=int(item.get("priority", 60)),
                    env=item.get("env"),
                    optional=bool(item.get("optional", True)),
                    skip_symlinks=bool(item.get("skip_symlinks", False)),
                    pointer=item.get("pointer"),
                    allowlist=tuple(item.get("allowlist", [])),
                )
            )
        for item in pdata.get("extra_targets", []):
            extra_targets.append(
                ExtraTargetSpec(
                    label=item["label"],
                    raw_path=item["path"],
                    source_ids=tuple(item.get("source_ids", [])),
                    only_if_exists=bool(item.get("only_if_exists", True)),
                )
            )
        for item in pdata.get("observed_extra_roots", []):
            observed_extra_roots.append(
                (item["label"], _expand_path(item["path"], home=home, repo_root=repo_root))
            )

    return EngineConfig(
        cache_dir=_expand_path(data.get("cache_dir", "~/.agents/upstreams"), home=home, repo_root=repo_root),
        lock_file=_expand_path(data.get("lock_file", "~/.agents/.upstreams-lock.json"), home=home, repo_root=repo_root),
        stale_warning_days=int(data.get("stale_warning_days", 14)),
        local_sources=local_sources,
        upstreams=upstreams,
        extra_targets=extra_targets,
        observed_extra_roots=observed_extra_roots,
    )


def _run_git(args: list[str], *, cwd: Path | None = None, timeout: int = 90) -> tuple[int, str]:
    try:
        r = subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = (r.stdout + "\n" + r.stderr).strip()
        return r.returncode, out
    except subprocess.TimeoutExpired:
        return 124, f"git timeout after {timeout}s: {' '.join(args)}"
    except OSError as exc:
        return 127, str(exc)


def _is_git_repo(p: Path) -> bool:
    return p.is_dir() and (p / ".git").exists()


def _git_head_sha(repo_dir: Path) -> str | None:
    rc, out = _run_git(["rev-parse", "--short", "HEAD"], cwd=repo_dir, timeout=15)
    return out.splitlines()[0].strip() if rc == 0 and out else None


def _git_is_dirty(repo_dir: Path) -> tuple[bool, list[str]]:
    rc, out = _run_git(["status", "--porcelain"], cwd=repo_dir, timeout=15)
    if rc != 0:
        return True, [out]
    lines = [ln for ln in out.splitlines() if ln.strip()]
    return bool(lines), lines


IS_WINDOWS = sys.platform == "win32"
_REPARSE_ATTR = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _is_link(p: Path) -> bool:
    """symlink 与 Windows junction 统一判为链接。"""
    if p.is_symlink():
        return True
    if IS_WINDOWS:
        try:
            return bool(p.stat(follow_symlinks=False).st_file_attributes & _REPARSE_ATTR)
        except OSError:
            return False
    return False


def _read_link_raw(p: Path) -> str:
    raw = os.readlink(p)
    if IS_WINDOWS and raw.startswith("\\\\?\\"):
        raw = raw[4:]
    return raw


def _link_resolved(p: Path) -> Path | None:
    """返回链接的已解析目标；非链接、悬空或解析异常一律返回 None。"""
    if not _is_link(p):
        return None
    try:
        resolved = p.resolve()
        return resolved if resolved.exists() else None
    except OSError:
        return None


def _make_link(src: Path, dst: Path) -> None:
    """创建目录软链；Windows 普通用户无 symlink 权限时退化为目录 junction。"""
    if IS_WINDOWS:
        import _winapi

        _winapi.CreateJunction(str(src), str(dst))
    else:
        dst.symlink_to(src)


def _env_home() -> Path:
    """跨平台取环境 HOME：Unix 看 HOME，Windows 兼容 USERPROFILE（测试沙箱只注入 HOME）。"""
    for var in ("HOME", "USERPROFILE"):
        raw = os.environ.get(var)
        if raw:
            return Path(raw).expanduser()
    return Path.home()


def _parse_ceiling_dirs(raw: str | None = None) -> set[Path]:
    """解析向上查找回执时的天花板目录边界（格式同 GIT_CEILING_DIRECTORIES，按 os.pathsep 分隔）。"""
    val = os.environ.get("AI_SKILL_CEILING_DIRS", "") if raw is None else raw
    out: set[Path] = set()
    for item in val.split(os.pathsep):
        item = item.strip()
        if item:
            out.add(Path(item).expanduser().resolve())
    return out


def _real_system_home() -> Path:
    try:
        if pwd is not None:
            return Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    except (KeyError, OSError):
        pass
    return Path.home().resolve()


def _detect_shared_account(real_home: Path) -> bool:
    if os.environ.get("AI_SKILL_SHARED_ACCOUNT") == "1":
        return True
    users_dir = real_home / "users"
    return users_dir.is_dir()


def _infer_install_mode(
    target_home: Path,
    explicit_mode: str | None = None,
    *,
    system_home: Path | None = None,
    shared_account: bool | None = None,
) -> str:
    if explicit_mode in ("global", "workspace-isolated"):
        return explicit_mode
    resolved_target = target_home.resolve()
    # 大小写必须敏感：macOS 系统根 /Users（大写）与共享账号特征目录 <home>/users（小写）
    # 正是靠大小写区分；lowercase 会把 /Users/<user>/proj 全部误判成 workspace-isolated。
    # Windows 标准 C:\Users\<name> 在同一敏感比较下同样正确。
    if resolved_target.name == "workspace" or (
        resolved_target.parent.name != "Users" and resolved_target.parent.parent.name == "users"
    ):
        return "workspace-isolated"
    try:
        sys_home = system_home.resolve() if system_home is not None else _real_system_home()
        is_shared = (
            shared_account
            if shared_account is not None
            else _detect_shared_account(sys_home)
        )
        if resolved_target != sys_home and (
            is_shared or "users" in resolved_target.parts
        ):
            return "workspace-isolated"
    except OSError:
        pass
    return "global"


def _write_install_receipt(
    *,
    target_home: Path,
    repo_root: Path,
    profile_path: Path | None,
    explicit_agents: set[str] | None,
    create_missing: bool,
    disabled_ids: set[str],
    prune_broken: bool,
    mode: str | None,
    dry_run: bool,
) -> Path:
    receipt_path = target_home / ".agents" / RECEIPT_FILENAME
    profile_val: str | None = None
    if profile_path is not None:
        try:
            profile_val = str(profile_path.resolve().relative_to(repo_root.resolve()))
        except ValueError:
            profile_val = str(profile_path.resolve())
    payload = {
        "version": 1,
        "mode": _infer_install_mode(target_home, mode),
        "repo_path": str(repo_root.resolve()),
        "target_home": str(target_home.resolve()),
        "profile": profile_val,
        "agents": sorted(explicit_agents) if explicit_agents is not None else None,
        "create_missing": create_missing,
        "no_superpowers": "superpowers" in disabled_ids,
        "no_mattpocock": "mattpocock-skills" in disabled_ids,
        "no_pstack": "pstack" in disabled_ids,
        "no_prune": not prune_broken,
        "installed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if dry_run:
        print(f"  [RECEIPT DRY] {receipt_path} (mode={payload['mode']})")
        return receipt_path
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return receipt_path


def _discover_receipt(
    *,
    explicit_receipt: Path | None,
    cwd: Path,
    env_home: Path,
    ceiling_dirs: set[Path] | None = None,
) -> tuple[Path | None, dict[str, Any] | None, str | None]:
    """按确定性顺序查找本机安装回执：
      1. 显式 --receipt
      2. 从 cwd 逐级向上查找 <dir>/.agents/.ai-skill-install.json（遇 ceiling_dirs 或 Path.anchor 即止）
      3. 回落查找 env_home/.agents/.ai-skill-install.json
      4. 均未命中时 Fail-Closed（特别是检测到共享账号 <home>/users/ 时严禁盲写全局 HOME）。
    """
    if explicit_receipt is not None:
        rp = explicit_receipt.expanduser().resolve()
        if not rp.is_file():
            return None, None, f"[FAIL-CLOSED] 指定的回执文件不存在: {rp}"
        try:
            return rp, json.loads(rp.read_text(encoding="utf-8")), None
        except (OSError, json.JSONDecodeError) as exc:
            return None, None, f"[FAIL-CLOSED] 无法解析回执文件 {rp}: {exc}"

    ceilings = _parse_ceiling_dirs() if ceiling_dirs is None else {p.resolve() for p in ceiling_dirs}
    cur = cwd.resolve()
    searched: list[str] = []
    for parent in (cur, *cur.parents):
        if parent in ceilings:
            break
        cand = parent / ".agents" / RECEIPT_FILENAME
        searched.append(str(cand))
        if cand.is_file():
            try:
                return cand, json.loads(cand.read_text(encoding="utf-8")), None
            except (OSError, json.JSONDecodeError) as exc:
                return None, None, f"[FAIL-CLOSED] 回执文件损坏 {cand}: {exc}"

    home_cand = env_home.resolve() / ".agents" / RECEIPT_FILENAME
    if str(home_cand) not in searched:
        searched.append(str(home_cand))
        if home_cand.is_file():
            try:
                return home_cand, json.loads(home_cand.read_text(encoding="utf-8")), None
            except (OSError, json.JSONDecodeError) as exc:
                return None, None, f"[FAIL-CLOSED] 回执文件损坏 {home_cand}: {exc}"

    if _detect_shared_account(env_home.resolve()):
        return (
            None,
            None,
            "[FAIL-CLOSED] 检测到多人共享账号目录特征（存在 "
            f"{env_home / 'users'}），且当前工作目录 {cur} 向上及全局目录均未找到 {RECEIPT_FILENAME}。\n"
            "  为防止误写团队共享全局目录，已中止自动更新。\n"
            "  请切回个人工作区后重试，或显式传入回执路径：\n"
            f"    python3 {REPO_ROOT / 'scripts' / 'ai_skill.py'} self-update --receipt <个人工作区>/.agents/{RECEIPT_FILENAME}",
        )

    return (
        None,
        None,
        f"[FAIL-CLOSED] 未找到本机安装回执 {RECEIPT_FILENAME}（已查 {cur} 向上及 {home_cand}）。\n"
        "  请先执行一次 bootstrap 生成本机回执，或通过 --receipt 显式指定回执路径：\n"
        f"    python3 {REPO_ROOT / 'scripts' / 'ai_skill.py'} bootstrap",
    )


def _resolve_local_source_path(spec: LocalSourceSpec, *, home: Path, repo_root: Path) -> Path:
    if spec.env and os.environ.get(spec.env):
        return _expand_path(os.environ[spec.env], home=home, repo_root=repo_root)
    return _expand_path(spec.raw_path, home=home, repo_root=repo_root)


def _resolve_upstream_repo_and_skills(
    spec: UpstreamSpec, *, cache_dir: Path, home: Path, repo_root: Path
) -> tuple[Path | None, Path | None, bool]:
    """返回 (git_repo_dir, skills_root_dir, is_env_override)。

    查找优先级：
      1. 环境变量覆盖（直接指 skills 目录或 repo 根目录）；
      2. 标准缓存目录 ~/.agents/upstreams/<id>；
      3. 旧机兼容路径 legacy_path（若已存在且可用，免重复克隆）；
      4. 未就绪时返回默认落盘位置 (cache_dir/<id>, None, False)。
    """
    if spec.env and os.environ.get(spec.env):
        env_p = _expand_path(os.environ[spec.env], home=home, repo_root=repo_root)
        if _is_git_repo(env_p):
            return env_p, env_p / spec.skills_subdir, True
        return None, env_p, True

    std_repo = cache_dir / spec.id
    if std_repo.exists():
        resolved = std_repo.resolve()
        return resolved, resolved / spec.skills_subdir, False

    if spec.legacy_path:
        leg = _expand_path(spec.legacy_path, home=home, repo_root=repo_root)
        if leg.exists():
            resolved = leg.resolve()
            if _is_git_repo(resolved):
                return resolved, resolved / spec.skills_subdir, False
            if (resolved / spec.skills_subdir).is_dir():
                return None, resolved / spec.skills_subdir, False

    return std_repo, None, False


def _validate_skill_md(skill_dir: Path) -> tuple[bool, str]:
    sf = skill_dir / "SKILL.md"
    if not sf.is_file():
        return False, "缺少 SKILL.md"
    try:
        txt = sf.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return False, f"无法读取 SKILL.md: {exc}"
    if not re.match(r"^---\s*\n.*?\n---", txt, re.S):
        return False, "SKILL.md 缺少合法 YAML frontmatter"
    return True, ""


def _scan_skills_flat(
    root: Path,
    *,
    skip_symlinks: bool,
    allowlist: tuple[str, ...] = (),
) -> dict[str, Path]:
    out: dict[str, Path] = {}
    if not root.is_dir():
        return out
    if allowlist:
        for rel in allowlist:
            p = root / rel
            if not p.is_dir():
                continue
            if skip_symlinks and _is_link(p):
                continue
            if (p / "SKILL.md").is_file():
                out[p.name] = p.resolve()
        return out
    for p in sorted(root.iterdir(), key=lambda x: x.name):
        if p.name.startswith(".") or not p.is_dir():
            continue
        if skip_symlinks and _is_link(p):
            continue
        if (p / "SKILL.md").is_file():
            out[p.name] = p.resolve()
    return out


def _scan_and_validate_upstream(
    spec: UpstreamSpec, skills_root: Path
) -> tuple[dict[str, Path], list[str]]:
    """扫描外部源技能并执行白名单 Fail-Closed 校验。返回 (skills, errors)。"""
    errors: list[str] = []
    out: dict[str, Path] = {}
    if not skills_root.is_dir():
        return out, [f"skills 目录不存在: {skills_root}"]

    if spec.allowlist:
        for rel in spec.allowlist:
            cand = skills_root / rel
            ok, reason = _validate_skill_md(cand)
            if not ok:
                errors.append(f"白名单缺件/非法 [{rel}]: {reason}")
            else:
                out[cand.name] = cand.resolve()
        return out, errors

    out = _scan_skills_flat(skills_root, skip_symlinks=False)
    if not out:
        errors.append(f"未在 {skills_root} 扫描到任何有效 SKILL.md")
    return out, errors


def _clone_upstream(spec: UpstreamSpec, target_repo: Path, *, dry_run: bool) -> tuple[bool, str]:
    if dry_run:
        return True, f"[CLONE DRY] {spec.url} ({spec.clone_mode}) -> {target_repo}"
    target_repo.parent.mkdir(parents=True, exist_ok=True)
    if spec.clone_mode == "sparse" and spec.sparse_paths:
        rc, out = _run_git(
            [
                "clone",
                "--depth",
                "1",
                "--filter=blob:none",
                "--sparse",
                "--branch",
                spec.branch,
                spec.url,
                str(target_repo),
            ]
        )
        if rc != 0:
            return False, out
        rc2, out2 = _run_git(["sparse-checkout", "set", *spec.sparse_paths], cwd=target_repo)
        return (rc2 == 0), out2
    rc, out = _run_git(
        ["clone", "--depth", "1", "--branch", spec.branch, spec.url, str(target_repo)]
    )
    return (rc == 0), out


def _ensure_pointer(pointer_path: Path, target_path: Path, *, dry_run: bool) -> None:
    resolved_target = target_path.resolve()
    if _link_resolved(pointer_path) == resolved_target:
        return
    if pointer_path.exists() and not _is_link(pointer_path):
        return
    if dry_run:
        print(f"  [POINTER DRY] {pointer_path} -> {resolved_target}")
        return
    pointer_path.parent.mkdir(parents=True, exist_ok=True)
    if _is_link(pointer_path):
        pointer_path.unlink()
    _make_link(resolved_target, pointer_path)


def _ensure_exec_bits(source_dir: Path, *, dry_run: bool) -> None:
    if not source_dir.is_dir():
        return
    for sh in source_dir.rglob("*.sh"):
        if not sh.is_file():
            continue
        mode = sh.stat().st_mode
        if not (mode & stat.S_IXUSR):
            if dry_run:
                print(f"  [CHMOD DRY] +x {sh}")
            else:
                sh.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _load_lock(lock_file: Path) -> dict[str, Any]:
    if not lock_file.is_file():
        return {"upstreams": {}}
    try:
        return json.loads(lock_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"upstreams": {}}


def _save_lock(lock_file: Path, data: dict[str, Any], *, dry_run: bool) -> None:
    if dry_run:
        return
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock_file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _should_manage_agent(
    label: str, target_dir: Path, *, explicit_set: set[str] | None, create_missing: bool
) -> bool:
    if explicit_set is not None:
        return label in explicit_set
    if create_missing:
        return True
    if target_dir.exists() or target_dir.parent.exists():
        return True
    if label in ("gemini", "magpie") and target_dir.parent.parent.exists():
        return True
    return False


def _sync_target(
    label: str,
    target_dir: Path,
    desired: dict[str, Path],
    *,
    dry_run: bool,
    prune_broken: bool,
) -> dict[str, int]:
    stats = {"created": 0, "updated": 0, "unchanged": 0, "skipped_real": 0, "pruned": 0}
    if not target_dir.exists():
        if dry_run:
            print(f"  [MKDIR DRY] {target_dir}")
        else:
            target_dir.mkdir(parents=True, exist_ok=True)

    if prune_broken and target_dir.is_dir():
        for p in sorted(target_dir.iterdir(), key=lambda x: x.name):
            if _is_link(p) and _link_resolved(p) is None:
                stats["pruned"] += 1
                print(f"  [PRUNE{' DRY' if dry_run else ''}] {label}: {p.name} (broken -> {_read_link_raw(p)})")
                if not dry_run:
                    p.unlink()

    for name, src in sorted(desired.items()):
        dst = target_dir / name
        if dst.exists() and not _is_link(dst) and dst.resolve() == src:
            stats["unchanged"] += 1
            continue
        if _link_resolved(dst) == src:
            stats["unchanged"] += 1
            continue
        if _is_link(dst):
            cur_raw = _read_link_raw(dst)
            stats["updated"] += 1
            if dry_run:
                print(f"  [UPDATE DRY] {label}/{name}: {cur_raw} -> {src}")
            else:
                dst.unlink()
                _make_link(src, dst)
        elif dst.exists():
            stats["skipped_real"] += 1
            print(f"  [SKIP REAL] {label}/{name}: 已存在实体目录 {dst}，未覆盖")
        else:
            stats["created"] += 1
            if dry_run:
                print(f"  [CREATE DRY] {label}/{name} -> {src}")
            else:
                _make_link(src, dst)
    return stats


def _prepare_upstreams(
    cfg: EngineConfig,
    *,
    mode: str,  # "bootstrap" | "update" | "sync" | "audit"
    home: Path,
    repo_root: Path,
    offline: bool,
    disabled_ids: set[str],
    dry_run: bool,
) -> tuple[dict[str, dict[str, Path]], dict[str, dict[str, Any]], list[str]]:
    """准备并校验全部 runtime 外部源。返回 (skills_by_id, status_by_id, fatal_errors)。"""
    lock = _load_lock(cfg.lock_file)
    lock_ups: dict[str, Any] = lock.setdefault("upstreams", {})
    skills_by_id: dict[str, dict[str, Path]] = {}
    status_by_id: dict[str, dict[str, Any]] = {}
    fatal_errors: list[str] = []
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    for spec in cfg.upstreams:
        if spec.role != "runtime" or spec.id in disabled_ids:
            continue

        repo_dir, skills_root, is_env = _resolve_upstream_repo_and_skills(
            spec, cache_dir=cfg.cache_dir, home=home, repo_root=repo_root
        )
        info: dict[str, Any] = {
            "label": spec.label,
            "url": spec.url,
            "repo_dir": str(repo_dir) if repo_dir else None,
            "skills_root": str(skills_root) if skills_root else None,
            "sha": None,
            "state": "unknown",
            "errors": [],
        }

        # 1. 首次克隆（仅 bootstrap / update 且非离线）
        if skills_root is None and repo_dir is not None and not is_env:
            if mode in ("bootstrap", "update") and not offline:
                print(f"  [CLONE] 拉取外部源 {spec.id} ({spec.url}) -> {repo_dir}")
                ok, msg = _clone_upstream(spec, repo_dir, dry_run=dry_run)
                if not ok:
                    info["state"] = "offline_or_clone_failed"
                    info["errors"].append(f"克隆失败（已优雅降级跳过，不破坏本地既有软链）: {msg[:180]}")
                    status_by_id[spec.id] = info
                    print(f"  [WARN] {spec.id}: {info['errors'][-1]}")
                    continue
                if dry_run:
                    info["state"] = "dry_run_clone"
                    status_by_id[spec.id] = info
                    print(f"  {msg}")
                    continue
                skills_root = repo_dir / spec.skills_subdir
                info["skills_root"] = str(skills_root)
                if spec.legacy_path:
                    _ensure_pointer(
                        _expand_path(spec.legacy_path, home=home, repo_root=repo_root),
                        repo_dir,
                        dry_run=dry_run,
                    )
            else:
                info["state"] = "missing"
                info["errors"].append("尚未拉取（联网后运行 bootstrap 即可自动补齐）")
                status_by_id[spec.id] = info
                continue

        # 2. 显式更新（仅 update 模式且是 git 仓且非离线）
        prev_sha = _git_head_sha(repo_dir) if (repo_dir and _is_git_repo(repo_dir)) else None
        if mode == "update" and repo_dir and _is_git_repo(repo_dir) and not offline:
            if dry_run:
                print(f"  [UPDATE DRY] git -C {repo_dir} pull --ff-only (当前 {prev_sha})")
            else:
                rc, out = _run_git(["pull", "--ff-only"], cwd=repo_dir)
                if rc != 0:
                    info["state"] = "pull_failed_kept_old"
                    info["sha"] = prev_sha
                    info["errors"].append(f"git pull 失败，已保留旧版本 {prev_sha}: {out[:160]}")
                    print(f"  [WARN] {spec.id}: {info['errors'][-1]}")
                else:
                    new_sha = _git_head_sha(repo_dir)
                    print(f"  [PULL] {spec.id}: {prev_sha} -> {new_sha} ({out.splitlines()[0] if out else 'ok'})")

        # 3. 扫描并执行 Fail-Closed 白名单完整性校验
        cur_sha = _git_head_sha(repo_dir) if (repo_dir and _is_git_repo(repo_dir)) else None
        info["sha"] = cur_sha
        if skills_root is None:
            info["state"] = "missing"
            status_by_id[spec.id] = info
            continue

        found, val_errors = _scan_and_validate_upstream(spec, skills_root)
        if val_errors:
            info["state"] = "validation_failed"
            info["errors"].extend(val_errors)
            rollback_hint = (
                f"git -C {repo_dir} reset --hard {prev_sha}"
                if (repo_dir and prev_sha and prev_sha != cur_sha)
                else (f"检查上游仓库 {repo_dir} 与 manifest.json allowlist" if repo_dir else "检查白名单路径")
            )
            err_msg = (
                f"[FAIL-CLOSED] 外部源 {spec.id} 校验失败（已阻止向 Agent 铺设残缺软链）：\n"
                + "\n".join(f"    - {e}" for e in val_errors)
                + f"\n    回滚/排查命令: {rollback_hint}"
            )
            fatal_errors.append(err_msg)
            status_by_id[spec.id] = info
            continue

        skills_by_id[spec.id] = found
        info["state"] = "ok"
        info["count"] = len(found)
        status_by_id[spec.id] = info

        if mode in ("bootstrap", "update") and not dry_run and not is_env:
            lock_ups[spec.id] = {
                "sha": cur_sha,
                "repo_dir": str(repo_dir) if repo_dir else None,
                "count": len(found),
                "updated_at": now_iso,
            }

    if mode in ("bootstrap", "update") and not fatal_errors:
        _save_lock(cfg.lock_file, lock, dry_run=dry_run)

    return skills_by_id, status_by_id, fatal_errors


def _collect_local_sources(
    cfg: EngineConfig,
    *,
    home: Path,
    repo_root: Path,
    disabled_ids: set[str],
    ensure_pointers: bool,
    dry_run: bool,
) -> tuple[dict[str, dict[str, Path]], dict[str, Path]]:
    skills_by_id: dict[str, dict[str, Path]] = {}
    roots_by_id: dict[str, Path] = {}
    for spec in cfg.local_sources:
        if spec.id in disabled_ids:
            continue
        root = _resolve_local_source_path(spec, home=home, repo_root=repo_root)
        roots_by_id[spec.id] = root
        if ensure_pointers and root.is_dir():
            _ensure_exec_bits(root, dry_run=dry_run)
            if spec.pointer:
                _ensure_pointer(
                    _expand_path(spec.pointer, home=home, repo_root=repo_root),
                    root,
                    dry_run=dry_run,
                )
        skills_by_id[spec.id] = _scan_skills_flat(
            root, skip_symlinks=spec.skip_symlinks, allowlist=spec.allowlist
        )
    return skills_by_id, roots_by_id


def _merge_desired(
    cfg: EngineConfig,
    local_skills: dict[str, dict[str, Path]],
    upstream_skills: dict[str, dict[str, Path]],
    *,
    exclude_ids: set[str] | None = None,
) -> dict[str, Path]:
    exclude = exclude_ids or set()
    layers: list[tuple[int, str, dict[str, Path]]] = []
    for s in cfg.upstreams:
        if s.id in upstream_skills and s.id not in exclude:
            layers.append((s.priority, s.id, upstream_skills[s.id]))
    for s in cfg.local_sources:
        if s.id in local_skills and s.id not in exclude:
            layers.append((s.priority, s.id, local_skills[s.id]))
    layers.sort(key=lambda x: (x[0], x[1]))
    merged: dict[str, Path] = {}
    for _, _, mapping in layers:
        merged.update(mapping)
    return merged


def _cmd_sync_flow(
    mode: str,
    cfg: EngineConfig,
    *,
    home: Path,
    repo_root: Path,
    offline: bool,
    disabled_ids: set[str],
    explicit_agents: set[str] | None,
    create_missing: bool,
    dry_run: bool,
    prune_broken: bool,
) -> int:
    print(f"=== ai-skill {mode} (dry_run={dry_run}, offline={offline}) ===")
    local_skills, local_roots = _collect_local_sources(
        cfg,
        home=home,
        repo_root=repo_root,
        disabled_ids=disabled_ids,
        ensure_pointers=True,
        dry_run=dry_run,
    )
    upstream_skills, upstream_status, fatal_errors = _prepare_upstreams(
        cfg,
        mode=mode,
        home=home,
        repo_root=repo_root,
        offline=offline,
        disabled_ids=disabled_ids,
        dry_run=dry_run,
    )

    if fatal_errors:
        print("\n" + "\n".join(fatal_errors), file=sys.stderr)
        return 2

    summary_parts = [f"{k}={len(v)}" for k, v in local_skills.items() if v] + [
        f"{k}={len(v)}" for k, v in upstream_skills.items()
    ]
    print("同步源汇总: " + " | ".join(summary_parts))

    global_desired = _merge_desired(cfg, local_skills, upstream_skills)
    # home-.agents 只同步非自身实体胜出的技能，避免对自己已有实体反复输出无意义 SKIP REAL
    home_local_map = local_skills.get("home-personal", {})
    home_agents_desired = {
        name: src
        for name, src in global_desired.items()
        if not (name in home_local_map and home_local_map[name] == src)
    }

    managed = 0
    for label, tdir in _agent_targets(home):
        if not _should_manage_agent(
            label, tdir, explicit_set=explicit_agents, create_missing=create_missing
        ):
            continue
        managed += 1
        st = _sync_target(label, tdir, global_desired, dry_run=dry_run, prune_broken=prune_broken)
        print(
            f"  {label:14s}: +{st['created']} 新建, ~{st['updated']} 更新, "
            f"={st['unchanged']} 一致, 跳过实体={st['skipped_real']}, 清理失效={st['pruned']}"
        )

    # 始终维护 ~/.agents/skills 汇总视图（不覆盖其中的实体）
    if explicit_agents is None or "agents-home" in explicit_agents:
        home_skills_dir = local_roots.get("home-personal", home / ".agents" / "skills")
        st = _sync_target(
            "home-.agents", home_skills_dir, home_agents_desired, dry_run=dry_run, prune_broken=prune_broken
        )
        print(
            f"  {'home-.agents':14s}: +{st['created']} 新建, ~{st['updated']} 更新, "
            f"={st['unchanged']} 一致, 跳过实体={st['skipped_real']}, 清理失效={st['pruned']}"
        )

    # 可选公司 Profile 隔离目标（如 code-.claude 仅接收工作区源）
    for extra in cfg.extra_targets:
        tdir = _expand_path(extra.raw_path, home=home, repo_root=repo_root)
        if extra.only_if_exists and not tdir.exists():
            continue
        extra_desired: dict[str, Path] = {}
        for sid in extra.source_ids:
            extra_desired.update(local_skills.get(sid, {}))
            extra_desired.update(upstream_skills.get(sid, {}))
        st = _sync_target(extra.label, tdir, extra_desired, dry_run=dry_run, prune_broken=prune_broken)
        print(
            f"  {extra.label:14s}: +{st['created']} 新建, ~{st['updated']} 更新, "
            f"={st['unchanged']} 一致, 跳过实体={st['skipped_real']}, 清理失效={st['pruned']}"
        )

    # 若有离线/失败的外部源，保留本地成果但给明确提醒
    degraded = [k for k, v in upstream_status.items() if v.get("state") not in ("ok", "dry_run_clone")]
    if degraded:
        print(f"\n[提示] 以下外部源本次未联网更新（本地可用软链已保留）：{', '.join(degraded)}")
        print("       恢复联网后重跑: python3 scripts/ai_skill.py bootstrap")
    elif managed == 0:
        print("\n[提示] 未检测到已装 Agent 目录；可加 --create-missing 或 --agents dsh,claude,...")

    return 0


def _cmd_self_update(
    *,
    explicit_receipt: Path | None,
    cwd: Path,
    env_home: Path,
    manifest_override: Path | None,
    offline: bool,
    dry_run: bool,
    skip_self_pull: bool,
) -> int:
    receipt_path, receipt, err = _discover_receipt(
        explicit_receipt=explicit_receipt, cwd=cwd, env_home=env_home
    )
    if err or receipt_path is None or receipt is None:
        print(err or "[FAIL-CLOSED] 未找到有效安装回执", file=sys.stderr)
        return 2

    repo_root = Path(receipt.get("repo_path") or str(REPO_ROOT)).expanduser().resolve()
    target_home = Path(receipt["target_home"]).expanduser().resolve()
    mode_label = receipt.get("mode", "global")
    print(f"=== ai-skill self-update (mode={mode_label}, receipt={receipt_path}) ===")
    print(f"  repo={repo_root} | target_home={target_home}")

    # 1. 拉取 ai-skill 自身（带脏仓跳过保护 + HEAD 变化自动重入新版引擎）
    if not skip_self_pull and not offline and _is_git_repo(repo_root):
        prev_sha = _git_head_sha(repo_root)
        is_dirty, dirty_lines = _git_is_dirty(repo_root)
        if is_dirty:
            print(
                f"  [WARN] ai-skill 工作区存在未提交改动（{len(dirty_lines)} 项），"
                f"已跳过自身 git pull（保留本地改动，当前 {prev_sha}），继续更新外部源与软链。"
            )
        elif dry_run:
            print(f"  [SELF-PULL DRY] git -C {repo_root} pull --ff-only (当前 {prev_sha})")
        else:
            rc_pull, out_pull = _run_git(["pull", "--ff-only"], cwd=repo_root)
            if rc_pull != 0:
                print(
                    f"  [WARN] ai-skill 自身 git pull 失败（已保留 {prev_sha}，继续离线/外部更新）: "
                    f"{out_pull[:160]}"
                )
            else:
                new_sha = _git_head_sha(repo_root)
                first_line = out_pull.splitlines()[0] if out_pull else "ok"
                print(f"  [SELF-PULL] ai-skill: {prev_sha} -> {new_sha} ({first_line})")
                new_engine = repo_root / "scripts" / "ai_skill.py"
                if new_sha and prev_sha and new_sha != prev_sha and new_engine.is_file():
                    reexec_args = [
                        sys.executable,
                        str(new_engine),
                        "self-update",
                        "--receipt",
                        str(receipt_path),
                        "--skip-self-pull",
                    ]
                    if manifest_override is not None:
                        reexec_args.extend(["--manifest", str(manifest_override)])
                    if dry_run:
                        reexec_args.append("--dry-run")
                    if offline:
                        reexec_args.append("--offline")
                    print(f"  [RE-EXEC] 检测到 ai-skill 已更新至 {new_sha}，切换新版引擎执行后续步骤...")
                    sys.stdout.flush()
                    sys.stderr.flush()
                    os.execv(sys.executable, reexec_args)

    # 2. 按回执锁定参数加载配置并执行外部源更新 + 软链刷新 + audit
    manifest_path = (
        manifest_override.expanduser().resolve()
        if manifest_override is not None
        else (repo_root / "manifest.json")
    )
    profile_raw = receipt.get("profile")
    profile_path: Path | None = None
    if profile_raw:
        pp = Path(profile_raw).expanduser()
        profile_path = pp.resolve() if pp.is_absolute() else (repo_root / pp).resolve()

    cfg = _load_config(manifest_path, profile_path, home=target_home, repo_root=repo_root)

    agents_raw = receipt.get("agents")
    explicit_agents = set(agents_raw) if isinstance(agents_raw, list) else None
    disabled_ids: set[str] = set()
    if receipt.get("no_superpowers"):
        disabled_ids.add("superpowers")
    if receipt.get("no_mattpocock"):
        disabled_ids.add("mattpocock-skills")
    if receipt.get("no_pstack"):
        disabled_ids.add("pstack")
    prune_broken = not bool(receipt.get("no_prune", False))
    create_missing = bool(receipt.get("create_missing", False))

    rc = _cmd_sync_flow(
        mode="update",
        cfg=cfg,
        home=target_home,
        repo_root=repo_root,
        offline=offline,
        disabled_ids=disabled_ids,
        explicit_agents=explicit_agents,
        create_missing=create_missing,
        dry_run=dry_run,
        prune_broken=prune_broken,
    )
    if rc != 0 or dry_run:
        return rc

    print("\n--- 自更新后体检 ---")
    audit_agents = (
        {a for a in explicit_agents if a != "agents-home"}
        if explicit_agents is not None
        else None
    )
    return _cmd_audit(
        cfg,
        home=target_home,
        repo_root=repo_root,
        disabled_ids=disabled_ids,
        explicit_agents=audit_agents,
    )


def _cmd_audit(
    cfg: EngineConfig,
    *,
    home: Path,
    repo_root: Path,
    disabled_ids: set[str],
    explicit_agents: set[str] | None,
) -> int:
    local_skills, local_roots = _collect_local_sources(
        cfg,
        home=home,
        repo_root=repo_root,
        disabled_ids=disabled_ids,
        ensure_pointers=False,
        dry_run=True,
    )
    upstream_skills, upstream_status, fatal_errors = _prepare_upstreams(
        cfg,
        mode="audit",
        home=home,
        repo_root=repo_root,
        offline=True,
        disabled_ids=disabled_ids,
        dry_run=True,
    )
    lock = _load_lock(cfg.lock_file).get("upstreams", {})
    now = datetime.now(timezone.utc)

    print("=== 1. 本地权威源汇总 ===")
    for s in cfg.local_sources:
        if s.id in disabled_ids:
            continue
        root = local_roots[s.id]
        items = sorted(local_skills.get(s.id, {}))
        print(f"  [{s.priority:2d}] {s.id:18s} ({root}): {len(items)} 个")
        if items:
            print(f"       -> {', '.join(items)}")

    print("\n=== 2. 外部托管源状态（runtime） ===")
    has_issue = bool(fatal_errors)
    for s in cfg.upstreams:
        if s.role != "runtime" or s.id in disabled_ids:
            continue
        st = upstream_status.get(s.id, {})
        sha = st.get("sha") or "-"
        cnt = st.get("count", 0)
        state = st.get("state", "missing")
        stale_note = ""
        updated_at = (lock.get(s.id) or {}).get("updated_at")
        if updated_at:
            try:
                dt = datetime.fromisoformat(updated_at)
                days = (now - dt).days
                if days >= cfg.stale_warning_days:
                    stale_note = f" | 距上次更新 {days} 天，可跑 update 拉新"
            except ValueError:
                pass
        if state != "ok":
            has_issue = True
        extra_req = f"/{len(s.allowlist)}" if s.allowlist else ""
        print(f"  [{s.priority:2d}] {s.id:18s} | state={state} | sha={sha} | {cnt}{extra_req} 个{stale_note}")
        for err in st.get("errors", []):
            print(f"       ! {err}")

    global_desired = _merge_desired(cfg, local_skills, upstream_skills)
    print(f"\n=== 3. 各 Agent 目录同步覆盖与健康度（目标全集={len(global_desired)} 个） ===")
    check_roots: list[tuple[str, Path, bool]] = [
        ("home-.agents", local_roots.get("home-personal", home / ".agents" / "skills"), False)
    ]
    for lbl, tdir in _agent_targets(home):
        if explicit_agents is not None and lbl not in explicit_agents:
            continue
        check_roots.append((lbl, tdir, False))
    for lbl, rdir in cfg.observed_extra_roots:
        check_roots.append((lbl, rdir, True))

    seen: set[Path] = set()
    stray_reals: list[tuple[str, str]] = []
    for label, root, is_observed_only in check_roots:
        if root in seen:
            continue
        seen.add(root)
        if not root.exists():
            parent_ok = root.parent.exists() or (label in ("gemini", "magpie") and root.parent.parent.exists())
            note = "目录未建（已装客户端，可同步）" if parent_ok else "未检测到客户端（跳过）"
            print(f"  {label:14s} | {note}")
            continue
        reals, links, broken = [], [], []
        for p in sorted(root.iterdir(), key=lambda x: x.name):
            if p.name.startswith("."):
                continue
            if _is_link(p):
                if _link_resolved(p) is None:
                    broken.append(p.name)
                else:
                    links.append(p.name)
            elif p.is_dir():
                reals.append(p.name)
                if not is_observed_only and label != "home-.agents" and (p / "SKILL.md").is_file():
                    stray_reals.append((label, str(p)))
        present = set(reals) | set(links)
        if is_observed_only:
            status = "（独立保留目录）"
        else:
            missing = sorted(set(global_desired) - present)
            if missing or broken:
                has_issue = True
            status = "完整同步 ✓" if (not missing and not broken) else (
                f"缺少 {len(missing)} 个: {', '.join(missing[:6])}" if missing else ""
            )
        b_note = f" | 失效链={len(broken)}" if broken else ""
        print(f"  {label:14s} | 实体={len(reals):2d} | 软链={len(links):2d}{b_note} | {status}")

    if stray_reals:
        print("\n=== 警告：以下 Agent 目录存在未收口实体 Skill ===")
        for lbl, fp in stray_reals:
            print(f"  ! [{lbl}] {fp}")
    else:
        print("\n=== 实体收口检查：全部 Agent 目录均为纯净软链（0 散落实体） ✓ ===")

    if fatal_errors:
        print("\n" + "\n".join(fatal_errors), file=sys.stderr)
    return 1 if has_issue else 0


def _cmd_check_upstream(cfg: EngineConfig, *, home: Path, repo_root: Path, dry_run: bool) -> int:
    print("=== 上游增量巡检（按需拉取 reference / runtime 上游） ===")
    local_pstack = _scan_skills_flat(repo_root / "pstack" / "skills", skip_symlinks=False)
    for spec in cfg.upstreams:
        repo_dir, skills_root, is_env = _resolve_upstream_repo_and_skills(
            spec, cache_dir=cfg.cache_dir, home=home, repo_root=repo_root
        )
        if skills_root is None and repo_dir is not None and not is_env:
            print(f"  [CLONE] {spec.id} ({spec.clone_mode}) -> {repo_dir}")
            ok, msg = _clone_upstream(spec, repo_dir, dry_run=dry_run)
            if not ok:
                print(f"  [WARN] {spec.id} 拉取失败: {msg[:160]}")
                continue
            if dry_run:
                print(f"  {msg}")
                continue
            skills_root = repo_dir / spec.skills_subdir
        elif repo_dir and _is_git_repo(repo_dir) and not dry_run:
            prev = _git_head_sha(repo_dir)
            rc, out = _run_git(["pull", "--ff-only"], cwd=repo_dir)
            cur = _git_head_sha(repo_dir)
            print(f"  [PULL] {spec.id}: {prev} -> {cur} ({'ok' if rc == 0 else out[:120]})")

        if skills_root is None or not skills_root.is_dir():
            continue
        if spec.id == "cursor-pstack":
            up_all = sorted(p.name for p in skills_root.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
            untracked = [n for n in up_all if n not in local_pstack and not n.startswith("principle-")]
            print(f"  cursor-pstack 上游共 {len(up_all)} 项；本地已收录 {len(local_pstack)} 项；未收录非原则项({len(untracked)}): {', '.join(untracked[:15])}")
        elif spec.allowlist:
            up_all = sorted(
                str(sf.parent.relative_to(skills_root))
                for sf in skills_root.rglob("SKILL.md")
                if not sf.parent.relative_to(skills_root).parts[0].startswith(("deprecated", "misc"))
            )
            allow_set = set(spec.allowlist)
            extra = [rel for rel in up_all if rel not in allow_set]
            print(f"  {spec.id} 白名单 {len(allow_set)} 项；上游活跃目录未纳入项({len(extra)}): {', '.join(extra[:12])}")
    return 0


def _cmd_uninstall(
    cfg: EngineConfig,
    *,
    home: Path,
    repo_root: Path,
    explicit_agents: set[str] | None,
    dry_run: bool,
) -> int:
    print(f"=== 卸载 ai-skill 管理的软链 (dry_run={dry_run}) ===")
    managed_prefixes = [
        str(repo_root.resolve()),
        str(cfg.cache_dir.resolve()),
    ]
    for u in cfg.upstreams:
        repo_dir, _, _ = _resolve_upstream_repo_and_skills(
            u, cache_dir=cfg.cache_dir, home=home, repo_root=repo_root
        )
        if repo_dir and repo_dir.exists():
            managed_prefixes.append(str(repo_dir.resolve()))

    targets = [("home-.agents", home / ".agents" / "skills")] + _agent_targets(home)
    total = 0
    for label, tdir in targets:
        if explicit_agents is not None and label not in explicit_agents:
            continue
        if not tdir.is_dir():
            continue
        cnt = 0
        for p in sorted(tdir.iterdir(), key=lambda x: x.name):
            if not _is_link(p):
                continue
            raw = _read_link_raw(p)
            try:
                res = str(p.resolve()) if p.exists() else raw
            except OSError:
                res = raw
            if any(raw.startswith(pref) or res.startswith(pref) for pref in managed_prefixes):
                cnt += 1
                if dry_run:
                    print(f"  [REMOVE DRY] {label}/{p.name} -> {raw}")
                else:
                    p.unlink()
        if cnt:
            total += cnt
            print(f"  {label:14s}: 移除 {cnt} 个软链")
    print(f"完成：共处理 {total} 个软链（所有实体目录原样保留）。")
    return 0


def main(argv: list[str] | None = None) -> int:
    # Windows 管道默认 GBK/cp936，✓ 等字符会触发 UnicodeEncodeError；统一 UTF-8 输出
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    home = _env_home()
    ap = argparse.ArgumentParser(
        description="Single-repo bootstrap, upstream auto-update, sync, and audit engine for ai-skill."
    )
    ap.add_argument(
        "command",
        choices=["bootstrap", "self-update", "update", "sync", "audit", "check-upstream", "uninstall"],
        help="bootstrap=首次/换机一键自举(写本机回执) | self-update=读本机回执全自动拉新与重入更新 | update=拉最新外部源+校验+同步 | sync=纯本地铺链 | audit=只读体检 | check-upstream=巡检上游增量 | uninstall=无痕卸载软链",
    )
    ap.add_argument("--manifest", type=Path, default=None, help="manifest.json 路径（默认仓根 manifest.json）")
    ap.add_argument("--profile", type=Path, default=None, help="可选公司覆盖层 profile.json（如 company/fabu/profile.json）")
    ap.add_argument("--receipt", type=Path, default=None, help="显式指定本机回执 .ai-skill-install.json 路径（self-update 用）")
    ap.add_argument("--mode", choices=["global", "workspace-isolated"], default=None, help="显式标记写入回执的安装模式")
    ap.add_argument("--cwd", type=Path, default=None, help="覆盖回执查找起始目录（默认当前工作目录）")
    ap.add_argument("--skip-self-pull", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--agents", type=str, default="", help="逗号分隔的目标 Agent 子集")
    ap.add_argument("--create-missing", action="store_true", help="即使未检测到客户端也预建目标目录")
    ap.add_argument("--offline", action="store_true", help="纯离线模式，不执行任何网络 git 操作")
    ap.add_argument("--no-superpowers", action="store_true", help="跳过 superpowers 外部源")
    ap.add_argument("--no-mattpocock", action="store_true", help="跳过 mattpocock-skills 外部源")
    ap.add_argument("--no-pstack", action="store_true", help="跳过 pstack 套件")
    ap.add_argument("--no-prune", action="store_true", help="不自动清理目标目录中的失效软链")
    ap.add_argument("--dry-run", action="store_true", help="只预览变更，不落盘")
    args = ap.parse_args(argv)

    if args.command == "self-update":
        cwd = args.cwd.expanduser().resolve() if args.cwd is not None else Path.cwd()
        return _cmd_self_update(
            explicit_receipt=args.receipt,
            cwd=cwd,
            env_home=home,
            manifest_override=args.manifest,
            offline=args.offline,
            dry_run=args.dry_run,
            skip_self_pull=args.skip_self_pull,
        )

    manifest_path = (args.manifest or DEFAULT_MANIFEST).expanduser()
    if not manifest_path.is_absolute():
        manifest_path = (REPO_ROOT / manifest_path).resolve()
    profile_path: Path | None = None
    if args.profile is not None:
        pp = args.profile.expanduser()
        profile_path = pp.resolve() if pp.is_absolute() else (REPO_ROOT / pp).resolve()

    cfg = _load_config(manifest_path, profile_path, home=home, repo_root=REPO_ROOT)

    explicit_agents: set[str] | None = None
    if args.agents.strip():
        explicit_agents = {x.strip() for x in args.agents.split(",") if x.strip()}

    disabled_ids: set[str] = set()
    if args.no_superpowers:
        disabled_ids.add("superpowers")
    if args.no_mattpocock:
        disabled_ids.add("mattpocock-skills")
    if args.no_pstack:
        disabled_ids.add("pstack")

    if args.command == "audit":
        return _cmd_audit(cfg, home=home, repo_root=REPO_ROOT, disabled_ids=disabled_ids, explicit_agents=explicit_agents)
    if args.command == "check-upstream":
        return _cmd_check_upstream(cfg, home=home, repo_root=REPO_ROOT, dry_run=args.dry_run)
    if args.command == "uninstall":
        return _cmd_uninstall(cfg, home=home, repo_root=REPO_ROOT, explicit_agents=explicit_agents, dry_run=args.dry_run)

    rc = _cmd_sync_flow(
        mode=args.command,
        cfg=cfg,
        home=home,
        repo_root=REPO_ROOT,
        offline=(args.offline or args.command == "sync"),
        disabled_ids=disabled_ids,
        explicit_agents=explicit_agents,
        create_missing=args.create_missing,
        dry_run=args.dry_run,
        prune_broken=not args.no_prune,
    )
    if rc == 0 and args.command == "bootstrap":
        rp = _write_install_receipt(
            target_home=home,
            repo_root=REPO_ROOT,
            profile_path=profile_path,
            explicit_agents=explicit_agents,
            create_missing=args.create_missing,
            disabled_ids=disabled_ids,
            prune_broken=not args.no_prune,
            mode=args.mode,
            dry_run=args.dry_run,
        )
        if not args.dry_run:
            print(f"  [RECEIPT] 已写入本机安装回执: {rp}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
