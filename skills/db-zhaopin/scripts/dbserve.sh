#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOL="$SCRIPT_DIR/dbserve_tool.py"
CFG_PY="$HOME/.zhaopin/team_config.py"

# 统一配置读取；含 ~ 的路径展开为 $HOME
expand_home() { local p="$1"; printf '%s' "${p/#\~/$HOME}"; }

export DBSERVE_BASE_URL="${DBSERVE_BASE_URL:-$(python3 "$CFG_PY" get urls.dbserve)}"
STANDARD_APIKEY_FILE="$(expand_home "$(python3 "$CFG_PY" get credential_files.db_api_key)")"
DB_APIKEY_FILE="${ZHAOPIN_DB_APIKEY_FILE:-$(expand_home "$(python3 "$CFG_PY" get credential_files.db_api_key_alt)")}"
LOGIN_SCRIPT="${ZPSSO_ENSURE_LOGIN:-$SCRIPT_DIR/../../zpsso-login/scripts/ensure-login.sh}"

if [[ $# -eq 0 ]]; then
  exec python3 "$TOOL" --help
fi
for arg in "$@"; do
  if [[ "$arg" == "-h" || "$arg" == "--help" ]]; then
    exec python3 "$TOOL" "$@"
  fi
done
case "$1" in
  list|tables|columns|groups|query) ;;
  *) exec python3 "$TOOL" "$@" ;;
esac

die() {
  printf '[鉴权失败] %s\n' "$*" >&2
  exit 2
}

read_key_file() {
  local path="$1" key
  [[ -r "$path" ]] || return 1
  key="$(tr -d '\r\n' < "$path")"
  [[ -n "$key" ]] || return 1
  printf '%s' "$key"
}

# 标准 apikey 优先、dbserve 专用文件回落；ZHAOPIN_DB_APIKEY 是显式覆盖（不再回落文件）。
# 回落由 dbserve_tool.py 在标准 Key 被服务端拒绝时触发，避免多打无用的请求。
export_apikey_headers() {
  local primary="" fallback=""
  if [[ -n "${ZHAOPIN_DB_APIKEY:-}" ]]; then
    primary="$ZHAOPIN_DB_APIKEY"
  else
    primary="$(read_key_file "$STANDARD_APIKEY_FILE")" || primary=""
    fallback="$(read_key_file "$DB_APIKEY_FILE")" || fallback=""
    [[ "$fallback" == "$primary" ]] && fallback=""
    if [[ -z "$primary" && -n "$fallback" ]]; then
      primary="$fallback"
      fallback=""
    fi
  fi
  [[ -n "$primary" ]] || return 1
  export DBSERVE_AUTH_HEADER="X-API-Key" DBSERVE_AUTH_VALUE="$primary"
  if [[ -n "$fallback" ]]; then
    export DBSERVE_AUTH_FALLBACK_HEADER="X-API-Key" DBSERVE_AUTH_FALLBACK_VALUE="$fallback"
  else
    unset DBSERVE_AUTH_FALLBACK_HEADER DBSERVE_AUTH_FALLBACK_VALUE
  fi
}

read_cookie_token() {
  local raw
  raw="$(python3 -c 'import json, sys
origin = json.dumps(sys.argv[1])
print("location.origin === new URL(" + origin + ").origin ? "
      "(document.cookie.split(\"; \").find(c => c.startsWith(\"INNER_AUTHENTICATION=\")) || \"\")"
      ".slice(\"INNER_AUTHENTICATION=\".length) : \"\"")' "$DBSERVE_BASE_URL" |
    agent-browser eval --stdin 2>/dev/null)" || return 1
  printf '%s' "$raw" | python3 -c 'import json, sys
try:
    value = json.load(sys.stdin)
except ValueError:
    value = ""
print(value if isinstance(value, str) else "")'
}

read_sso_token() {
  command -v agent-browser >/dev/null 2>&1 || {
    printf '%s\n' 'agent-browser 未安装（npm install -g agent-browser@latest）' >&2
    return 1
  }
  export AGENT_BROWSER_SESSION="${AGENT_BROWSER_SESSION:-$(python3 "$CFG_PY" get db_zhaopin.session_name)}"

  local token
  # 只吞 stdout：stderr 透出，否则 SSO 失败时只剩笼统提示，定位不到卡在哪一步。
  # 取 token 的 eval 输出必须继续静默，凭证值只经通道传递、不进日志。
  agent-browser open "$DBSERVE_BASE_URL/" >/dev/null || return 1
  token="$(read_cookie_token)" || token=""
  if [[ -z "$token" ]]; then
    [[ -x "$LOGIN_SCRIPT" ]] || {
      printf '未找到 zpsso-login 脚本：%s（可用 ZPSSO_ENSURE_LOGIN 覆盖）\n' "$LOGIN_SCRIPT" >&2
      return 1
    }
    "$LOGIN_SCRIPT" "$DBSERVE_BASE_URL/" >/dev/null || return 1
    token="$(read_cookie_token)" || token=""
  fi
  [[ -n "$token" ]] || {
    printf '%s\n' 'dbserve 页面中没有 INNER_AUTHENTICATION（SSO 未登录或会话过期）' >&2
    return 1
  }
  printf '%s' "$token"
}

case "${ZHAOPIN_DB_AUTH:-auto}" in
  apikey)
    export_apikey_headers || die "未找到 DB API Key（$STANDARD_APIKEY_FILE 或 $DB_APIKEY_FILE），也未设置 ZHAOPIN_DB_APIKEY"
    ;;
  sso)
    token="$(read_sso_token)" || die "SSO 通道取 token 失败（请先确认 zpsso-login 可正常登录）"
    export DBSERVE_AUTH_HEADER="Authorization" DBSERVE_AUTH_VALUE="Bearer $token"
    ;;
  auto)
    if export_apikey_headers; then
      :
    else
      token="$(read_sso_token)" || die "无 DB API Key（$STANDARD_APIKEY_FILE 或 $DB_APIKEY_FILE），且 SSO 通道取 token 失败"
      export DBSERVE_AUTH_HEADER="Authorization" DBSERVE_AUTH_VALUE="Bearer $token"
    fi
    ;;
  *)
    die "无效的 ZHAOPIN_DB_AUTH=${ZHAOPIN_DB_AUTH}（可选 auto/apikey/sso）"
    ;;
esac

exec python3 "$TOOL" "$@"
