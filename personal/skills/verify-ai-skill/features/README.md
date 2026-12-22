# verify-ai-skill 功能地图索引

本目录是 ai-skill 统一引擎的**活功能地图**：每个核心功能一篇精简卡，固定 4 节结构（子功能范围 / 到达路径 / 驱动与实证断言 / Gotchas）。每次大迭代后用 `/maintain-verification-skill` 同步，防止文档与代码漂移。

| # | 功能卡 | 覆盖命令/代码 | 事故防线 |
|---|---|---|---|
| 1 | [bootstrap-首启自举](bootstrap-first-run.md) | `bootstrap` / `_clone_upstream` / `_write_install_receipt` | R1–R4（pwd/编码/HOME/junction） |
| 2 | [sync-铺链与幂等](sync-idempotent-links.md) | `sync` / `_sync_target` / `_make_link` | R4 R9（junction 识别与链接契约） |
| 3 | [fail-closed-白名单校验](fail-closed-allowlist.md) | `update` / `_scan_and_validate_upstream` | T4（上游缺件拒铺链） |
| 4 | [self-update-回执驱动](self-update-receipt.md) | `self-update` / `_discover_receipt` / T6–T10 | R7 R8（天花板边界与沙箱防劫持） |
| 5 | [install-mode-安装模式判定](install-mode-detection.md) | `_infer_install_mode` / `_detect_shared_account` | R5（大小写敏感红线 + 依赖倒置） |

## 验收总入口

见 [SKILL.md](../SKILL.md)：Doctor（`scripts/verify/doctor_portability.py`）+ 全量回归（T1–T10）+ 平台期望矩阵。

## 维护规则

- 每条 Doctor 规则（R1–R10）必须能在至少一篇功能卡的「驱动与实证断言」里被触发验证，否则该规则视为死代码；
- 功能卡里的命令必须可直接复制执行；跑不通的路径如实写进 Gotchas，严禁为了绿灯削弱验收路径。
