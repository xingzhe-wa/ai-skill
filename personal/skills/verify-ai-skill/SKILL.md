---
name: verify-ai-skill
description: ai-skill 仓的跨平台活功能地图与实证验收。在 Mac 上维护本仓、改动 scripts/ai_skill.py 或 scripts/tests/test_ai_skill.py、或改任何与 Windows/junction/HOME/编码相关的平台分支后必须跑；提交前全绿才允许 commit。触发词：「验收本仓」「verify ai-skill」「改了引擎/测试帮我确认没改坏」「Windows 兼容性检查」「跨平台回归」。
---

# verify-ai-skill — 单仓 Skill 引擎跨平台实证验收

**本 Skill 存在的原因**：2026-12-21 在 Windows 工作机上首启本引擎，连环踩中 5 类「在 Mac 上永远发现不了」的缺陷（Unix 专属 import、GBK 管道编码崩溃、junction 不被识别、HOME 变量差异、大小写敏感路径误判）。对抗审查（/interrogate）又实证了 2 处差点破坏 Mac 语义的改动（lowercase 误判 /Users 路径、测试子进程环境泄漏）。本验收把每一次事故变成一条可重复运行的检查，**在 Mac 上维护时也能提前发现会破坏 Windows 的改动，以及会破坏 Mac 的"兼容性"改动**。

**平台分工事实**（本验收的地基）：Mac（作者主力维护机）负责写代码与全量 T1–T9；Windows 工作机负责首启/日常真实同步。两侧各有对方覆盖不到的盲区，本 Skill 的静态 Doctor 在 Mac 上就能拦截绝大多数 Windows 侧回归。

## 平台期望矩阵（验收断言的唯一权威）

| 维度 | Mac/Linux 期望 | Windows 期望 |
|---|---|---|
| 逻辑锚点三层拓扑 | `$VOLUME_ANCHOR`=`/`、`$USER_HOME`=`$HOME`（在卷根下）、`$TEMP_ROOT`=`/var/folders` 或 `/tmp`（在 `$USER_HOME` 外） | `$VOLUME_ANCHOR`=`C:\` / `D:\`（`Path.anchor`，支持跨卷工作区）、`$USER_HOME`=`%USERPROFILE%`、`$TEMP_ROOT`=`%TEMP%`（在 `$USER_HOME` 子树内） |
| 链接形态 | symlink（`p.is_symlink()` 为真） | junction（`_is_link()` 为真，`is_symlink()` 可能为 False） |
| `_make_link` 分支 | `dst.symlink_to(src)` | `_winapi.CreateJunction`（无需特权） |
| `_env_home()` | `HOME` | `HOME` 优先、`USERPROFILE` 兜底（测试只注入 HOME 时必须能解析） |
| `pwd` 模块 | 存在，`_real_system_home` 走 getpwuid | ImportError → `pwd is None` → 回退 `Path.home()` |
| stdout/stderr | UTF-8（默认） | 强制 `reconfigure(encoding="utf-8")`（GBK 控制台防 ✓ 崩溃） |
| `_infer_install_mode` | **大小写敏感**（`/Users` ≠ `users`）；支持注入 `system_home`/`shared_account` 纯函数校验 | 同左（`<Drive>:\Users\<user>` 在敏感比较下本就正确） |
| 向上遍历天花板 | `AI_SKILL_CEILING_DIRS`（`os.pathsep` 分隔）或到达 `$VOLUME_ANCHOR` 即止 | 同左；沙箱注入 `AI_SKILL_CEILING_DIRS` 阻断 `%TEMP%` 向上穿透 `%USERPROFILE%`，**T1–T10 全绿 0 skip** |
| 测试子进程与 `_git` env | `_subprocess_env` 与 `_git` 均走白名单（`PATH/HOME/PYTHONIOENCODING` + Windows 系统变量），`GIT_DIR`/`PYTHONPATH` 必须被隔离 | 同左 |
| `git push` | 直推 | 遇 HTTP2 断连用 `git -c http.version=HTTP/1.1 -c http.postBuffer=524288000 push`（仅网络备查，不是代码要求） |

## 1. Launch（启动与就绪）

本仓没有常驻服务；「启动」= 引擎以隔离沙箱方式完成一次完整 bootstrap。业务就绪判据**不是命令退出码 0**，而是下列全部成立：

```bash
# Mac/Linux 隔离沙箱自举演练（严禁对真实 $USER_HOME 直接运行）
TMP_SANDBOX=$(mktemp -d)
HOME="$TMP_SANDBOX/home" AI_SKILL_CEILING_DIRS="$TMP_SANDBOX" \
  python3 scripts/ai_skill.py bootstrap --manifest manifest.json --agents dsh --create-missing --offline
