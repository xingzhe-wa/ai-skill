#!/usr/bin/env bash
# 递归查找目录下所有 git 仓库并基于当前分支 pull
# 用法: pull_all_repos.sh [根目录] [搜索深度]
#   根目录   默认取环境变量 PULL_ALL_REPOS_DIR，未设置时默认当前目录 "."
#   搜索深度 默认 4
#   忽略列表 可通过环境变量 PULL_ALL_REPOS_IGNORE="repoA,repoB" 逗号指定

set -u

ROOT="${1:-${PULL_ALL_REPOS_DIR:-.}}"
DEPTH="${2:-4}"

# 需要忽略的仓库名（本地私有仓库等，支持 PULL_ALL_REPOS_IGNORE="a,b" 注入）
IGNORE_LIST=()
if [[ -n "${PULL_ALL_REPOS_IGNORE:-}" ]]; then
  IFS=',' read -r -a IGNORE_LIST <<< "$PULL_ALL_REPOS_IGNORE"
fi

is_ignored() {
  local name="$1"
  for ignore in "${IGNORE_LIST[@]}"; do
    [[ "$name" == "$ignore" ]] && return 0
  done
  return 1
}

ok=0; skip=0; fail=0
declare -a failed_repos skipped_repos

# 逐仓库 pull
while IFS= read -r d; do
  name="${d#"$ROOT"/}"
  branch=$(git -C "$d" branch --show-current 2>/dev/null)

  if is_ignored "$name"; then
    echo "⏭️  IGNORED  $name [branch: $branch]"
    skipped_repos+=("$name (ignored)")
    ((skip++))
    continue
  fi

  echo "===== $name [branch: $branch] ====="
  # 先 fetch 再尝试 ff-only pull
  output=$(git -C "$d" pull --ff-only 2>&1)
  rc=$?

  if [[ $rc -eq 0 ]]; then
    # 判断是否真的更新
    if echo "$output" | grep -q "Already up to date"; then
      echo "  ✅ already up to date"
    else
      echo "  🔄 updated:"
      echo "$output" | head -6 | sed 's/^/     /'
    fi
    ((ok++))
  elif echo "$output" | grep -q "no tracking information"; then
    echo "  ⏭️  no upstream tracking, skipped"
    skipped_repos+=("$name (no upstream)")
    ((skip++))
  elif echo "$output" | grep -q "no such ref was fetched"; then
    echo "  ⏭️  remote ref missing (likely empty repo), skipped"
    skipped_repos+=("$name (empty remote)")
    ((skip++))
  elif echo "$output" | grep -qE "divergent|cannot fast-forward|Diverging"; then
    echo "  ⚠️  diverged, trying merge..."
    merge_output=$(git -C "$d" pull --no-rebase 2>&1)
    merge_rc=$?
    if [[ $merge_rc -eq 0 ]]; then
      echo "  🔀 merged:"
      echo "$merge_output" | head -6 | sed 's/^/     /'
      ((ok++))
    else
      echo "  ❌ merge failed: $merge_output"
      failed_repos+=("$name")
      ((fail++))
    fi
  else
    echo "  ❌ failed: $output"
    failed_repos+=("$name")
    ((fail++))
  fi
  echo ""
done < <(find "$ROOT" -maxdepth "$DEPTH" -name ".git" -type d 2>/dev/null | sed 's|/.git$||' | sort)

# 汇总
echo "=========================================="
echo "📊 汇总: 成功 $ok / 跳过 $skip / 失败 $fail"
if [[ ${#failed_repos[@]} -gt 0 ]]; then
  echo ""
  echo "❌ 失败列表:"
  for r in "${failed_repos[@]}"; do echo "  - $r"; done
fi
if [[ ${#skipped_repos[@]} -gt 0 ]]; then
  echo ""
  echo "⏭️  跳过列表:"
  for r in "${skipped_repos[@]}"; do echo "  - $r"; done
fi
