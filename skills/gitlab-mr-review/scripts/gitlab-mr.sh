#!/usr/bin/env bash
#
# gitlab-mr.sh — GitLab MR 创建工具（Code Review 专用）
#
# 用法:
#   gitlab-mr.sh [全局参数] "<备注>" [--source <branch>] [--notify <姓名>]
#
# 全局参数:
#   --dry-run          干跑模式：只打印将要执行的操作，不实际调用
#   --base-url <url>   GitLab 根地址；默认从 git remote origin 自动解析
#   --project <path>   项目路径（group/repo 形式）；默认从 git remote origin 自动解析
#   -h, --help         显示帮助
#
# 参数:
#   "<备注>"           MR 备注/标题（必填，也可用 --note）
#   --source <branch>  源分支（默认当前分支）
#   --note <text>      MR 备注（等同位置参数）
#   --notify <姓名>    创建后钉钉通知指定人（多人逗号分隔）
#
# 行为:
#   - 目标分支取统一配置 gitlab_mr_review.target_branch，不存在时自动基于远端 master 创建
#   - 源分支默认取当前 git 分支
#   - 创建 MR 后可选钉钉通知
#
# Token 读取顺序:
#   1. 环境变量 GITLAB_TOKEN
#   2. 统一配置 credential_files.gitlab_token 指向的文件
#   3. git credential（5 秒超时）
#
# 示例:
#   gitlab-mr.sh "偏好卡片"
#   gitlab-mr.sh "求职意向推荐优化" --notify "张钗"
#   gitlab-mr.sh --source feature/foo --note "feat: xxx" --notify "张晓龙,王迪"
#   gitlab-mr.sh --dry-run "测试"

set -euo pipefail

# ---------------------------------------------------------------------------
# 全局状态
# ---------------------------------------------------------------------------
DRY_RUN=0
FAIL_SOFT=0
BASE_URL=""
PROJECT=""
PROJECT_ID=""
TOKEN=""
GITLAB_HOST=""
REMOTE_SCHEME="https"
REMOTE_PROJECT_PATH=""

# ---------------------------------------------------------------------------
# 基础函数
# ---------------------------------------------------------------------------
die() {
  printf '[错误] %s\n' "$*" >&2
  exit 1
}

info() {
  printf '[信息] %s\n' "$*" >&2
}

usage() {
  cat <<'USAGE'
gitlab-mr.sh — GitLab MR 工具（Code Review 专用）

用法:
  gitlab-mr.sh [全局参数] "<备注>" [--source <branch>] [--notify <姓名>]
  gitlab-mr.sh review-mr <MR_URL>

全局参数:
  --dry-run          干跑模式：只打印将要执行的操作，不实际调用
  --base-url <url>   GitLab 根地址；默认从 git remote origin 自动解析
  --project <path>   项目路径（group/repo 形式）；默认从 git remote origin 自动解析
  -h, --help         显示本帮助

create-mr 参数（默认命令，可省略子命令名）:
  "<备注>"           MR 备注/标题（必填，也可用 --note）
  --source <branch>  源分支（默认当前分支）
  --note <text>      MR 备注（等同位置参数）
  --notify <姓名>    创建后钉钉通知指定人（多人逗号分隔）

review-mr 参数:
  <MR_URL>           GitLab MR 链接（必填）
  --url <MR_URL>     等同位置参数

review-mr 行为:
  - 从 MR URL 自动解析 host、项目路径、MR IID
  - 不依赖当前工作区的 git remote，任何目录下均可执行
  - 通过 API 获取 MR diff，输出 JSON 供 AI 分析
  - 支持格式: https://<host>/<group>/<project>/-/merge_requests/<iid>

Token 读取顺序:
  1. 环境变量 GITLAB_TOKEN
  2. 统一配置 credential_files.gitlab_token 指向的文件
  3. git credential（5 秒超时）

示例:
  # create-mr
  gitlab-mr.sh "偏好卡片"
  gitlab-mr.sh "求职意向推荐优化" --notify "张钗"
  gitlab-mr.sh --dry-run "测试"

  # review-mr
  gitlab-mr.sh review-mr https://gitlab.dev.zhaopin.com/zokupro/java-a-jobhunt-hero/-/merge_requests/3237
USAGE
}

