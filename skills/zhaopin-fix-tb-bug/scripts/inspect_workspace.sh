#!/usr/bin/env bash
# 探测当前工作区内的 git 工程，供 Step 4 优先匹配。
# 只看给定根路径：根本身所在仓库；根不是仓库时再扫其直接子目录。
# 不扫描工作区外的兄弟目录。
#
# 用法: inspect_workspace.sh [workspace_root ...]
# 无参数时扫描 $PWD
# 例:   inspect_workspace.sh
#       inspect_workspace.sh /path/to/java-a-jobhunt-hero /path/to/java-a-jobhunt-base
set -euo pipefail

if ! command -v git >/dev/null 2>&1; then
  echo "错误: 需要 git" >&2
  exit 1
fi
if ! command -v jq >/dev/null 2>&1; then
  echo "错误: 需要 jq" >&2
  exit 1
fi

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "用法: $0 [workspace_root ...]" >&2
  echo "无参数时扫描 \$PWD；多根工作区传入全部根路径。" >&2
  exit 2
fi

normalize_origin() {
  local url="$1"
  url="${url%.git}"
  url="${url#ssh://git@}"
  url="${url#ssh://}"
  url="${url#git@}"
  url="${url#https://}"
  url="${url#http://}"
  url="${url/://}"
  printf '%s' "$url"
}

detect_kind() {
  local dir="$1"
  if [[ -f "$dir/pom.xml" || -f "$dir/build.gradle" || -f "$dir/build.gradle.kts" ]]; then
    printf 'java'
  elif [[ -f "$dir/zpfe-config.js" ]]; then
    printf 'node-bff'
  elif [[ -f "$dir/package.json" ]]; then
    printf 'web'
  else
    printf 'unknown'
  fi
}

is_skill_repo() {
  local name="$1" origin="$2"
  [[ "$name" == *-skills || "$name" == *dev-skills* || "$name" == vibe-coding-skills ]] \
    || [[ "$origin" == *dev-skills* || "$origin" == *vibe-coding-skills* ]]
}

# 公司 GitLab 域名来自统一配置 urls.gitlab_dev / urls.gitlab_prod
GITLAB_DEV_HOST=$(python3 "$HOME/.zhaopin/team_config.py" get urls.gitlab_dev)
GITLAB_DEV_HOST="${GITLAB_DEV_HOST#*://}"
GITLAB_PROD_HOST=$(python3 "$HOME/.zhaopin/team_config.py" get urls.gitlab_prod)
GITLAB_PROD_HOST="${GITLAB_PROD_HOST#*://}"

is_company_git() {
  local origin="$1"
  [[ "$origin" == "$GITLAB_DEV_HOST"/* \
    || "$origin" == "$GITLAB_PROD_HOST"/* \
    || "$origin" == git.zhaopin.com/* ]]
}

# 收集唯一 toplevel，保持发现顺序（兼容 bash 3.2，不用关联数组）
TOPLEVELS=()

already_seen() {
  local candidate="$1"
  local existing
  for existing in "${TOPLEVELS[@]+"${TOPLEVELS[@]}"}"; do
    if [[ "$existing" == "$candidate" ]]; then
      return 0
    fi
  done
  return 1
}

remember_repo() {
  local dir="$1"
  local toplevel
  toplevel=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null) || return 1
  if already_seen "$toplevel"; then
    return 0
  fi
  TOPLEVELS+=("$toplevel")
}

scan_root() {
  local root="$1"
  if [[ ! -d "$root" ]]; then
    echo "警告: 不是目录，跳过: $root" >&2
    return 0
  fi
  root=$(cd "$root" && pwd)

  if remember_repo "$root"; then
    return 0
  fi

  local child
  for child in "$root"/*; do
    [[ -d "$child" ]] || continue
    remember_repo "$child" || true
  done
}

ROOTS=()
if [[ "$#" -eq 0 ]]; then
  ROOTS+=("$(pwd)")
else
  local_arg=""
  for local_arg in "$@"; do
    ROOTS+=("$local_arg")
  done
fi

ABS_ROOTS=()
for root in "${ROOTS[@]}"; do
  if [[ -d "$root" ]]; then
    ABS_ROOTS+=("$(cd "$root" && pwd)")
  else
    ABS_ROOTS+=("$root")
  fi
  scan_root "$root"
done

CWD=$(pwd)
PROJECTS_JSON='[]'

for toplevel in "${TOPLEVELS[@]+"${TOPLEVELS[@]}"}"; do
  origin=$(git -C "$toplevel" remote get-url origin 2>/dev/null || true)
  origin_normalized=""
  if [[ -n "$origin" ]]; then
    origin_normalized=$(normalize_origin "$origin")
  fi
  branch=$(git -C "$toplevel" branch --show-current 2>/dev/null || true)
  if [[ -z "$branch" ]]; then
    branch=$(git -C "$toplevel" rev-parse --abbrev-ref HEAD 2>/dev/null || true)
  fi
  head=$(git -C "$toplevel" rev-parse --short HEAD 2>/dev/null || true)
  dirty=false
  if [[ -n "$(git -C "$toplevel" status --porcelain 2>/dev/null || true)" ]]; then
    dirty=true
  fi
  name=$(basename "$toplevel")
  kind=$(detect_kind "$toplevel")
  skill_repo=false
  if is_skill_repo "$name" "$origin_normalized"; then
    skill_repo=true
  fi
  company_git=false
  if is_company_git "$origin_normalized"; then
    company_git=true
  fi
  contains_cwd=false
  if [[ "$CWD" == "$toplevel" || "$CWD" == "$toplevel"/* ]]; then
    contains_cwd=true
  fi
  priority=false
  if [[ "$company_git" == true && "$skill_repo" == false ]]; then
    priority=true
  fi

  PROJECTS_JSON=$(jq -nc \
    --argjson acc "$PROJECTS_JSON" \
    --arg path "$toplevel" \
    --arg name "$name" \
    --arg origin "$origin" \
    --arg origin_normalized "$origin_normalized" \
    --arg branch "$branch" \
    --arg head "$head" \
    --argjson dirty "$dirty" \
    --arg kind "$kind" \
    --argjson skill_repo "$skill_repo" \
    --argjson company_git "$company_git" \
    --argjson contains_cwd "$contains_cwd" \
    --argjson priority "$priority" \
    '$acc + [{
      path: $path,
      name: $name,
      origin: $origin,
      origin_normalized: $origin_normalized,
      branch: $branch,
      head: $head,
      dirty: $dirty,
      kind: $kind,
      skill_repo: $skill_repo,
      company_git: $company_git,
      contains_cwd: $contains_cwd,
      priority: $priority
    }]')
done

jq -n \
  --argjson roots "$(printf '%s\n' "${ABS_ROOTS[@]}" | jq -R . | jq -s .)" \
  --argjson projects "$PROJECTS_JSON" \
  '{
    workspace_roots: $roots,
    projects: $projects,
    priority_candidates: [$projects[] | select(.priority == true)]
  }'
