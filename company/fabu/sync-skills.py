#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本机 Skill 权威源盘点与全 Agent 一键同步脚本（纯标准库，幂等安全）。

五层权威源设计（面向工作站迁移）：
  1. 个人通用权威源：~/.agents/skills（实体目录）
  2. 公司工作区权威源：/Users/wa/fabu/code/.agents/skills（实体目录，可通过 WORKSPACE_SKILLS_DIR 覆盖）
  3. 工程迭代棘轮源（pstack 精选）：~/.agents/pstack/skills（可通过 PSTACK_SKILLS_DIR 覆盖，默认指向 ai-skill/pstack/skills）
  4. 外部托管只读白名单源（mattpocock/skills 精选 10 项）：~/.agents/mattpocock-skills/skills（可通过 MATTPOCOCK_SKILLS_DIR 覆盖）
  5. 外部托管只读源：~/.agents/superpowers/skills（若存在，同步至各 Agent）

安全护栏：
  - 绝不删除或覆盖任何目标目录下的「实体目录」（仅创建/更新软链，遇同名实体目录跳过并告警）；
  - 可选自动清理目标目录中的失效软链（Broken Symlinks）；
  - 不往 /Users/wa/fabu/code/.claude/skills 写入个人通用 Skill，避免污染独立 .claude Git 仓。

用法：
  python3 ~/.agents/sync-skills.py --audit      # 只读盘点权威源与覆盖率
  python3 ~/.agents/sync-skills.py --dry-run    # 预览将执行的同步变更
  python3 ~/.agents/sync-skills.py              # 一键同步至全部已安装 Agent 目录
