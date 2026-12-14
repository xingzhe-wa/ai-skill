---
name: pull-all-repos
description: 递归查找指定目录下所有 git 仓库并基于当前分支批量 pull。适用于"把某个目录下所有 git 仓 pull 一下"、"批量更新本地仓库"等场景。
---

# Pull All Repos

批量递归拉取目录下所有 git 仓库的最新代码。

## 使用方法

运行同目录脚本 `pull_all_repos.sh`：

```bash
<skill-dir>/pull_all_repos.sh [根目录] [搜索深度]
```

- `根目录`：可选，优先取第 1 参数，其次取环境变量 `PULL_ALL_REPOS_DIR`，默认当前目录 `.`
- `搜索深度`：可选，默认 `4`
- `忽略列表`：可选，通过环境变量 `PULL_ALL_REPOS_IGNORE="repoA,repoB"` 逗号指定需跳过的仓库名

### 示例

```bash
# 拉取当前目录下所有仓库（深度 4）
<skill-dir>/pull_all_repos.sh

# 指定目录与搜索深度
<skill-dir>/pull_all_repos.sh /path/to/repos 3

# 跳过指定本地私有仓
PULL_ALL_REPOS_IGNORE="local-scratch,vendor-demo" <skill-dir>/pull_all_repos.sh ~/code
```

## 脚本行为

1. 递归查找目标目录下所有含 `.git` 的仓库（至指定深度）
2. 逐仓库执行 `git pull --ff-only`（基于当前分支）
3. 对分歧分支自动降级为 `git pull --no-rebase`（merge 策略）
4. 忽略列表中的仓库直接跳过
5. 无上游跟踪 / 远程分支不存在的仓库安全跳过
6. 输出汇总：成功 / 跳过 / 失败列表
