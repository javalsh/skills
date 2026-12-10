#!/usr/bin/env bash
# 查询应用日志：最新 N 行，可选按 level / msgBody 关键字过滤。
# 前置条件: 公司内网、curl、jq。
#
# 用法: fetch_app_logs.sh <app_name> [env] [level] [match_keyword] [size]
#   env: prod(默认) | qa
# 例:   fetch_app_logs.sh java-a-jobhunt-hero
#       fetch_app_logs.sh java-a-jobhunt-hero prod ERROR 20
#       fetch_app_logs.sh java-a-jobhunt-hero prod "" "求职意向" 50
set -euo pipefail

APP="${1:-}"
ENV="${2:-prod}"
LEVEL="${3:-}"
MATCH="${4:-}"
SIZE="${5:-20}"

if [[ -z "$APP" ]]; then
  echo "用法: $0 <app_name> [env] [level] [match_keyword] [size]" >&2
  exit 2
fi

case "$ENV" in
  prod) ES_HOST=$(python3 "$HOME/.zhaopin/team_config.py" get urls.es_prod) ;;
  qa)   ES_HOST=$(python3 "$HOME/.zhaopin/team_config.py" get urls.es_qa) ;;
  *)    echo "错误: env 只支持 prod/qa" >&2; exit 2 ;;
esac

MUST='[]'
if [[ -n "$LEVEL" ]]; then
  MUST=$(jq -cn --arg l "$LEVEL" '[{"term": {"level": $l}}]')
fi
if [[ -n "$MATCH" ]]; then
  MUST=$(echo "$MUST" | jq -c --arg m "$MATCH" '. + [{"match": {"msgBody": $m}}]')
fi

BODY=$(jq -cn \
  --argjson size "$SIZE" \
  --argjson must "$MUST" \
  '{size: $size,
    sort: [{"@timestamp": {"order": "desc"}}],
    _source: ["@timestamp", "ipaddr", "level", "logger_name", "msgBody", "exception", "traceId", "thread_name"],
    query: {bool: {must: $must}}}')

curl -s "${ES_HOST}/logstash-${APP}-*/_search" \
  -H 'Content-Type: application/json' \
  -d "$BODY" | jq '.hits.hits[]._source'
