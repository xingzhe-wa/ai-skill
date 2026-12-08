---
name: pull-all-repos
description: 递归查找指定目录下所有 git 仓库并基于当前分支批量 pull。适用于"把某个目录下所有 git 仓 pull 一下"、"批量更新本地仓库"等场景。
---

# Pull All Repos

批量递归拉取目录下所有 git 仓库的最新代码。

## 使用方法

运行脚本：

```bash
/Users/wa/.codex/skills/pull-all-repos/pull_all_repos.sh [根目录] [搜索深度]
```

- `根目录`：可选，默认 `/Users/wa/fabu/code`
- `搜索深度`：可选，默认 `4`

### 示例

```bash
# 默认：拉取 /Users/wa/fabu/code 下所有仓库（深度 4）
/Users/wa/.codex/skills/pull-all-repos/pull_all_repos.sh

# 指定目录和深度
/Users/wa/.codex/skills/pull-all-repos/pull_all_repos.sh /path/to/repos 3
```

## 脚本行为

1. 递归查找目标目录下所有含 `.git` 的仓库（至指定深度）
2. 逐仓库执行 `git pull --ff-only`（基于当前分支）
3. 对分歧分支自动降级为 `git pull --no-rebase`（merge 策略）
4. 忽略列表中的仓库直接跳过（如 `cad_geojson_export` 为本地私有仓）
5. 无上游跟踪 / 远程分支不存在的仓库安全跳过
6. 输出彩色汇总：成功 / 跳过 / 失败列表

## 修改忽略列表

编辑脚本中 `IGNORE_LIST` 数组，添加不需要 pull 的仓库名：

```bash
IGNORE_LIST=(
  "cad_geojson_export"
  # 添加更多...
)
```

## 输出示例

```
===== fms/ai-pipeline [branch: master] =====
  🔄 updated:
     From git.fabu.ai:fms/ai-pipeline
        f15fdfd..0348f6d  master -> origin/master
     Fast-forward

==========================================
📊 汇总: 成功 58 / 跳过 5 / 失败 0
```
