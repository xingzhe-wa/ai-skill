#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify-ai-skill Doctor：便携性静态与行为探针检查（纯标准库，只读 + 临时目录内自清理探针）。

每条规则对应一次本仓真实发生过的缺陷（2026-12-21 Windows 首启事故与对抗审查发现），
在 Mac 上维护时提前拦截「会破坏 Windows 的改动」与「会破坏 Mac 的兼容性改动」。

用法：
  python3 scripts/verify/doctor_portability.py               # 10 条 AST+行为规则
  python3 scripts/verify/doctor_portability.py --probe-links # 加做链接形态往返探针
退出码：0 = DOCTOR: PASS；1 = DOCTOR: FAIL (n)。证据输出直接走 stdout，验收时重定向落盘。
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import os
import shutil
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


def _find_func(tree: ast.AST, name: str, *, cls_name: str | None = None) -> ast.FunctionDef | None:
    if cls_name is not None:
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == cls_name:
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name == name:
                        return item
        return None
    for node in getattr(tree, "body", []):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    return None


def _has_os_environ_spread(func_node: ast.FunctionDef | None) -> bool:
    if func_node is None:
        return True
    for node in ast.walk(func_node):
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if k is None and isinstance(v, ast.Attribute):
                    if isinstance(v.value, ast.Name) and v.value.id == "os" and v.attr == "environ":
                        return True
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "copy":
                val = node.func.value
                if isinstance(val, ast.Attribute) and isinstance(val.value, ast.Name) and val.value.id == "os" and val.attr == "environ":
                    return True
    return False