"""
from __future__ import annotations

import argparse
import os
from collections import defaultdict
from pathlib import Path

HOME = Path.home()
PERSONAL_ROOT = Path(os.environ.get("PERSONAL_SKILLS_DIR", str(HOME / ".agents" / "skills")))
WORKSPACE_ROOT = Path(os.environ.get("WORKSPACE_SKILLS_DIR", "/Users/wa/fabu/code/.agents/skills"))
PSTACK_ROOT = Path(os.environ.get("PSTACK_SKILLS_DIR", str(HOME / ".agents" / "pstack" / "skills")))
MATTPOCOCK_ROOT = Path(os.environ.get("MATTPOCOCK_SKILLS_DIR", str(HOME / ".agents" / "mattpocock-skills" / "skills")))
SUPERPOWERS_ROOT = HOME / ".agents" / "superpowers" / "skills"

# mattpocock/skills 精选白名单（7 核心阶段技能 + 3 必需底层支撑依赖，避免全仓 40 项撑爆技能池）
MATTPOCOCK_ALLOWLIST: tuple[str, ...] = (
    "productivity/grilling",
    "engineering/to-spec",
    "engineering/to-tickets",
    "engineering/tdd",
    "productivity/handoff",
    "engineering/improve-codebase-architecture",
    "engineering/retro",
    "engineering/codebase-design",
    "engineering/domain-modeling",
    "productivity/writing-for-agents",
)

# 全局 Agent 目录：接收 个人通用 + 公司工作区 + superpowers（若启用）
GLOBAL_AGENT_TARGETS: list[tuple[str, Path]] = [
    ("magpie", HOME / ".config" / "magpie" / "library" / "skills"),
    ("claude", HOME / ".claude" / "skills"),
    ("codex", HOME / ".codex" / "skills"),
    ("cursor", HOME / ".cursor" / "skills"),
    ("gemini", HOME / ".gemini" / "config" / "skills"),
    ("dsh", HOME / ".dsh" / "skills"),
    ("zcode", HOME / ".zcode" / "skills"),
    ("cc-switch", HOME / ".cc-switch" / "skills"),
]

# 仅同步工作区 Skill 的目录（不混入个人生活类 Skill，避免污染项目内独立 git 仓）
WORKSPACE_ONLY_TARGETS: list[tuple[str, Path]] = [
    ("home-.agents", PERSONAL_ROOT),
    ("code-.claude", Path("/Users/wa/fabu/code/.claude/skills")),
]

# 额外只读观测的保留目录（不自动写入，审计时汇报）
OBSERVED_EXTRA_ROOTS: list[tuple[str, Path]] = [
    ("code-.claude", Path("/Users/wa/fabu/code/.claude/skills")),
    ("ws-.claude", Path("/Users/wa/fabu/workspace/.claude/skills")),
]


def _scan_real_skills(root: Path) -> dict[str, Path]:
    """扫描目录内具备 SKILL.md 的实体 Skill（跳过软链与隐藏目录）。"""
    out: dict[str, Path] = {}
    if not root.is_dir():
        return out
    for p in sorted(root.iterdir(), key=lambda x: x.name):
        if p.name.startswith(".") or p.is_symlink() or not p.is_dir():
            continue
        if (p / "SKILL.md").is_file():
            out[p.name] = p.resolve()
    return out


def _scan_allowlisted_skills(root: Path, rel_paths: tuple[str, ...]) -> dict[str, Path]:
    """按精确白名单相对路径扫描嵌套分类目录中的只读外部 Skill。"""
    out: dict[str, Path] = {}
    if not root.is_dir():
        return out
    for rel in rel_paths:
        p = root / rel
        if p.is_dir() and (p / "SKILL.md").is_file():
            out[p.name] = p.resolve()
    return out


def _collect_sources(
    include_superpowers: bool,
    include_pstack: bool,
    include_mattpocock: bool,
) -> tuple[dict[str, Path], dict[str, Path], dict[str, Path], dict[str, Path], dict[str, Path]]:
    personal = _scan_real_skills(PERSONAL_ROOT)
    workspace = _scan_real_skills(WORKSPACE_ROOT)
    pstack = _scan_real_skills(PSTACK_ROOT) if include_pstack else {}
    mattpocock = _scan_allowlisted_skills(MATTPOCOCK_ROOT, MATTPOCOCK_ALLOWLIST) if include_mattpocock else {}
    superpowers = _scan_real_skills(SUPERPOWERS_ROOT) if include_superpowers else {}
    return personal, workspace, pstack, mattpocock, superpowers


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
        if not target_dir.parent.exists():
            return stats
        if not dry_run:
            target_dir.mkdir(parents=True, exist_ok=True)

    # 清理失效软链
    if prune_broken and target_dir.is_dir():
        for p in sorted(target_dir.iterdir(), key=lambda x: x.name):
            if p.is_symlink() and not p.resolve().exists():
                stats["pruned"] += 1
                print(f"  [PRUNE{' DRY' if dry_run else ''}] {label}: {p.name} (broken -> {os.readlink(p)})")
                if not dry_run:
                    p.unlink()

    for name, src in sorted(desired.items()):
        dst = target_dir / name
        # 若源和目标就是同一个目录（如 personal 在 ~/.agents/skills），跳过
        if dst.exists() and not dst.is_symlink() and dst.resolve() == src:
            stats["unchanged"] += 1
            continue
        if dst.is_symlink():
            cur_resolved = dst.resolve()
            cur_raw = os.readlink(dst)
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


def cmd_audit(include_superpowers: bool, include_pstack: bool, include_mattpocock: bool) -> int:
    personal, workspace, pstack, mattpocock, superpowers = _collect_sources(
        include_superpowers, include_pstack, include_mattpocock
    )
    print("=== 权威源汇总 ===")
    print(f"  1. 个人通用权威源   ({PERSONAL_ROOT}): {len(personal)} 个 -> {', '.join(sorted(personal)) or '(无)'}")
    print(f"  2. 公司工作区权威源 ({WORKSPACE_ROOT}): {len(workspace)} 个 -> {', '.join(sorted(workspace)) or '(无)'}")
    print(f"  3. pstack 棘轮套件  ({PSTACK_ROOT}): {len(pstack)} 个 -> {', '.join(sorted(pstack)) or '(无)'}")
    print(f"  4. mattpocock 精选  ({MATTPOCOCK_ROOT}): {len(mattpocock)}/{len(MATTPOCOCK_ALLOWLIST)} 个 -> {', '.join(sorted(mattpocock)) or '(无)'}")
    print(f"  5. 外部托管 superpowers ({SUPERPOWERS_ROOT}): {len(superpowers)} 个")

    all_global = {**superpowers, **mattpocock, **pstack, **personal, **workspace}
    print("\n=== 各 Agent 目录同步覆盖与健康度 ===")
    check_roots = [("home-.agents", PERSONAL_ROOT)] + GLOBAL_AGENT_TARGETS + OBSERVED_EXTRA_ROOTS
    seen_paths: set[Path] = set()
    for label, root in check_roots:
        if root in seen_paths or not root.exists():
            continue
        seen_paths.add(root)
        reals, links, broken = [], [], []
        for p in sorted(root.iterdir(), key=lambda x: x.name):
            if p.name.startswith("."):
                continue
            if p.is_symlink():
                if not p.resolve().exists():
                    broken.append(p.name)
                else:
                    links.append(p.name)
            elif p.is_dir():
                reals.append(p.name)
        present = set(reals) | set(links)
        if label in ("code-.claude", "ws-.claude"):
            missing_note = "（独立保留目录）"
        else:
            missing = sorted(set(all_global) - present)
            missing_note = "完整同步 ✓" if not missing else f"缺少 {len(missing)} 个: {', '.join(missing[:6])}"
        b_note = f" | 失效链={len(broken)}" if broken else ""
        print(f"  {label:14s} | 实体={len(reals):2d} | 软链={len(links):2d}{b_note} | {missing_note}")

    # 检查是否存在散落在非权威源的实体 Skill（排除 synced 等外部池）
    stray = []
    for label, root in GLOBAL_AGENT_TARGETS:
        if not root.is_dir():
            continue
        for p in sorted(root.iterdir(), key=lambda x: x.name):
            if p.name.startswith(".") or p.is_symlink() or not p.is_dir():
                continue
            if (p / "SKILL.md").is_file():
                stray.append((label, str(p)))
    if stray:
        print("\n=== 警告：以下 Agent 目录中仍有未收口的实体 Skill ===")
        for lbl, fp in stray:
            print(f"  ! [{lbl}] {fp}")
    else:
        print("\n=== 实体收口检查：全部 Agent 目录均为纯净软链（0 散落实体） ✓ ===")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit and sync authoritative skills to all local Agent skill directories.")
    ap.add_argument("--audit", action="store_true", help="Read-only inventory and coverage check")
    ap.add_argument("--dry-run", action="store_true", help="Preview changes without modifying symlinks")
    ap.add_argument("--no-superpowers", action="store_true", help="Do not sync ~/.agents/superpowers/skills")
    ap.add_argument("--no-pstack", action="store_true", help="Do not sync ~/.agents/pstack/skills")
    ap.add_argument("--no-mattpocock", action="store_true", help="Do not sync ~/.agents/mattpocock-skills/skills allowlist")
    ap.add_argument("--no-prune", action="store_true", help="Do not remove broken symlinks")
    args = ap.parse_args()

    inc_sp = not args.no_superpowers
    inc_ps = not args.no_pstack
    inc_mp = not args.no_mattpocock
    if args.audit:
        return cmd_audit(inc_sp, inc_ps, inc_mp)

    personal, workspace, pstack, mattpocock, superpowers = _collect_sources(inc_sp, inc_ps, inc_mp)
    # 优先级：workspace > personal > pstack > mattpocock > superpowers（同名时不互相覆盖实体）
    global_desired = {**superpowers, **mattpocock, **pstack, **personal, **workspace}

    print(
        f"同步源：个人通用={len(personal)} | 公司工作区={len(workspace)} | "
        f"pstack={len(pstack)} | mattpocock={len(mattpocock)} | superpowers={len(superpowers)} (dry_run={args.dry_run})"
    )
    for label, tdir in GLOBAL_AGENT_TARGETS:
        st = _sync_target(label, tdir, global_desired, dry_run=args.dry_run, prune_broken=not args.no_prune)
        print(f"  {label:14s}: +{st['created']} 新建, ~{st['updated']} 更新, ={st['unchanged']} 一致, 跳过实体={st['skipped_real']}, 清理失效={st['pruned']}")

    for label, tdir in WORKSPACE_ONLY_TARGETS:
        # home-.agents 同步工作区 + pstack + mattpocock + superpowers，code-.claude 仅同步工作区自建
        desired = {**superpowers, **mattpocock, **pstack, **workspace} if label == "home-.agents" else workspace
        st = _sync_target(label, tdir, desired, dry_run=args.dry_run, prune_broken=not args.no_prune)
        print(f"  {label:14s}: +{st['created']} 新建, ~{st['updated']} 更新, ={st['unchanged']} 一致, 跳过实体={st['skipped_real']}, 清理失效={st['pruned']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
