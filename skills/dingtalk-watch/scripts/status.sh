#!/usr/bin/env bash
# Usage: status.sh [--json]
set -u
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

rows=()
for d in "$WATCH_ROOT"/*/; do
  [ -f "$d/target.json" ] || continue
  d="${d%/}"; id="$(basename "$d")"
  is_running "$d"; probe=$?
  if [ "$probe" = 2 ]; then st="unknown"
  elif [ "$probe" = 0 ] && [ -f "$d/ready" ]; then st="running"
  elif launchd_loaded "$(label_for "$id")"; then st="starting"
  else st="stopped"; fi
  rows+=("$(python3 - "$d" "$st" "$SCRIPTS_DIR" <<'PY'
import json, os, sys, time
sys.path.insert(0, sys.argv[3])
from watch_common import lease_state, pending_events
from health import evaluate
from consumer_state import evaluate as evaluate_consumer
wd, st = sys.argv[1], sys.argv[2]
bridge = None
def read_state(name):
    path = os.path.join(wd, name)
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as source:
        return json.load(source)
history_sync = read_state('history-sync.json')
history_poll = read_state('history-poll.json')
recent_history = read_state('recent-history.json')
recent_poll = read_state('recent-poll.json')
at_index = read_state('at-index-state.json')
health = evaluate(wd, running=st in ('running', 'starting'))
if os.path.exists(os.path.join(wd, 'codex-bridge', 'config.json')):
    from codex_bridge import Bridge
    bridge = Bridge(wd).status()
t = json.load(open(os.path.join(wd, "target.json")))
consumer = evaluate_consumer(wd, bridge=bridge)
cursor = int(open(os.path.join(wd, "cursor")).read().strip() or 0) if os.path.exists(os.path.join(wd, "cursor")) else 0
last, backlog, oldest = None, 0, None
ev_path = os.path.join(wd, "events.ndjson")
if os.path.exists(ev_path):
    for line in open(ev_path, encoding="utf-8"):
        try: e = json.loads(line)
        except Exception: continue
        if e.get("type") == "message":
            last = e.get("create_time")
    pending = pending_events(wd)
    backlog = len(pending)
    oldest = min((e["create_time"] for e in pending if e.get("create_time")), default=None)
sentinel, linfo = lease_state(wd)
pending_age = None
if oldest:
    try:
        pending_age = int(time.time() - time.mktime(time.strptime(oldest, "%Y-%m-%d %H:%M:%S")))
    except Exception:
        pending_age = None
note = ""
if st == "unknown":
    note = "进程检查被沙箱拒绝；在获准的权限上下文中重查，不能据此认定已停止"
if st == "running":
    if sentinel == "offline":
        note = (f"守护在、哨兵离线：{backlog} 条触发等待派发或接手，重新 start 接管" if backlog
                else "守护在、哨兵离线：重新 start 接管")
    elif sentinel == "stale":
        note = f"守护在、哨兵心跳过期（已 {linfo.get('age_sec')}s 未续租）：可能卡住，重新 start 接管"
    elif backlog and pending_age is not None and pending_age > 300:
        note = f"哨兵在线，有触发已等待 {pending_age}s 尚未完成交接；是否已接手另看 consumer 和任务进度"
    elif backlog:
        note = f"哨兵在线，{backlog} 条触发等待派发或接手"
elif backlog and st != "unknown":
    note = f"已停止，{backlog} 条触发尚未确认接手"
if bridge and bridge['enabled']:
    bridge_note = f"Codex bridge={bridge['bridge']} wake={bridge['wake_status']} probe_verified={bridge['probe_verified']}"
    activity = bridge.get('activity', {})
    bridge_note += '；任务状态=' + str(activity.get('phase', 'unknown'))
    if consumer['state'] == 'degraded':
        bridge_note += '；需要核对原聊天状态，保留原任务'
    elif consumer['state'] in ('waiting', 'observing'):
        bridge_note += '；后台继续观察，尚未达到任务异常提醒条件'
    note = '; '.join(filter(None, [note, bridge_note]))
if history_sync.get('last_error') or history_poll.get('last_error'):
    note = '; '.join(filter(None, [note, '历史补齐失败，已同步至 ' + str(history_sync.get('history_synced_until'))
        + '；后台下次尝试时间 ' + str(history_poll.get('next_attempt_at'))]))
if at_index.get('last_error'):
    note = '; '.join(filter(None, [note, '@索引查询未完成，保留 ' + str(at_index.get('pending_count', 0))
        + ' 条候选；下次查询时间 ' + str(at_index.get('next_query_at'))]))
if health['codes']:
    note = '; '.join(filter(None, [note, '接收链路告警：' + ', '.join(health['codes'])]))
if st in ('running', 'starting') and consumer['state'] == 'degraded':
    note = '; '.join(filter(None, [note, '消费者未就绪：' + consumer['reason']]))
readiness = ('ready' if st == 'running' and consumer['state'] == 'ready'
             and not health['codes'] and not at_index.get('last_error') else 'degraded')
if st not in ('running', 'starting'):
    readiness = st
print(json.dumps({"watch_id": t["watch_id"], "group": t["group_title"], "self": t["self_name"],
    "role": t["role"], "mode": "super-agent", "runtime": t["runtime"], "workspace": t["workspace"],
    "session": t.get("session") or "", "status": st, "sentinel": sentinel, "note": note,
    "last_event": last or "", "backlog": backlog, "pending_age_sec": pending_age,
    "transcript_lines": sum(1 for _ in open(os.path.join(wd, "transcript.ndjson"))) if os.path.exists(os.path.join(wd, "transcript.ndjson")) else 0,
    "cursor": cursor, "codex_bridge": bridge, "history_sync": history_sync,
    "readiness": readiness, "consumer": consumer,
    "consumer_supervisor": read_state("consumer-supervisor.json"),
    "state_version": read_state("state-version.json"),
    "migration": read_state("migration.json"), "cleanup": read_state("cleanup.json"),
    "recent_history": recent_history, "recent_poll": recent_poll,
    "history_poll": history_poll, "history_health": health, "at_index": at_index}, ensure_ascii=False))
PY
)")
done

if [ "${1:-}" = "--json" ]; then
  printf '%s\n' "${rows[@]}" | python3 -c "import json,sys; print(json.dumps([json.loads(l) for l in sys.stdin if l.strip()], ensure_ascii=False, indent=2))"
  exit 0
fi
[ ${#rows[@]} -gt 0 ] || { echo "no instances under $WATCH_ROOT"; exit 0; }
printf '%s\n' "${rows[@]}" | python3 -c "
import json, sys
rows = [json.loads(l) for l in sys.stdin if l.strip()]
cols = ['watch_id','group','self','role','mode','runtime','status','readiness','sentinel','last_event','backlog','cursor','workspace']
w = {c: max(len(c), *(len(str(r[c])) for r in rows)) for c in cols}
print('  '.join(c.ljust(w[c]) for c in cols))
for r in rows:
    print('  '.join(str(r[c]).ljust(w[c]) for c in cols))
    if r.get('note'):
        print('  -> ' + r['note'])
"
