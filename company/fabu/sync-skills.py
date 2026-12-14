#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""飞步工作站兼容同步薄壳：转发至仓根统一引擎 scripts/ai_skill.py --profile company/fabu/profile.json。

保留全部历史 CLI 参数（--audit / --dry-run / --no-superpowers / --no-pstack / --no-mattpocock / --no-prune），
并新增 --update 支持一键拉取全部 runtime 外部源最新提交。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _locate_ai_skill_repo() -> Path:
    # 1. 环境变量显式覆盖
    if os.environ.get("AI_SKILL_REPO"):
        return Path(os.environ["AI_SKILL_REPO"]).expanduser().resolve()
    # 2. 从当前脚本所在仓库定位（位于 company/fabu/sync-skills.py 时）
    here = Path(__file__).resolve()
    cand = here.parent.parent.parent
    if (cand / "scripts" / "ai_skill.py").is_file() and (cand / "manifest.json").is_file():
        return cand
    # 3. 从 ~/.agents/pstack/skills 指针反推仓库根（脚本被拷贝到 ~/.agents/sync-skills.py 时）
    pointer = Path.home() / ".agents" / "pstack" / "skills"
    if pointer.exists():
        p_repo = pointer.resolve().parent.parent
        if (p_repo / "scripts" / "ai_skill.py").is_file() and (p_repo / "manifest.json").is_file():
            return p_repo
    raise FileNotFoundError(
        "未找到 ai-skill 仓库根目录；请设置环境变量 AI_SKILL_REPO=/path/to/ai-skill 或直接运行 python3 <ai-skill>/scripts/ai_skill.py"
    )


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    repo = _locate_ai_skill_repo()
    engine = repo / "scripts" / "ai_skill.py"
    profile = repo / "company" / "fabu" / "profile.json"

    if "--audit" in raw:
        cmd = "audit"
        rest = [a for a in raw if a != "--audit"]
    elif "--update" in raw:
        cmd = "update"
        rest = [a for a in raw if a != "--update"]
    else:
        cmd = "bootstrap"
        rest = raw

    full_cmd = [sys.executable, str(engine), cmd, "--profile", str(profile), *rest]
    return subprocess.run(full_cmd).returncode


if __name__ == "__main__":
    raise SystemExit(main())
