#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify-ai-skill Doctor：便携性静态检查（纯标准库，只读 + 临时目录内自清理探针）。

每条规则对应一次本仓真实发生过的缺陷（日期 = 2026-12-21 Windows 首启事故与对抗审查发现），
在 Mac 上维护时提前拦截「会破坏 Windows 的改动」与「会破坏 Mac 的兼容性改动」。

用法：
  python3 scripts/verify/doctor_portability.py               # 10 条静态规则
  python3 scripts/verify/doctor_portability.py --probe-links # 加做链接形态往返探针
退出码：0 = DOCTOR: PASS；1 = DOCTOR: FAIL (n)。证据输出直接走 stdout，验收时重定向落盘。
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ENGINE = REPO_ROOT / "scripts" / "ai_skill.py"
TESTS = REPO_ROOT / "scripts" / "tests" / "test_ai_skill.py"
IS_WINDOWS = sys.platform == "win32"

failures: list[str] = []


def check(rule_id: str, ok: bool, detail: str) -> None:
    tag = "PASS" if ok else "FAIL"
    print(f"[{tag}] {rule_id}: {detail}")
    if not ok:
        failures.append(rule_id)


def load_engine():
    src = ENGINE.read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("engine_under_verify", ENGINE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["engine_under_verify"] = mod
    spec.loader.exec_module(mod)
    return src, mod


def main() -> int:
    # 与引擎同款保护：本脚本自己也要遵守 R2（GBK 控制台输出中文/符号防 UnicodeEncodeError）
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe-links", action="store_true", help="加做链接形态往返探针")
    args = ap.parse_args()

    src, mod = load_engine()

    # R1 [事故源 2026-12-21：import pwd 让 Windows 启动即 ModuleNotFoundError]
    check("R1-pwd-tryimport", bool(re.search(r"try:\s*\n\s*import pwd", src)) and "except ImportError" in src,
          "pwd 必须 try-import，禁止顶层裸 import（Windows 无此模块）")

    # R2 [事故源：GBK 控制台下 print('✓') UnicodeEncodeError]
    check("R2-utf8-reconfigure", 'reconfigure(encoding="utf-8"' in src,
          'main() 必须对 stdout/stderr reconfigure(utf-8)')

    # R3 [事故源：测试只注入 HOME 时 Path.home() 崩溃 / USERPROFILE 缺失]
    ok3 = bool(re.search(r'def _env_home\(\).*?for var in \("HOME", "USERPROFILE"\)', src, re.S))
    check("R3-env-home-fallback", ok3, "_env_home 必须按 HOME→USERPROFILE→Path.home() 顺序兜底")

    # R4 [事故源：junction 不被 is_symlink 识别 → 误判实体/误清失效链]
    ok4 = ('def _is_link(' in src and 'FILE_ATTRIBUTE_REPARSE_POINT' in src
           and 'st_file_attributes' in src and "_winapi.CreateJunction" in src)
    check("R4-junction-aware", ok4,
          "_is_link 必须 reparse 属性感知 junction，_make_link 必须有 CreateJunction 降级分支")

    # R5 [事故源（对抗审查实证）：lowercase 改造把 /Users/<u>/proj 误判 workspace-isolated，破坏 Mac]
    mode_body = re.search(r"def _infer_install_mode\(.*?return \"global\"", src, re.S)
    has_lower = bool(mode_body and ".lower()" in mode_body.group(0))
    check("R5-install-mode-case-sensitive", not has_lower,
          '_infer_install_mode 禁止 .lower()（/Users 大写 与共享账号 users 小写 靠大小写区分）')

    # R6 [事故源（对抗审查实证）：测试子进程全量继承让 GIT_DIR 改道 git、PYTHONPATH 阴影 import]
    tsrc = TESTS.read_text(encoding="utf-8")
    ok6 = ('"PYTHONIOENCODING"' in tsrc
           and not re.search(r'\*\*os\.environ,\s*\n\s*"HOME"', tsrc)
           and 'os.environ.get("PATH"' in tsrc)
    check("R6-test-env-whitelist", ok6,
          "测试 _subprocess_env 必须保持 PATH/HOME 白名单，禁止 **os.environ 全量继承")

    # R7 [事故源：沙箱放仓库内使回执查找链扫过仓库与上层祖先]
    ok7 = ".tmp-test" not in tsrc
    check("R7-sandbox-not-in-repo", ok7,
          "测试沙箱必须用系统 Temp，禁止搬进仓库内部（回执祖先链会扫仓库）")

    # R8 [事故源：Windows Temp 在 %USERPROFILE% 子树 → 真实回执可被命中]
    ok8 = "skipTest" in tsrc and "--dry-run" in tsrc and "receipt" in tsrc.lower()
    check("R8-t9-hijack-guard", ok8,
          "T9 必须先 dry-run 探测祖先回执、前提不成立时 skipTest（防测试命中真实安装）")

    # R9 [事故源：测试断言裸用 is_symlink() 在 Windows junction 上误判]
    ok9 = "def _is_link" in tsrc and not re.search(r"\.is_symlink\(\)\)\s*$", tsrc, re.M)
    check("R9-test-link-helper", ok9, "测试必须用 junction 感知的 _is_link 助手断言链接")

    # R10 [事故源：引擎 main() 的 home 解析必须走 _env_home]
    ok10 = re.search(r"def main\(.*?\n\s+home = _env_home\(\)", src, re.S) is not None
    check("R10-main-env-home", ok10, "main() 的 home 必须取自 _env_home()，禁止内联 Path.home() 公式")

    # 探针：链接形态往返（Windows 用 junction / Mac 用 symlink，两平台 PASS 判据不同属预期）
    if args.probe_links:
        tmp = Path(tempfile.mkdtemp(prefix="doctor-link-probe-"))
        try:
            target = tmp / "t"
            target.mkdir()
            link = tmp / "l"
            mod._make_link(target, link)
            ok_probe = mod._is_link(link) and (link / ".." ).resolve() == tmp.resolve() and link.resolve() == target.resolve()
            # 悬空链：删目标后 _link_resolved 必须返回 None（失效链清理的前提）
            probe2 = tmp / "t2"
            probe2.mkdir()
            link2 = tmp / "l2"
            mod._make_link(probe2, link2)
            shutil.rmtree(probe2)
            dangling_ok = mod._link_resolved(link2) is None and mod._is_link(link2)
            check("P1-make-is-link-roundtrip", ok_probe,
                  f"_make_link→_is_link→resolve 往返一致（本平台形态：{'junction' if IS_WINDOWS else 'symlink'}）")
            check("P2-dangling-detected", dangling_ok, "悬空链接必须被 _link_resolved 判 None 且仍被 _is_link 识别")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    print()
    if failures:
        print(f"DOCTOR: FAIL ({len(failures)}) -> {', '.join(failures)}")
        return 1
    print("DOCTOR: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
