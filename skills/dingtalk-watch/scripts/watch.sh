#!/usr/bin/env bash
# Daemon body run by launchd: dws listener -> watch_filter.py. Usage: watch.sh <watch-id>
set -u
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

WATCH_ID="${1:?usage: watch.sh <watch-id>}"
WD="$WATCH_ROOT/$WATCH_ID"
[ -f "$WD/target.json" ] || die "no target.json in $WD"
python3 "$SCRIPTS_DIR/check-dws.py" >/dev/null || die "daemon DWS version check failed; inspect its PATH before restarting"

CID="$(json_get "$WD/target.json" conversation_id)"
PROFILE="$(json_get "$WD/target.json" profile)"
rm -f "$WD/ready"
echo $$ >"$WD/watch.pid"
trap 'rm -f "$WD/ready"' EXIT

dws event +listen-im --kind group --chat-id "$CID" --profile "$PROFILE" -f ndjson 2>&1 \
  | python3 -u "$SCRIPTS_DIR/watch_filter.py" "$WD"
rc=${PIPESTATUS[1]}
rm -f "$WD/ready"
if [ "$rc" = "0" ]; then
  # /停止监听 handled by filter: bootout already requested, do not let launchd restart us
  exit 0
fi
echo "[watch] listener closed rc=$rc, exiting for launchd restart" >&2
exit 1
