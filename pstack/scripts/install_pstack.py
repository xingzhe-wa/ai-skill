#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pstack 多 Agent 跨机/跨企业一键同步脚本（纯 Python 3 标准库，零外部依赖，幂等安全）。

特性：
  - 自动基于脚本自身位置定位 <repo>/pstack/skills，不写死任何机器路径或公司目录；
  - 维护统一指针 ~/.agents/pstack/skills -> <repo>/pstack/skills（或 --copy 独立拷贝）；
  - 自动探测本机已安装的 Agent（Claude Code / Codex / Cursor / Antigravity / zcode / dsh / magpie / cc-switch / ~/.agents/skills）并铺平软链；
  - 绝不删除或覆盖目标目录下的同名「实体目录」，仅管理软链接；
  - 支持 --dry-run 预览、--audit 健康体检、--create-missing 预建目录、--uninstall 精准卸载。

用法：
  python3 pstack/scripts/install_pstack.py --dry-run      # 预览将同步的 Agent 与软链
  python3 pstack/scripts/install_pstack.py                # 一键同步到本机全部已装 Agent
  python3 pstack/scripts/install_pstack.py --audit        # 只读体检同步覆盖率与断链
  python3 pstack/scripts/install_pstack.py --uninstall    # 仅卸载指向本 pstack 源的软链
