#!/usr/bin/env bash
# 列出最近活跃分支候选（Step 5）。
# 默认只读浅克隆远端（bare + blob:none，不 checkout、用完即删）。
# 工作区已有该工程时用 --local，直接读本地仓库，不克隆。
#
# 用法:
#   list_branch_candidates.sh <git_url> [top_n]
#   list_branch_candidates.sh --local <repo_path> [top_n]
# 例:
#   list_branch_candidates.sh git@gitlab.dev.zhaopin.com:zokupro/java-a-jobhunt-hero.git 10
#   list_branch_candidates.sh --local /path/to/java-a-jobhunt-hero 10
set -euo pipefail

print_refs() {
  local repo="$1"
  local top_n="$2"
  local current="${3:-}"
  local line name date author subject mark
  local count=0
  local seen=""

  while IFS=$'\t' read -r name date author subject; do
    [[ -n "$name" ]] || continue
    [[ "$name" == "origin/HEAD" || "$name" == "HEAD" ]] && continue
    name="${name#origin/}"
    case $'\n'"$seen"$'\n' in
      *$'\n'"$name"$'\n'*) continue ;;
    esac
    seen="${seen}"$'\n'"${name}"
    mark="-"
    if [[ -n "$current" && "$name" == "$current" ]]; then
      mark="*"
    fi
    printf '%s\t%s\t%s\t%s\t%s\n' "$mark" "$name" "$date" "$author" "$subject"
    count=$((count + 1))
    if [[ "$count" -ge "$top_n" ]]; then
      break
    fi
  done < <(
    {
      if [[ -n "$current" ]]; then
        git -C "$repo" for-each-ref \
          --format='%(refname:short)%09%(committerdate:iso8601)%09%(authorname)%09%(subject)' \
          "refs/heads/${current}" 2>/dev/null || true
      fi
      git -C "$repo" for-each-ref \
        --sort=-committerdate \
        --format='%(refname:short)%09%(committerdate:iso8601)%09%(authorname)%09%(subject)' \
        refs/heads refs/remotes/origin
    }
  ) | column -t -s $'\t'
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "用法: $0 <git_url> [top_n]" >&2
  echo "      $0 --local <repo_path> [top_n]" >&2
  exit 2
fi

if [[ "${1:-}" == "--local" ]]; then
  REPO_PATH="${2:-}"
  TOP_N="${3:-10}"
  if [[ -z "$REPO_PATH" ]]; then
    echo "用法: $0 --local <repo_path> [top_n]" >&2
    exit 2
  fi
  if ! git -C "$REPO_PATH" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "错误: 不是 git 仓库: $REPO_PATH" >&2
    exit 1
  fi
  CURRENT=$(git -C "$REPO_PATH" branch --show-current 2>/dev/null || true)
  print_refs "$REPO_PATH" "$TOP_N" "$CURRENT"
  exit 0
fi

GIT_URL="${1:-}"
TOP_N="${2:-10}"

if [[ -z "$GIT_URL" ]]; then
  echo "用法: $0 <git_url> [top_n]" >&2
  echo "      $0 --local <repo_path> [top_n]" >&2
  exit 2
fi

TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

git clone --bare --filter=blob:none --no-checkout "$GIT_URL" "$TMP_DIR/repo" >/dev/null 2>&1 || {
  echo "错误: 克隆失败，请检查 GitLab 地址与权限" >&2
  exit 1
}

git -C "$TMP_DIR/repo" for-each-ref \
  --sort=-committerdate \
  --format='%(refname:short)%09%(committerdate:iso8601)%09%(authorname)%09%(subject)' \
  refs/heads \
  | head -n "$TOP_N" \
  | column -t -s $'\t'
