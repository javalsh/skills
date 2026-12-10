#!/usr/bin/env bash
# 解析应用名：调 zflow CMDB user-info 接口，从 projects/managed_projects 中按关键词过滤。
# 前置条件: cmdbToken（路径来自统一配置 credential_files.cmdb_token，可用 ZHAOPIN_CMDB_TOKEN_FILE 覆盖）、curl、jq、python3。
#
# 用法: resolve_app_name.sh <keyword> [prefix]
# 例:   resolve_app_name.sh jobhunt
#       resolve_app_name.sh jobhunt java-   # 只保留 java- 前缀的工程（Java 应用日志用）
set -euo pipefail

TOKEN_FILE="${ZHAOPIN_CMDB_TOKEN_FILE:-$(python3 "$HOME/.zhaopin/team_config.py" get credential_files.cmdb_token)}"
TOKEN_FILE="${TOKEN_FILE/#\~/$HOME}"
ZFLOW_USER_INFO_URL=$(python3 "$HOME/.zhaopin/team_config.py" get urls.zflow_cmdb_user_info)
KEYWORD="${1:-}"
PREFIX="${2:-}"

if [[ -z "$KEYWORD" ]]; then
  echo "用法: $0 <keyword> [prefix]" >&2
  echo "例:   $0 jobhunt java-" >&2
  exit 2
fi

if [[ ! -f "$TOKEN_FILE" ]]; then
  echo "错误: 未找到 $TOKEN_FILE，请先配置 cmdbToken" >&2
  exit 1
fi

curl -s "$ZFLOW_USER_INFO_URL" \
  -H "Authorization: Bearer $(cat "$TOKEN_FILE")" \
  | jq -r '.projects[], .managed_projects[]' \
  | grep -- "$KEYWORD" \
  | { if [[ -n "$PREFIX" ]]; then grep -- "$PREFIX"; else cat; fi; } \
  | sort -u
