#!/usr/bin/env bash
# routes.json: watch-id -> original listening chat id.
# Usage: route.sh get <群名|watch-id> | route.sh set <群名|watch-id> <sessionId> | route.sh clear <群名|watch-id>
set -u
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

OP="${1:?usage: route.sh get|set|clear <群名|watch-id> [sessionId]}"; KEY="${2:?target required}"; SID="${3:-}"
WD="$(find_watch_dir_by_group "$KEY")"
[ -n "$WD" ] || die "no instance for $KEY"
ID="$(basename "$WD")"
ROUTES="$WATCH_ROOT/routes.json"
[ -f "$ROUTES" ] || echo '{}' >"$ROUTES"

python3 - "$ROUTES" "$OP" "$ID" "$SID" "$WD/target.json" <<'PY'
import json, sys
path, op, wid, sid, target_path = sys.argv[1:]
r = json.load(open(path))
if op == "get":
    print(r.get(wid, ""))
elif op == "set":
    if not sid: sys.exit("sessionId required")
    target = json.load(open(target_path))
    if target.get("session") and target["session"] != sid:
        sys.exit("route must use the current listening session from target.json")
    r[wid] = sid; json.dump(r, open(path, "w"), ensure_ascii=False, indent=2); print(sid)
elif op == "clear":
    r.pop(wid, None); json.dump(r, open(path, "w"), ensure_ascii=False, indent=2); print("cleared")
else:
    sys.exit(f"unknown op {op}")
PY
