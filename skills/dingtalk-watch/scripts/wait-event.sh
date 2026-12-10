#!/usr/bin/env bash
# Block until a trigger event newer than the cursor, a `stopped` line, or timeout.
# Usage: wait-event.sh <群名|watch-id> [--timeout SECONDS]
# Prints exactly one JSON line: {"type":"message",...} | {"type":"stopped",...} | {"type":"heartbeat"}
# The returned line carries "lease": online|stale|offline — the lease is held by the
# session itself (lease.sh --hold), not by this script: this script exits on every
# event, so a lease owned here would lapse during the AI's processing window.
set -u
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

KEY="${1:?usage: wait-event.sh <群名|watch-id> [--timeout N]}"; shift
TIMEOUT=0
while [ $# -gt 0 ]; do
  case "$1" in --timeout) TIMEOUT="$2"; shift 2 ;; *) die "unknown flag $1" ;; esac
done
WD="$(find_watch_dir_by_group "$KEY")"
[ -n "$WD" ] || die "no instance for $KEY"

exec python3 -u - "$WD" "$TIMEOUT" "$SCRIPTS_DIR" <<'PY'
import fcntl, json, os, sys, time
sys.path.insert(0, sys.argv[3])
from watch_common import lease_state, load_ndjson, pending_events
from result_events import pending_result
from consumer_state import record
wd, timeout = sys.argv[1], float(sys.argv[2])
ev_path = os.path.join(wd, "events.ndjson")
cur_path = os.path.join(wd, "cursor")
deadline = time.time() + timeout if timeout > 0 else None
guard = open(os.path.join(wd, '.consumer.lock'), 'a')
try:
    fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit('another wait-event consumer is already attached')

def cursor():
    try: return int(open(cur_path).read().strip() or 0)
    except Exception: return 0

def scan():
    # Stop takes priority over unhandled work. A later start removes this marker.
    stopped = [e for e in load_ndjson(ev_path) if e.get("type") == "stopped"]
    if stopped: return stopped[-1]
    completed = pending_result(wd)
    if completed: return completed
    pending = pending_events(wd, include_claimed=False)
    return pending[0] if pending else None

while True:
    record(wd, 'waiting')
    hit = scan()
    if hit:
        out = dict(hit)
        out["lease"] = lease_state(wd)[0]
        record(wd, 'stopped' if hit['type'] == 'stopped' else 'processing')
        print(json.dumps(out, ensure_ascii=False)); sys.exit(0)
    if deadline and time.time() >= deadline:
        record(wd, 'needs_wait')
        print(json.dumps({"type": "heartbeat", "cursor": cursor(), "lease": lease_state(wd)[0]})); sys.exit(0)
    time.sleep(min(1, max(0, deadline - time.time())) if deadline else 1)
PY
