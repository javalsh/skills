#!/usr/bin/env bash
# Usage: stop.sh <群名|watch-id> | stop.sh --all
set -u
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

stop_one() {
  local wd="$1" id label
  id="$(basename "$wd")"
  label="$(label_for "$id")"
  # Fence recovery before any network send or service shutdown can block.
  python3 - "$wd" "$SCRIPTS_DIR" <<'PY_STOP'
import sys
sys.path.insert(0, sys.argv[2])
from consumer_supervisor import stop_intent, recovery_barrier
stop_intent(sys.argv[1])
recovery_barrier(sys.argv[1])
PY_STOP
  if [ -f "$wd/codex-bridge/config.json" ]; then
    bash "$SCRIPTS_DIR/codex-bridge.sh" stop "$id"
  fi
  # The outbox retains accepted/unknown announcements. Stop regardless of send
  # outcome; a later stop reuses the same operation instead of sending again.
  [ -f "$wd/ready" ] && announce "$wd" "已停止"
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null
  rm -f "$LAUNCH_AGENTS/$label.plist"
  local pid; pid="$(cat "$wd/watch.pid" 2>/dev/null)"
  if [ -n "$pid" ]; then
    pkill -TERM -P "$pid" 2>/dev/null
    kill -TERM "$pid" 2>/dev/null
  fi
  pkill -TERM -f "watch_filter.py $wd" 2>/dev/null
  # Keep PID evidence until the process is actually gone; cleanup must defer
  # when a signal was denied or shutdown is still in progress.
  rm -f "$wd/ready"
  python3 - "$wd" "$SCRIPTS_DIR" <<'PY'
import sys
sys.path.insert(0, sys.argv[2])
from watch_common import lease_release
lease_release(sys.argv[1])
PY
  python3 - "$wd" "$SCRIPTS_DIR" <<'PY'
import json, os, sys, time
sys.path.insert(0, sys.argv[2])
from watch_common import append
wd = sys.argv[1]
seq = sum(1 for _ in open(os.path.join(wd, "transcript.ndjson"))) if os.path.exists(os.path.join(wd, "transcript.ndjson")) else 0
append(os.path.join(wd, "events.ndjson"), {"type": "stopped", "seq": seq, "reason": "stop.sh",
                                         "time": time.strftime("%Y-%m-%d %H:%M:%S")})
PY
  python3 "$SCRIPTS_DIR/state_lifecycle.py" cleanup --watch-dir "$wd" --wait 5 \
    || echo "cleanup deferred; state retained, retry on next start or inspect cleanup.json" >&2
  echo "stopped $id ($(json_get "$wd/target.json" group_title))"
}

[ $# -ge 1 ] || die "usage: stop.sh <群名|watch-id> | --all"
if [ "$1" = "--all" ]; then
  for d in "$WATCH_ROOT"/*/; do [ -f "$d/target.json" ] && stop_one "${d%/}"; done
  exit 0
fi
WD="$(find_watch_dir_by_group "$1")"
[ -n "$WD" ] || die "no instance for $1"
stop_one "$WD"