# 带 timeout 的命令包装（兼容 macOS 无 GNU timeout 的情况）
with_timeout() {
  local secs="$1"
  shift
  if command -v timeout >/dev/null 2>&1; then
    timeout "$secs" "$@"
  elif command -v gtimeout >/dev/null 2>&1; then
    gtimeout "$secs" "$@"
  else
    "$@"
  fi
}

# 轻量 URL 编码（覆盖路径 / 分支名中的常见需编码字符）
urlencode() {
  local s="$1"
  s="${s//%/%25}"
  s="${s// /%20}"
  s="${s//\//%2F}"
  printf '%s' "$s"
}

# JSON 字符串转义（覆盖常见控制字符与引号、反斜杠）
json_escape() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//$'\n'/\\n}"
  s="${s//$'\r'/\\r}"
  s="${s//$'\t'/\\t}"
  printf '%s' "$s"
}

# 从 JSON 文本中提取第一个 "key": "value" 形式的 value（字符串值）
json_get_string() {
  local json="$1" key="$2"
  printf '%s' "$json" \
    | { grep -o "\"${key}\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" || true; } \
    | head -n 1 \
    | sed -e "s/^\"${key}\"[[:space:]]*:[[:space:]]*\"//" -e 's/"$//'
}

# ---------------------------------------------------------------------------
# parse_remote_url — 从 git remote origin 解析 host 与项目路径
# ---------------------------------------------------------------------------
parse_remote_url() {
  local remote_url
  if ! remote_url="$(git remote get-url origin 2>/dev/null)"; then
    die "无法读取 git remote origin（请在 git 仓库中运行，或用 --base-url / --project 显式指定）"
  fi

  local host="" path="" scheme="https"

  if [[ "$remote_url" =~ ^(https?)://([^/]+)/(.+)$ ]]; then
    scheme="${BASH_REMATCH[1]}"
    host="${BASH_REMATCH[2]}"
    path="${BASH_REMATCH[3]}"
  elif [[ "$remote_url" =~ ^git@([^:]+):(.+)$ ]]; then
    host="${BASH_REMATCH[1]}"
    path="${BASH_REMATCH[2]}"
  elif [[ "$remote_url" =~ ^ssh://git@([^:/]+)(:[0-9]+)?/(.+)$ ]]; then
    host="${BASH_REMATCH[1]}${BASH_REMATCH[2]}"
    path="${BASH_REMATCH[3]}"
  else
    die "无法从 remote URL 解析 GitLab 地址: ${remote_url}"
  fi

  # host 中可能包含 user:pass@ 凭据前缀，去掉
  host="${host##*@}"
  # 去掉路径末尾 .git 与尾部斜杠
  path="${path%.git}"
  path="${path%/}"

  [[ -n "$host" ]] || die "无法从 remote URL 解析 host: ${remote_url}"
  [[ -n "$path" ]] || die "无法从 remote URL 解析项目路径: ${remote_url}"

  GITLAB_HOST="$host"
  REMOTE_PROJECT_PATH="$path"
  REMOTE_SCHEME="$scheme"
}

# ---------------------------------------------------------------------------
# load_token — 按优先级加载 GitLab Token
#   1. GITLAB_TOKEN 环境变量
#   2. 统一配置 credential_files.gitlab_token 指向的文件
#   3. git credential（5s 超时）
# ---------------------------------------------------------------------------
load_token() {
  if [[ -n "$TOKEN" ]]; then
    return 0
  fi

  if [[ -n "${GITLAB_TOKEN:-}" ]]; then
    TOKEN="${GITLAB_TOKEN}"
    info "Token 来源: 环境变量 GITLAB_TOKEN"
    return 0
  fi

  local token_file
  token_file="$(python3 "$HOME/.zhaopin/team_config.py" get credential_files.gitlab_token)"
  token_file="${token_file/#\~/$HOME}"
  if [[ -f "$token_file" ]]; then
    TOKEN="$(tr -d '[:space:]' < "$token_file" || true)"
    if [[ -n "$TOKEN" ]]; then
      info "Token 来源: ${token_file}"
      return 0
    fi
  fi

  local cred=""
  cred="$(printf 'protocol=https\nhost=%s\n' "$GITLAB_HOST" \
    | with_timeout 5 git credential fill 2>/dev/null || true)"
  TOKEN="$(printf '%s\n' "$cred" | sed -n 's/^password=//p' | head -n 1)"
  if [[ -n "$TOKEN" ]]; then
    info "Token 来源: git credential"
    return 0
  fi

  die "未找到 GitLab Token：请设置 GITLAB_TOKEN 环境变量，或写入 ${token_file}，或配置 git credential"
}

# ---------------------------------------------------------------------------
# api_call — 调用 GitLab API
#   用法: api_call <method> <endpoint> [json_body]
#   返回: stdout 输出 API 返回的 JSON body；非 2xx 时 die
# ---------------------------------------------------------------------------
api_call() {
  local method="$1"
  local endpoint="$2"
  local body="${3:-}"
  local url="${BASE_URL}/api/v4${endpoint}"

  local -a curl_args
  curl_args=(-sS --max-time 120 -X "$method"
    -H "PRIVATE-TOKEN: ${TOKEN}"
    -H "Content-Type: application/json"
    -w $'\n%{http_code}')
  if [[ -n "$body" ]]; then
    curl_args+=(-d "$body")
  fi

  if [[ "$DRY_RUN" -eq 1 ]]; then
    local -a display_args
    display_args=(-sS --max-time 120 -X "$method"
      -H "PRIVATE-TOKEN: ***"
      -H "Content-Type: application/json")
    if [[ -n "$body" ]]; then
      display_args+=(-d "$body")
    fi
    info "[dry-run] curl ${display_args[*]} '${url}'"
    return 0
  fi

  local response=""
  if ! response="$(curl "${curl_args[@]}" "${url}")"; then
    die "curl 请求失败: ${method} ${url}"
  fi

  local http_code="${response##*$'\n'}"
  local json_body="${response%$'\n'*}"

  if [[ ! "$http_code" =~ ^2[0-9][0-9]$ ]]; then
    if [[ "$FAIL_SOFT" -eq 1 ]]; then
      info "GitLab API 返回 HTTP ${http_code}（${method} ${endpoint}）: ${json_body}"
      return 1
    fi
    die "GitLab API 返回 HTTP ${http_code}（${method} ${endpoint}）: ${json_body}"
  fi

  if [[ -n "$json_body" ]]; then
    printf '%s\n' "$json_body"
  fi
  return 0
}

# ---------------------------------------------------------------------------
# extract_changes_array — 从 /changes 端点的响应中提取 changes 数组
#   （旧版 GitLab 只有 /changes 端点，其响应是 MR 详情 + changes 数组）
# ---------------------------------------------------------------------------
extract_changes_array() {
  local json="$1"
  if command -v python3 >/dev/null 2>&1; then
    local out
    if out="$(printf '%s' "$json" | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin).get("changes", []), ensure_ascii=False))' 2>/dev/null)"; then
      printf '%s\n' "$out"
      return 0
    fi
  fi
  # 无 python3 或解析失败时，原样输出
  printf '%s\n' "$json"
}

# ---------------------------------------------------------------------------
# 子命令实现
# ---------------------------------------------------------------------------

# 从 MR URL 解析 host、项目路径、IID
# 支持格式: https://gitlab.dev.zhaopin.com/zokupro/java-a-jobhunt-hero/-/merge_requests/3237
parse_mr_url() {
  local url="$1"
  if [[ "$url" =~ ^(https?)://([^/]+)/(.+)/-/merge_requests/([0-9]+) ]]; then
    MR_URL_SCHEME="${BASH_REMATCH[1]}"
    MR_URL_HOST="${BASH_REMATCH[2]}"
    MR_URL_PROJECT="${BASH_REMATCH[3]}"
    MR_URL_IID="${BASH_REMATCH[4]}"
    return 0
  elif [[ "$url" =~ ^(https?)://([^/]+)/(.+)/merge_requests/([0-9]+) ]]; then
    MR_URL_SCHEME="${BASH_REMATCH[1]}"
    MR_URL_HOST="${BASH_REMATCH[2]}"
    MR_URL_PROJECT="${BASH_REMATCH[3]}"
    MR_URL_IID="${BASH_REMATCH[4]}"
    return 0
  fi
  return 1
}

cmd_review_mr() {
  local mr_url=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --url) [[ $# -ge 2 ]] || die "--url 需要一个值"; mr_url="$2"; shift 2 ;;
      -h|--help) usage; return 0 ;;
      -*) die "review-mr: 未知参数 '$1'" ;;
      *) [[ -z "$mr_url" ]] && mr_url="$1" && shift || die "review-mr: 未知参数 '$1'" ;;
    esac
  done

  [[ -n "$mr_url" ]] || die "review-mr: 缺少 MR 链接（用法: review-mr <MR_URL>）"

  # 从 URL 解析项目信息（不依赖当前工作区）
  if ! parse_mr_url "$mr_url"; then
    die "review-mr: 无法解析 MR URL: ${mr_url}\n期望格式: https://<gitlab-host>/<group>/<project>/-/merge_requests/<iid>"
  fi

  info "解析 MR URL:"
  info "  Host: ${MR_URL_HOST}"
  info "  项目: ${MR_URL_PROJECT}"
  info "  MR IID: !${MR_URL_IID}"

  # 覆盖全局配置为 URL 解析结果
  BASE_URL="${MR_URL_SCHEME}://${MR_URL_HOST}"
  PROJECT="${MR_URL_PROJECT}"
  PROJECT_ID="$(urlencode "$PROJECT")"
  GITLAB_HOST="${MR_URL_HOST}"

  # 加载 Token
  if [[ "$DRY_RUN" -ne 1 ]]; then
    load_token
  fi

  # 获取 MR 详情
  info "获取 MR !${MR_URL_IID} 详情..."
  local mr_detail
  mr_detail=$(api_call GET "/projects/${PROJECT_ID}/merge_requests/${MR_URL_IID}")

  local mr_title mr_source mr_target mr_state mr_author mr_web_url
  mr_title=$(echo "$mr_detail" | jq -r '.title // empty')
  mr_source=$(echo "$mr_detail" | jq -r '.source_branch // empty')
  mr_target=$(echo "$mr_detail" | jq -r '.target_branch // empty')
  mr_state=$(echo "$mr_detail" | jq -r '.state // empty')
  mr_author=$(echo "$mr_detail" | jq -r '.author.name // empty')
  mr_web_url=$(echo "$mr_detail" | jq -r '.web_url // empty')

  info "MR 信息:"
  info "  标题: ${mr_title}"
  info "  作者: ${mr_author}"
  info "  分支: ${mr_source} -> ${mr_target}"
  info "  状态: ${mr_state}"
  info "  链接: ${mr_web_url}"

  # 获取 diff（优先 /diffs，降级 /changes）
  info "获取 MR diff..."
  local diff_result
  FAIL_SOFT=1
  if diff_result=$(api_call GET "/projects/${PROJECT_ID}/merge_requests/${MR_URL_IID}/diffs" 2>/dev/null); then
    FAIL_SOFT=0
  else
    FAIL_SOFT=0
    info "端点 /diffs 不可用，降级使用 /changes ..."
    local changes_json
    changes_json=$(api_call GET "/projects/${PROJECT_ID}/merge_requests/${MR_URL_IID}/changes")
    diff_result=$(extract_changes_array "$changes_json")
  fi

  # 输出结构化结果（JSON）供 AI 分析
  # dry-run 或 API 返回空时，diff_result 可能为空，默认为 []
  if [[ -z "$diff_result" ]]; then
    diff_result="[]"
  fi
  local output
  output=$(jq -n \
    --arg title "$mr_title" \
    --arg author "$mr_author" \
    --arg source "$mr_source" \
    --arg target "$mr_target" \
    --arg state "$mr_state" \
    --arg url "$mr_web_url" \
    --arg iid "$MR_URL_IID" \
    --argjson changes "$diff_result" \
    '{
      mr_iid: ($iid|tonumber),
      title: $title,
      author: $author,
      source_branch: $source,
      target_branch: $target,
      state: $state,
      web_url: $url,
      changes: $changes
    }')

  echo "$output"
}

cmd_create_mr() {
  local source="" title="" notify=""
  local target
  target="$(python3 "$HOME/.zhaopin/team_config.py" get gitlab_mr_review.target_branch)"  # 目标分支来自统一配置
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --source) [[ $# -ge 2 ]] || die "--source 需要一个值"; source="$2"; shift 2 ;;
      --title) [[ $# -ge 2 ]] || die "--title 需要一个值"; title="$2"; shift 2 ;;
      --note) [[ $# -ge 2 ]] || die "--note 需要一个值"; title="$2"; shift 2 ;;
      --notify) [[ $# -ge 2 ]] || die "--notify 需要一个值"; notify="$2"; shift 2 ;;
      -h|--help) usage; return 0 ;;
      -*) die "未知参数 '$1'" ;;
      *) [[ -z "$title" ]] && title="$1" && shift || die "未知参数 '$1'" ;;
    esac
  done

  # 源分支默认取当前分支
  if [[ -z "$source" ]]; then
    source=$(git rev-parse --abbrev-ref HEAD 2>/dev/null) || die "无法获取当前分支，请用 --source 指定"
    info "源分支自动检测: ${source}"
  fi

  [[ -n "$title" ]] || die "缺少备注（用法: gitlab-mr.sh \"<备注>\" 或 --note <备注>）"
  info "目标分支（统一配置 gitlab_mr_review.target_branch）: ${target}"

  # 检查目标分支是否存在，不存在则基于远端 master 自动创建
  info "检查目标分支 '${target}' 是否存在..."
  local branch_check
  branch_check=$(api_call GET "/projects/${PROJECT_ID}/repository/branches/${target//\//%2F}" "" 2>/dev/null) || true
  if echo "$branch_check" | jq -e '.message' >/dev/null 2>&1; then
    info "目标分支 '${target}' 不存在，基于远端 master 自动创建..."
    local create_branch_body
    create_branch_body=$(printf '{"branch":"%s","ref":"master"}' "$(json_escape "$target")")
    local create_result
    create_result=$(api_call POST "/projects/${PROJECT_ID}/repository/branches" "$create_branch_body")
    if echo "$create_result" | jq -e '.name' >/dev/null 2>&1; then
      info "✅ 分支 '${target}' 已基于 master 创建成功"
    else
      die "创建目标分支 '${target}' 失败: $create_result"
    fi
  else
    info "目标分支 '${target}' 已存在"
  fi

  local body
  body="$(printf '{"source_branch":"%s","target_branch":"%s","title":"%s"}' \
    "$(json_escape "$source")" "$(json_escape "$target")" "$(json_escape "$title")")"

  info "创建 MR: ${source} -> ${target}（项目 ${PROJECT}）"
  local mr_result
  mr_result=$(api_call POST "/projects/${PROJECT_ID}/merge_requests" "$body")

  # 输出 MR 结果
  echo "$mr_result"

  # 钉钉通知
  if [[ -n "$notify" ]]; then
    local mr_url="" mr_iid=""
    # dry-run 模式下 mr_result 为空，避免 jq 解析空输入在 set -euo pipefail 下报错退出
    if [[ -n "$mr_result" ]]; then
      mr_url=$(echo "$mr_result" | jq -r '.web_url // empty' 2>/dev/null) || mr_url=""
      mr_iid=$(echo "$mr_result" | jq -r '.iid // empty' 2>/dev/null) || mr_iid=""
    fi
    if [[ "$DRY_RUN" -eq 1 ]]; then
      # dry-run：mr_result 为空，用占位符预览通知命令
      [[ -n "$mr_iid" ]] || mr_iid="<MR_IID>"
      [[ -n "$mr_url" ]] || mr_url="<MR_URL>"
    elif [[ -z "$mr_url" || -z "$mr_iid" ]]; then
      # 真实模式：未拿到 MR 链接/IID 时不得发送内容残缺的通知
      info "未获取到 MR 链接/IID，跳过钉钉通知"
      return 0
    fi
    local notify_msg="🔍 **Code Review MR 已创建**\n\n- 备注: ${title}\n- 源分支: ${source}\n- MR: !${mr_iid}\n- 链接: ${mr_url}"
    info "发送钉钉通知给: ${notify}"
    if [[ "$DRY_RUN" -eq 1 ]]; then
      echo "[DRY-RUN] dws chat +broadcast --to \"${notify}\" --content \"${notify_msg}\""
    else
      dws chat +broadcast --to "$notify" --content "$notify_msg" 2>&1 || info "钉钉通知发送失败，但 MR 已创建成功"
    fi
  fi
}

# ---------------------------------------------------------------------------
# main — 参数解析与子命令分派
# ---------------------------------------------------------------------------
main() {
  local -a cmd_args=()
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --dry-run) DRY_RUN=1; shift ;;
      --base-url) [[ $# -ge 2 ]] || die "--base-url 需要一个值"; BASE_URL="$2"; shift 2 ;;
      --project) [[ $# -ge 2 ]] || die "--project 需要一个值"; PROJECT="$2"; shift 2 ;;
      -h|--help) usage; exit 0 ;;
      --) shift; while [[ $# -gt 0 ]]; do cmd_args+=("$1"); shift; done ;;
      *) cmd_args+=("$1"); shift ;;
    esac
  done

  if [[ ${#cmd_args[@]} -eq 0 ]]; then
    usage >&2
    die "缺少命令（用法: gitlab-mr.sh <备注> 或 gitlab-mr.sh review-mr <MR_URL>）"
  fi

  local subcommand="${cmd_args[0]}"
  local -a sub_args=("${cmd_args[@]:1}")

  case "$subcommand" in
    review-mr)
      # review-mr 不需要从当前工作区解析项目信息，由 URL 自行解析
      if [[ "$DRY_RUN" -ne 1 && -z "$TOKEN" ]]; then
        # 预加载 token（review-mr 内部会再次确认）
        GITLAB_HOST="gitlab.dev.zhaopin.com"  # 默认 host 供 credential 查找
        load_token
      fi
      cmd_review_mr ${sub_args[@]+"${sub_args[@]}"}
      ;;
    *)
      # create-mr 流程（默认）：需要从 git remote 解析项目信息
      if [[ -z "$PROJECT" || -z "$BASE_URL" ]]; then
        parse_remote_url
      fi
      if [[ -z "$PROJECT" ]]; then
        PROJECT="$REMOTE_PROJECT_PATH"
      fi
      if [[ -z "$BASE_URL" ]]; then
        BASE_URL="${REMOTE_SCHEME}://${GITLAB_HOST}"
      fi
      if [[ "$BASE_URL" =~ ^(https?)://([^/]+) ]]; then
        GITLAB_HOST="${BASH_REMATCH[2]}"
      fi
      PROJECT_ID="$(urlencode "$PROJECT")"
      if [[ "$DRY_RUN" -ne 1 ]]; then
        load_token
      fi
      info "GitLab: ${BASE_URL}  项目: ${PROJECT}"
      # 将所有参数（含 subcommand 本身）传给 create-mr
      cmd_create_mr ${cmd_args[@]+"${cmd_args[@]}"}
      ;;
  esac
}

main "$@"
