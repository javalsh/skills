#!/usr/bin/env bash
# 按 traceId 检索应用日志，按线程分组，并补查同机时间窗内未带上 traceId 的异步线程。
# 不要只用时间正序截断主线程（qtp / thrift-worker）日志。
# 前置: 公司内网、curl、jq。
#
# 用法: fetch_traceid_logs.sh <traceId> <app_name> [env]
#   env: prod(默认) | qa
# 例:   fetch_traceid_logs.sh 4fb23b5577b84859bcf6f9912532b881 java-a-jobhunt-hero
set -euo pipefail

TRACE_ID="${1:-}"
APP="${2:-}"
ENV="${3:-prod}"

if [[ -z "$TRACE_ID" || -z "$APP" ]]; then
  echo "用法: $0 <traceId> <app_name> [env]" >&2
  echo "  env: prod(默认) | qa" >&2
  exit 2
fi

case "$ENV" in
  prod) ES_HOST=$(python3 "$HOME/.zhaopin/team_config.py" get urls.es_prod) ;;
  qa)   ES_HOST=$(python3 "$HOME/.zhaopin/team_config.py" get urls.es_qa) ;;
  *)    echo "错误: env 只支持 prod/qa" >&2; exit 2 ;;
esac

SOURCE='["@timestamp","ipaddr","level","logger_name","msgBody","exception","thrift","traceId","thread_name","thread_id"]'

TRACE_QUERY=$(jq -cn --arg t "$TRACE_ID" \
  '{bool:{should:[
      {term:{traceId:$t}},
      {term:{traceid:$t}},
      {term:{"thrift.traceId":$t}},
      {term:{"db.traceId":$t}},
      {match_phrase:{msgBody:$t}}
    ],minimum_should_match:1}}')

BODY=$(jq -cn \
  --argjson q "$TRACE_QUERY" \
  --argjson src "$SOURCE" \
  '{
    size: 0,
    query: $q,
    aggs: {
      tmin: {min: {field: "@timestamp"}},
      tmax: {max: {field: "@timestamp"}},
      ips: {terms: {field: "ipaddr.keyword", size: 10}},
      errors: {
        filter: {terms: {level: ["ERROR","WARN"]}},
        aggs: {docs: {top_hits: {size: 20, sort: [{"@timestamp":{"order":"asc"}}], _source: $src}}}
      },
      threads: {
        terms: {field: "thread_name.keyword", size: 30},
        aggs: {
          errors: {
            filter: {terms: {level: ["ERROR","WARN"]}},
            aggs: {docs: {top_hits: {size: 8, sort: [{"@timestamp":{"order":"asc"}}], _source: $src}}}
          },
          sample: {top_hits: {size: 5, sort: [{"@timestamp":{"order":"desc"}}], _source: $src}}
        }
      }
    }
  }')

RAW=$(curl -sS --max-time 45 "${ES_HOST}/logstash-${APP}-*/_search" \
  -H 'Content-Type: application/json' \
  -d "$BODY")

if echo "$RAW" | jq -e '.error' >/dev/null 2>&1; then
  echo "错误: ES 查询失败 app=${APP}" >&2
  echo "$RAW" | jq -c '.error' >&2
  exit 1
fi

if echo "$RAW" | jq -e '(.aggregations.ips.buckets|length? // 0) == 0 and ((.hits.total.value // .hits.total // 0) > 0)' >/dev/null 2>&1; then
  BODY_IP=$(echo "$BODY" | jq '.aggs.ips.terms.field = "ipaddr"')
  RAW=$(curl -sS --max-time 45 "${ES_HOST}/logstash-${APP}-*/_search" \
    -H 'Content-Type: application/json' \
    -d "$BODY_IP")
fi

SUMMARY=$(jq -n \
  --arg t "$TRACE_ID" \
  --arg app "$APP" \
  --argjson raw "$RAW" \
  --argjson src "$SOURCE" \
  '
  def hits: [.hits.hits[]?._source];
  def role:
    if test("^(qtp|thrift-worker|http-nio|catalina-exec|nioEventLoop|reactor-http)";"i") then "main" else "async" end;
  ($raw.hits.total.value // $raw.hits.total // 0) as $total
  | {
      traceId: $t,
      app: $app,
      total: $total,
      tmin: ($raw.aggregations.tmin.value_as_string // $raw.aggregations.tmin.value),
      tmax: ($raw.aggregations.tmax.value_as_string // $raw.aggregations.tmax.value),
      ips: [($raw.aggregations.ips.buckets // [])[].key],
      errors: ($raw.aggregations.errors.docs | hits),
      threads: [($raw.aggregations.threads.buckets // [])[] | {
        thread_name: .key,
        role: (.key|role),
        count: .doc_count,
        errors: (.errors.docs | hits),
        sample: (.sample | hits)
      }],
      companion_async: []
    }
  | .threads |= sort_by([.role != "main", .thread_name])
  | .main_threads = ([.threads[] | select(.role=="main")] | length)
  | .async_threads = ([.threads[] | select(.role=="async")] | length)
  ')

IPS_JSON=$(echo "$SUMMARY" | jq -c '.ips')
TMIN=$(echo "$SUMMARY" | jq -r '.tmin // empty')
TMAX=$(echo "$SUMMARY" | jq -r '.tmax // empty')
TOTAL=$(echo "$SUMMARY" | jq -r '.total')

if [[ "$TOTAL" != "0" && -n "$TMIN" && -n "$TMAX" && "$IPS_JSON" != "[]" ]]; then
  COMP_BODY=$(jq -cn \
    --arg t "$TRACE_ID" \
    --arg gte "${TMIN}||-2s" \
    --arg lte "${TMAX}||+30s" \
    --argjson ips "$IPS_JSON" \
    --argjson src "$SOURCE" \
    '{
      size: 30,
      sort: [{"@timestamp":{"order":"asc"}}],
      _source: $src,
      query: {bool:{
        must: [
          {terms: {ipaddr: $ips}},
          {range: {"@timestamp": {gte: $gte, lte: $lte}}},
          {terms: {level: ["ERROR","WARN"]}}
        ],
        must_not: [
          {term: {traceId: $t}},
          {prefix: {"thread_name.keyword": "qtp"}},
          {prefix: {"thread_name.keyword": "thrift-worker"}},
          {prefix: {"thread_name.keyword": "http-nio"}},
          {prefix: {"thread_name.keyword": "catalina-exec"}}
        ],
        should: [
          {term: {traceId: ""}},
          {bool: {must_not: [{exists: {field: "traceId"}}]}},
          {match_phrase: {msgBody: $t}}
        ],
        minimum_should_match: 1
      }}
    }')
  COMP_RAW=$(curl -sS --max-time 30 "${ES_HOST}/logstash-${APP}-*/_search" \
    -H 'Content-Type: application/json' \
    -d "$COMP_BODY" || true)
  if echo "$COMP_RAW" | jq -e '.hits.hits' >/dev/null 2>&1; then
    SUMMARY=$(jq -n --argjson s "$SUMMARY" --argjson c "$COMP_RAW" \
      '$s | .companion_async = [($c.hits.hits // [])[] ._source]')
  fi
fi

echo "$SUMMARY" | jq .