def _probe_env_home(mod) -> bool:
    saved = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE")}
    try:
        os.environ["HOME"] = "/tmp/probe-home-only"
        os.environ["USERPROFILE"] = "/tmp/probe-userprofile"
        first = mod._env_home() == Path("/tmp/probe-home-only")
        os.environ.pop("HOME", None)
        second = mod._env_home() == Path("/tmp/probe-userprofile")
        return first and second
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _probe_ceiling_boundary(mod) -> bool:
    tmp = Path(tempfile.mkdtemp(prefix="doctor-ceiling-probe-"))
    try:
        host_like = tmp / "host-profile"
        (host_like / ".agents").mkdir(parents=True)
        (host_like / ".agents" / ".ai-skill-install.json").write_text('{"version":1}', encoding="utf-8")
        sandbox = host_like / "AppData" / "Local" / "Temp" / "sandbox"
        sub = sandbox / "proj"
        sub.mkdir(parents=True)
        shared_home = tmp / "shared-home"
        (shared_home / "users" / "colleague").mkdir(parents=True)

        rp, receipt, err = mod._discover_receipt(
            explicit_receipt=None,
            cwd=sub,
            env_home=shared_home,
            ceiling_dirs={sandbox},
        )
        return rp is None and receipt is None and bool(err and "FAIL-CLOSED" in err)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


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
    eng_tree = ast.parse(src, filename=str(ENGINE))
    tsrc = TESTS.read_text(encoding="utf-8")
    tst_tree = ast.parse(tsrc, filename=str(TESTS))

    # R1 [事故源 2026-12-21：import pwd 让 Windows 启动即 ModuleNotFoundError]
    bare_pwd = any(
        isinstance(n, ast.Import) and any(a.name == "pwd" for a in n.names)
        or isinstance(n, ast.ImportFrom) and n.module == "pwd"
        for n in eng_tree.body
    )
    try_pwd = any(
        isinstance(n, ast.Try)
        and any(isinstance(s, ast.Import) and any(a.name == "pwd" for a in s.names) for s in n.body)
        and any(
            isinstance(h.type, ast.Name) and h.type.id == "ImportError"
            for h in n.handlers
        )
        for n in eng_tree.body
    )
    check("R1-pwd-tryimport", (not bare_pwd) and try_pwd,
          "pwd 必须 try-import，禁止顶层裸 import（Windows 无此模块）")

    # R2 [事故源：GBK 控制台下 print('✓') UnicodeEncodeError；支持单双引号与大小写等价写法]
    main_fn = _find_func(eng_tree, "main")
    ok2 = False
    if main_fn is not None:
        for node in ast.walk(main_fn):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "reconfigure":
                for kw in node.keywords:
                    if kw.arg == "encoding" and isinstance(kw.value, ast.Constant) and str(kw.value.value).lower() == "utf-8":
                        ok2 = True
    check("R2-utf8-reconfigure", ok2, 'main() 必须对 stdout/stderr reconfigure(encoding="utf-8")')

    # R3 [事故源：测试只注入 HOME 时 Path.home() 崩溃 / USERPROFILE 缺失]
    ok3 = _find_func(eng_tree, "_env_home") is not None and _probe_env_home(mod)
    check("R3-env-home-fallback", ok3, "_env_home 必须按 HOME→USERPROFILE→Path.home() 顺序兜底（实测探针）")

    # R4 [事故源：junction 不被 is_symlink 识别 → 误判实体/误清失效链]
    ok4 = (
        _find_func(eng_tree, "_is_link") is not None
        and "FILE_ATTRIBUTE_REPARSE_POINT" in src
        and "st_file_attributes" in src
        and "_winapi.CreateJunction" in src
    )
    check("R4-junction-aware", ok4,
          "_is_link 必须 reparse 属性感知 junction，_make_link 必须有 CreateJunction 降级分支")

    # R5 [事故源（对抗审查实证）：lowercase/casefold 改造把 /Users/<u>/proj 误判 workspace-isolated，破坏 Mac]
    infer_fn = _find_func(eng_tree, "_infer_install_mode")
    has_fold = infer_fn is None or any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("lower", "casefold")
        for n in ast.walk(infer_fn)
    )
    sys_home_probe = Path("/Users/alice")
    probe5 = (
        not has_fold
        and mod._infer_install_mode(Path("/Users/alice/proj"), system_home=sys_home_probe, shared_account=False) == "global"
        and mod._infer_install_mode(Path("/home/alice"), system_home=sys_home_probe, shared_account=False) == "global"
        and mod._infer_install_mode(Path("/Users/alice/workspace"), system_home=sys_home_probe, shared_account=False) == "workspace-isolated"
        and mod._infer_install_mode(Path("/home/shared/users/alice/workspace"), system_home=sys_home_probe, shared_account=False) == "workspace-isolated"
    )
    check("R5-install-mode-case-sensitive", probe5,
          "_infer_install_mode 禁止 .lower()/.casefold() 且依赖倒置纯函数探针全对")

    # R6 [事故源（对抗审查实证）：测试子进程/git 夹具全量继承让 GIT_DIR 改道 git、PYTHONPATH 阴影 import]
    sub_env_fn = _find_func(tst_tree, "_subprocess_env")
    git_fn = _find_func(tst_tree, "_git")
    ok6 = (
        sub_env_fn is not None
        and git_fn is not None
        and not _has_os_environ_spread(sub_env_fn)
        and not _has_os_environ_spread(git_fn)
        and '"PYTHONIOENCODING"' in tsrc
    )
    check("R6-test-env-whitelist", ok6,
          "测试 _subprocess_env 与 _git 均必须保持环境变量白名单，禁止 **os.environ / os.environ.copy()")

    # R7 [事故源：沙箱放仓库内使回执查找链扫过仓库与上层祖先]
    ok7 = ".tmp-test" not in tsrc and "TemporaryDirectory" in tsrc
    check("R7-sandbox-not-in-repo", ok7,
          "测试沙箱必须用系统 Temp（TemporaryDirectory），禁止搬进仓库内部")

    # R8 [事故源：Windows Temp 在 %USERPROFILE% 子树 → 必须靠 Ceiling Directory 截断阻断回执劫持]
    ok8 = (
        "AI_SKILL_CEILING_DIRS" in src
        and "AI_SKILL_CEILING_DIRS" in tsrc
        and _probe_ceiling_boundary(mod)
    )
    check("R8-ceiling-hijack-guard", ok8,
          "_discover_receipt 与测试沙箱必须启用 AI_SKILL_CEILING_DIRS 天花板防劫持边界（实测阻断）")

    # R9 [事故源：测试断言裸用 is_symlink() 在 Windows junction 上误判]
    test_cls = next((n for n in tst_tree.body if isinstance(n, ast.ClassDef) and n.name == "TestAiSkillEngine"), None)
    raw_is_symlink_in_tests = test_cls is None or any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "is_symlink"
        for n in ast.walk(test_cls)
    )
    ok9 = _find_func(tst_tree, "_is_link") is not None and not raw_is_symlink_in_tests
    check("R9-test-link-helper", ok9, "TestAiSkillEngine 禁止直接调用 .is_symlink()，统一走 junction 感知的 _is_link")

    # R10 [事故源：引擎 main() 的 home 解析必须走 _env_home]
    ok10 = False
    if main_fn is not None:
        for node in main_fn.body:
            if (
                isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "home" for t in node.targets)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name)
                and node.value.func.id == "_env_home"
            ):
                ok10 = True
    check("R10-main-env-home", ok10, "main() 的 home 必须取自 _env_home()，禁止内联 Path.home() 公式")

    # 探针：链接形态往返（Windows 用 junction / Mac 用 symlink，两平台 PASS 判据不同属预期）
    if args.probe_links:
        tmp = Path(tempfile.mkdtemp(prefix="doctor-link-probe-"))
        try:
            target = tmp / "t"
            target.mkdir()
            link = tmp / "l"
            mod._make_link(target, link)
            ok_probe = mod._is_link(link) and (link / "..").resolve() == tmp.resolve() and link.resolve() == target.resolve()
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