"""
from __future__ import annotations

import argparse
import os
import shutil
import stat
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PSTACK_ROOT = SCRIPT_DIR.parent
DEFAULT_SOURCE_SKILLS = PSTACK_ROOT / "skills"


def _agent_targets(home: Path) -> list[tuple[str, Path]]:
    """返回主流 Agent 的全局 Skill 目录清单（按常见度排序）。"""
    return [
        ("agents-home", home / ".agents" / "skills"),
        ("claude", home / ".claude" / "skills"),
        ("codex", home / ".codex" / "skills"),
        ("cursor", home / ".cursor" / "skills"),
        ("antigravity", home / ".gemini" / "config" / "skills"),
        ("zcode", home / ".zcode" / "skills"),
        ("dsh", home / ".dsh" / "skills"),
        ("magpie", home / ".config" / "magpie" / "library" / "skills"),
        ("cc-switch", home / ".cc-switch" / "skills"),
    ]


def _scan_skills(source_dir: Path) -> dict[str, Path]:
    """扫描源目录内包含 SKILL.md 的实体 Skill 目录。"""
    skills: dict[str, Path] = {}
    if not source_dir.is_dir():
        return skills
    for item in sorted(source_dir.iterdir(), key=lambda p: p.name):
        if item.name.startswith(".") or not item.is_dir():
            continue
        if (item / "SKILL.md").is_file():
            skills[item.name] = item.resolve()
    return skills


def _ensure_exec_bits(source_dir: Path, dry_run: bool) -> None:
    """确保内置 shell 脚本具备可执行权限（防止 zip 解压或跨平台 clone 丢失 +x）。"""
    for sh in source_dir.rglob("*.sh"):
        if not sh.is_file():
            continue
        mode = sh.stat().st_mode
        if not (mode & stat.S_IXUSR):
            if dry_run:
                print(f"  [CHMOD DRY] +x {sh}")
            else:
                sh.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _sync_pstack_pointer(home: Path, source_dir: Path, *, copy_mode: bool, dry_run: bool) -> Path:
    """维护 ~/.agents/pstack/skills 指向权威源（或 --copy 模式独立复制），返回最终供软链指向的权威路径。"""
    pointer_parent = home / ".agents" / "pstack"
    pointer = pointer_parent / "skills"

    if copy_mode:
        if dry_run:
            print(f"  [COPY DRY] {source_dir} -> {pointer}")
            return source_dir.resolve()
        pointer_parent.mkdir(parents=True, exist_ok=True)
        if pointer.is_symlink():
            pointer.unlink()
        elif pointer.exists():
            shutil.rmtree(pointer)
        shutil.copytree(source_dir, pointer, ignore=shutil.ignore_patterns(".DS_Store", "__pycache__", "*.pyc"))
        return pointer.resolve()

    resolved_src = source_dir.resolve()
    if pointer.is_symlink() and pointer.resolve() == resolved_src and os.readlink(pointer) == str(resolved_src):
        return resolved_src
    if pointer.exists() and not pointer.is_symlink():
        if pointer.resolve() == resolved_src:
            return resolved_src
        print(f"  [WARN] {pointer} 已存在实体目录，跳过覆盖指针；各 Agent 将直接指向 {resolved_src}")
        return resolved_src
    if dry_run:
        print(f"  [POINTER DRY] {pointer} -> {resolved_src}")
    else:
        pointer_parent.mkdir(parents=True, exist_ok=True)
        if pointer.is_symlink():
            pointer.unlink()
        pointer.symlink_to(resolved_src)
    return resolved_src


def _should_manage_target(label: str, target_dir: Path, *, explicit_set: set[str] | None, create_missing: bool) -> bool:
    if explicit_set is not None:
        return label in explicit_set
    if create_missing or label == "agents-home":
        return True
    # 仅在 Agent 根目录已存在时自动同步（例如 ~/.claude 已存在则同步 ~/.claude/skills）
    if target_dir.exists() or target_dir.parent.exists():
        return True
    # 对 ~/.gemini/config/skills 或 ~/.config/magpie/library/skills 向上检查一级应用根目录
    if label == "antigravity" and (target_dir.parent.parent).exists():
        return True
    if label == "magpie" and (target_dir.parent.parent).exists():
        return True
    return False


def _sync_target(
    label: str,
    target_dir: Path,
    skills: dict[str, Path],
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
            if p.is_symlink() and not p.resolve().exists():
                raw = os.readlink(p)
                if "pstack/skills" in raw or p.name in skills:
                    stats["pruned"] += 1
                    print(f"  [PRUNE{' DRY' if dry_run else ''}] {label}/{p.name} (broken -> {raw})")
                    if not dry_run:
                        p.unlink()

    for name, src in sorted(skills.items()):
        dst = target_dir / name
        if dst.exists() and not dst.is_symlink() and dst.resolve() == src:
            stats["unchanged"] += 1
            continue
        if dst.is_symlink():
            cur_raw = os.readlink(dst)
            cur_resolved = dst.resolve() if dst.exists() else None
            if cur_resolved == src and cur_raw == str(src):
                stats["unchanged"] += 1
                continue
            stats["updated"] += 1
            if dry_run:
                print(f"  [UPDATE DRY] {label}/{name}: {cur_raw} -> {src}")
            else:
                dst.unlink()
                dst.symlink_to(src)
        elif dst.exists():
            stats["skipped_real"] += 1
            print(f"  [SKIP REAL] {label}/{name}: 已存在实体目录 {dst}，未覆盖")
        else:
            stats["created"] += 1
            if dry_run:
                print(f"  [CREATE DRY] {label}/{name} -> {src}")
            else:
                dst.symlink_to(src)
    return stats


def _uninstall_target(label: str, target_dir: Path, skills: dict[str, Path], source_root: Path, *, dry_run: bool) -> int:
    removed = 0
    if not target_dir.is_dir():
        return removed
    source_prefix = str(source_root.resolve())
    for name in sorted(skills):
        dst = target_dir / name
        if not dst.is_symlink():
            continue
        raw = os.readlink(dst)
        resolved_str = str(dst.resolve()) if dst.exists() else raw
        if raw.startswith(source_prefix) or resolved_str.startswith(source_prefix) or "pstack/skills/" in raw:
            removed += 1
            if dry_run:
                print(f"  [REMOVE DRY] {label}/{name} -> {raw}")
            else:
                dst.unlink()
    return removed


def cmd_audit(home: Path, source_dir: Path, explicit_set: set[str] | None) -> int:
    skills = _scan_skills(source_dir)
    print(f"=== pstack 权威源体检 ===")
    print(f"  权威源目录: {source_dir.resolve()} ({len(skills)} 个 Skill)")
    print(f"  Skill 清单: {', '.join(sorted(skills)) or '(无)'}")
    pointer = home / ".agents" / "pstack" / "skills"
    if pointer.is_symlink():
        p_state = f"软链 -> {os.readlink(pointer)} ({'有效 ✓' if pointer.exists() else '失效 ✗'})"
    elif pointer.exists():
        p_state = f"实体目录 ({pointer})"
    else:
        p_state = "未建立"
    print(f"  全局指针  : {pointer} [{p_state}]")

    print("\n=== 各 Agent 覆盖状态 ===")
    any_missing = False
    for label, tdir in _agent_targets(home):
        if explicit_set is not None and label not in explicit_set:
            continue
        if not tdir.exists():
            parent_present = tdir.parent.exists() or (label in ("antigravity", "magpie") and tdir.parent.parent.exists())
            note = "目录未建（已装客户端，可同步）" if parent_present else "未检测到客户端（跳过）"
            print(f"  {label:12s} | {note}")
            continue
        present, broken, real_conflicts = 0, [], []
        for name, src in skills.items():
            dst = tdir / name
            if dst.is_symlink():
                if not dst.exists():
                    broken.append(name)
                elif dst.resolve() == src:
                    present += 1
            elif dst.exists():
                real_conflicts.append(name)
        missing = len(skills) - present - len(real_conflicts)
        if missing > 0 or broken:
            any_missing = True
        parts = [f"已同步 {present}/{len(skills)}"]
        if real_conflicts:
            parts.append(f"实体未覆盖={len(real_conflicts)}")
        if broken:
            parts.append(f"断链={len(broken)}")
        status = "完整同步 ✓" if (missing == 0 and not broken and not real_conflicts) else ", ".join(parts)
        print(f"  {label:12s} | {tdir} | {status}")
    return 1 if any_missing else 0


def main() -> int:
    home = Path(os.environ.get("HOME", str(Path.home()))).expanduser()
    all_labels = [lbl for lbl, _ in _agent_targets(home)]

    ap = argparse.ArgumentParser(
        description="One-click cross-machine/cross-company sync for pstack skills across local coding agents."
    )
    ap.add_argument("--source", type=Path, default=DEFAULT_SOURCE_SKILLS, help="Override pstack skills source directory")
    ap.add_argument("--agents", type=str, default="", help=f"Comma-separated subset of agents: {','.join(all_labels)}")
    ap.add_argument("--create-missing", action="store_true", help="Create target skill dirs even if agent home is not detected yet")
    ap.add_argument("--copy", action="store_true", help="Copy skills to ~/.agents/pstack/skills instead of symlinking to this repo")
    ap.add_argument("--dry-run", action="store_true", help="Preview changes without modifying filesystem")
    ap.add_argument("--audit", action="store_true", help="Read-only health and coverage check")
    ap.add_argument("--uninstall", action="store_true", help="Remove symlinks pointing to this pstack source")
    ap.add_argument("--no-prune", action="store_true", help="Do not clean broken pstack symlinks")
    args = ap.parse_args()

    source_dir = args.source.expanduser().resolve()
    explicit_set: set[str] | None = None
    if args.agents.strip():
        explicit_set = {x.strip() for x in args.agents.split(",") if x.strip()}
        unknown = sorted(explicit_set - set(all_labels))
        if unknown:
            ap.error(f"未知 Agent 名称: {', '.join(unknown)}；可选: {', '.join(all_labels)}")

    skills = _scan_skills(source_dir)
    if not skills:
        print(f"[ERROR] 未在 {source_dir} 找到任何包含 SKILL.md 的目录")
        return 2

    if args.audit:
        return cmd_audit(home, source_dir, explicit_set)

    if args.uninstall:
        print(f"=== 卸载 pstack 软链 (dry_run={args.dry_run}) ===")
        total = 0
        for label, tdir in _agent_targets(home):
            if explicit_set is not None and label not in explicit_set:
                continue
            cnt = _uninstall_target(label, tdir, skills, source_dir, dry_run=args.dry_run)
            if cnt:
                total += cnt
                print(f"  {label:12s}: 移除 {cnt} 个软链")
        pointer = home / ".agents" / "pstack" / "skills"
        if pointer.is_symlink() and os.readlink(pointer) == str(source_dir):
            if args.dry_run:
                print(f"  [REMOVE DRY] 指针 {pointer}")
            else:
                pointer.unlink()
        print(f"完成：共处理 {total} 个软链。")
        return 0

    _ensure_exec_bits(source_dir, dry_run=args.dry_run)
    effective_source = _sync_pstack_pointer(home, source_dir, copy_mode=args.copy, dry_run=args.dry_run)
    effective_skills = _scan_skills(effective_source) if not args.dry_run else {k: effective_source / k for k in skills}

    print(f"=== pstack 一键同步 (源={effective_source}, 共 {len(effective_skills)} 个 Skill, dry_run={args.dry_run}) ===")
    synced_agents = 0
    for label, tdir in _agent_targets(home):
        if not _should_manage_target(label, tdir, explicit_set=explicit_set, create_missing=args.create_missing):
            continue
        synced_agents += 1
        st = _sync_target(label, tdir, effective_skills, dry_run=args.dry_run, prune_broken=not args.no_prune)
        print(
            f"  {label:12s}: +{st['created']} 新建, ~{st['updated']} 更新, ={st['unchanged']} 一致, "
            f"跳过实体={st['skipped_real']}, 清理失效={st['pruned']}"
        )

    if synced_agents == 0:
        print("未检测到已安装的 Agent 目录；可加 --create-missing 或 --agents claude,cursor,... 显式初始化。")
    else:
        print(f"同步完成（已覆盖 {synced_agents} 个目标目录）。可运行 --audit 复核覆盖率。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
