# sync 铺链与幂等

## 子功能范围（Sub-features）
- 按优先级合并本地源与上游源为期望全集（同名高层覆盖低层）
- 既有链接指向一致 → unchanged；指向漂移 → update；实体目录 → 永远 SKIP REAL 不覆盖
- 失效链接清理（prune，`--no-prune` 可关）；`~/.agents/skills` 汇总视图维护
- Windows 无 symlink 特权时自动降级 junction

## 用户视角到达路径（How to get to it）
- 入口：`python3 scripts/ai_skill.py sync`（纯本地 offline）/ `audit`（只读体检）
- 前置条件：已 bootstrap（有回执与上游缓存）

## 驱动与实证断言（Driving & Proof）
1. 驱动：T2（二次 bootstrap 严格幂等）+ T5（预放同名实体目录后断网 bootstrap）
2. 断言：T2 输出含 `+0 新建, ~0 更新`；T5 实体文件内容保持 `USER LOCAL ENTITY` 原文、`跳过实体=1`
3. 链接契约探针（R4 R9 防线）：`python3 scripts/verify/doctor_portability.py --probe-links` → P1 往返一致、P2 悬空链必须被 `_link_resolved` 判 None 且 `_is_link` 仍识别（Windows 上 `is_symlink()` 对 junction 返回 False，裸用会误清链接——本次事故的根源）
4. 证据保存：`<repo>/.verify-evidence/<ts>/{unittest.txt,doctor.txt}`

## 已知前置与踩坑（Gotchas）
- audit 显示某 Agent「未检测到客户端（跳过）」属预期（本机未装该 Agent），不算覆盖缺口
- Windows 上 audit 输出「软链=57」的「软链」实为 junction，名称沿用引擎文案，勿据此改断言
- 实体保护是硬红线：任何 SKIP REAL 输出都不代表失败；只有断言实体内容被改写才是 T5 失败
