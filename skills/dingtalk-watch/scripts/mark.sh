#!/usr/bin/env bash
# Put a 思考中 / 已完成 text-emotion reaction on a trigger message.
# Usage: mark.sh <群名|watch-id> <message_id> thinking|done
#   thinking: add 「思考中」          done: remove 「思考中」, add 「已完成」
set -u
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

KEY="${1:?usage: mark.sh <群名|watch-id> <message_id> thinking|done}"
MSG="${2:?message_id required}"
STATE="${3:?thinking|done}"
WD="$(find_watch_dir_by_group "$KEY")"
[ -n "$WD" ] || die "no instance for $KEY"
T="$WD/target.json"
CID="$(json_get "$T" conversation_id)"; PROFILE="$(json_get "$T" profile)"

emo() {
  # emo add|remove thinking|done
  local id bg text
  id="$(json_get "$T" "emotions.$2.id")"; bg="$(json_get "$T" "emotions.$2.bg")"; text="$(json_get "$T" "emotions.$2.text")"
  [ -n "$id" ] || die "emotions.$2 missing in target.json; re-run start"
  dws chat "+messages-$1-text-emotion" --conversation-id "$CID" --msg-id "$MSG" --profile "$PROFILE" \
    --emotion-id "$id" --emotion-name "$text" --text "$text" --background-id "$bg" --yes -f json >/dev/null 2>&1
}

case "$STATE" in
  thinking) emo add thinking || die "add 思考中 failed" ;;
  done) emo remove thinking || true; emo add done || die "add 已完成 failed" ;;
  *) die "state must be thinking|done" ;;
esac
echo "$STATE $MSG"