```

1. 退出码 0；
2. 沙箱 `$TMP_SANDBOX/home/.dsh/skills/wuan-mode/SKILL.md` 可读；
3. `.dsh/skills/tdd`（在线模式）或 `.dsh/skills/wuan-mode`（离线模式）是链接（Mac 用 `is_symlink()` 判，Windows 用 reparse 属性判，测试助手 `_is_link` 两平台统一）；
4. 回执 `$TMP_SANDBOX/home/.agents/.ai-skill-install.json` 落盘且 `mode` 为 `global`（若宿主机存在 `~/users` 或 `AI_SKILL_SHARED_ACCOUNT=1` 则为 `workspace-isolated`）。

**严禁对本机真实 `~/.agents` 直接跑 bootstrap 来"验收"**——那会重铺真实 Agent 目录（虽有实体保护，但会留下与会话无关的变更）。验收只碰隔离 `$TMP_SANDBOX` 或 unittest 沙箱。

## 2. Doctor（只读体检，30 秒拦截历史事故）

```bash
python3 scripts/verify/doctor_portability.py
```

- 只读静态扫描 + 纯函数探针，零网络、零写入（链接探针在临时目录内创建并在退出前删除）；
- 每条规则对应一次真实事故（见脚本内 `# [事故源]` 注释），退出码 0 = 全过，非 0 = 有回归，stdout 末行给出 `DOCTOR: PASS` / `DOCTOR: FAIL (n)`；
- 开工前、提交前、改完引擎/测试后各跑一次。

## 3. Drive（驱动配方）

### D1 全量回归（最强证据，约 4s–40s）

```bash
python3 -m unittest scripts.tests.test_ai_skill -v
```

- T1–T10 期望：**Mac/Linux 8/8 OK；Windows 8/8 OK（0 skipTest）**；
- 任何 FAIL 先看是不是平台期望差异（对照上表），确认是真缺陷才改代码；严禁为了让绿灯改断言。

### D2 链接形态实证（Windows 语义抽查，可在 Mac 上跑探针部分）

```bash
python3 scripts/verify/doctor_portability.py --probe-links   # 含 _make_link/_is_link 往返探针
```

### D3 真实机同步冒烟（仅 Windows 工作机执行；Mac 跳过此项）

```bash
python scripts\ai_skill.py audit        # 只读
python scripts\ai_skill.py sync         # 本地铺链（offline，不联网）
```

- 证据判据：各 Agent 目录「完整同步 ✓」、`0 散落实体`、重跑 `sync` 输出 `+0 新建, ~0 更新`（幂等）。

### D4 幂等与实体保护抽查（包含在 D1 的 T2/T5 内，勿单独重造）

T2 = 二次 bootstrap 严格幂等；T5 = 同名实体目录绝不被覆盖。断言失败即停，不重试、不放宽。

## 4. Evidence（证据标准与落盘）

- 证据落盘到 `<repo>/.verify-evidence/<UTC 时间戳>/`：`doctor.txt`（Doctor 全输出）、`unittest.txt`（D1 全输出）、`summary.md`（平台、Python 版本、T9 跳过原因、结论一行）；
- **有效性红线**：D1 必须是真实 `python3 -m unittest` 的完整输出——模拟模式（mock 运行）实际跳过了真实子进程拉起与 git 操作，不能作为「测试通过」的证据，只允许标注 `MOCK` 存档；本验收流程中不存在需要 dry-run 的外部破坏性动作（沙箱隔离已保证），因此**禁止以 dry-run 代替实跑**；
- 断言文字证据必须与平台期望矩阵逐条对得上号，不能只写 "ok"。

## 5. Cleanup（隔离清理）

- unittest 与 Doctor 均自清理沙箱；验收脚本只清理**自己本次创建**的 `<repo>/.verify-evidence/<时间戳>` 之外的临时物（Doctor 的链接探针目录）；
- 绝不按进程名/目录名批量删除（会误伤并行运行的其他验证）；绝不删除 `.verify-evidence` 下的任何产物；
- Windows 上若 `.tmp-test` 或 Evidence 目录删不掉（文件占用），如实报告残留路径，不重试暴力删除。

## 6. Helpers（辅助脚本）

```bash
# 便携性 Doctor：10 条静态规则 + 链接往返探针（--probe-links 启用探针）
python3 scripts/verify/doctor_portability.py [--probe-links]
```

- 直接执行即可，无第三方依赖（纯标准库）；规则详情见脚本头部注释，每条注明事故来源与日期。

## 已知前置与踩坑（验收本身的 Gotchas）

- **严禁为验证 Doctor 而修改被测文件**（哪怕事后恢复）：负向对照实验只能在临时目录里对引擎副本做——本机实测 PowerShell 5.1 `Get-Content|Set-Content` 会按 GBK 往返写坏无 BOM 的 UTF-8 文件，git restore 后才复原（2026-12-21 真实事故）；
- Mac 上跑 D1 若 Temp 所在卷异常导致沙箱创建失败，先 `ls $TMPDIR` 确认可写，不要改沙箱位置来绕；
- Windows 上跑 D1 前不要在本会话 shell 里 `set GIT_DIR=...`——白名单 env 会隔离它，但别给排查添噪音；
- Doctor 的探针在无 symlink 特权的 Windows 上用 junction 验证，在 Mac 上用 symlink 验证——两平台 PASS 判据不同属预期，不是 flake；
- `python3` vs `python`：Mac 用 `python3`，Windows 用 `python`；下文脚本调用按当前平台替换。
