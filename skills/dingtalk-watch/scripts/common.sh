#!/usr/bin/env bash
# Shared helpers; source from the other scripts.

WATCH_ROOT="${DINGTALK_WATCH_ROOT:-$HOME/.dingtalk-watch}"
LAUNCH_AGENTS="${DINGTALK_WATCH_LAUNCH_AGENTS:-$HOME/Library/LaunchAgents}"
LABEL_PREFIX="com.dingtalk-watch"
SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

die() { echo "ERROR: $*" >&2; exit 1; }

need_cmd() { command -v "$1" >/dev/null 2>&1 || die "missing command: $1"; }

json_get() {
  # json_get <file> <dotted.key>
  python3 - "$1" "$2" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(1)
for k in sys.argv[2].split("."):
    d = d.get(k) if isinstance(d, dict) else None
    if d is None:
        break
print("" if d is None else (d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)))
PY
}

watch_id_for() {
  # watch_id_for <profile> <conversation_id>; account and full group identity.
  python3 - "$1" "$2" <<'PY'
import hashlib, json, sys
identity = json.dumps(sys.argv[1:3], ensure_ascii=False, separators=(",", ":"))
print("v2-" + hashlib.sha256(identity.encode()).hexdigest()[:24])
PY
}

label_for() { echo "$LABEL_PREFIX.$1"; }

role_label() {
  case "$1" in product) echo "产品" ;; frontend) echo "前端" ;; backend) echo "后端" ;; qa) echo "测试" ;; *) echo "$1" ;; esac
}

announce() {
  # One stable operation per instance generation/status; failure must not prevent stop.
  local t="$1/target.json"
  local epoch
  epoch="$(json_get "$t" announcement_epoch)"
  [ -n "$epoch" ] || epoch="$(json_get "$t" started_at)"
  python3 "$SCRIPTS_DIR/send-message.py" --watch-dir "$1" --op-id "system:$2:$epoch" \
    --text "[$(json_get "$t" self_name)的AI·$(json_get "$t" role_label)] $2" --yes --defer-reconcile \
    >"$1/announce-last.json" 2>"$1/announce-last.stderr" \
    || echo "WARN: announce '$2' outcome unknown; inspect outbox, do not resend" >&2
}

find_watch_dir_by_group() {
  # Refuse ambiguous group names instead of acting on another account's instance.
  python3 - "$WATCH_ROOT" "$1" <<'PY'
import json, pathlib, sys
root, key = pathlib.Path(sys.argv[1]), sys.argv[2]
matches = []
for target in root.glob("*/target.json"):
    if target.parent.name == key:
        print(target.parent); sys.exit(0)
    with target.open(encoding="utf-8") as f:
        data = json.load(f)
    if data.get("group_title") == key:
        matches.append(target.parent)
if len(matches) > 1:
    sys.exit("ambiguous group title; use watch-id: " + ", ".join(p.name for p in matches))
if matches:
    print(matches[0])
PY
}

is_running() {
  # is_running <watch-dir>
  local pid
  pid="$(cat "$1/watch.pid" 2>/dev/null)"
  [ -n "$pid" ] || return 1
  python3 - "$pid" <<'PY'
import os, sys
try:
    os.kill(int(sys.argv[1]), 0)
except PermissionError:
    sys.exit(2)
except (OSError, ValueError):
    sys.exit(1)
PY
}

launchd_loaded() {
  launchctl print "gui/$(id -u)/$1" >/dev/null 2>&1
}

line_count() { [ -f "$1" ] && wc -l <"$1" | tr -d ' ' || echo 0; }
