#!/usr/bin/env bash
# Usage: start.sh <群名> --role product|frontend|backend|qa [--profile corpId:userId]
#        [--runtime NAME] [--workspace PATH] --session ID [--brief FILE] [--since 'YYYY-MM-DD HH:MM:SS']
#        [--create-group] [--requirement-url URL ...] (product only)
#        Codex: --session UUID --codex-thread UUID (current chat); --manual-dispatch for explicit foreground wait
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
if [ "${DINGTALK_WATCH_START_GUARD:-}" != "$(python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[1]).resolve())' "$WATCH_ROOT")" ]; then
  exec python3 "$SCRIPTS_DIR/state_lifecycle.py" start-guard --watch-dir "$WATCH_ROOT" \
    --command bash "$SCRIPTS_DIR/start.sh" "$@"
fi
need_cmd dws; need_cmd python3; need_cmd launchctl

GROUP=""; ROLE=""; PROFILE=""; DISPATCH="super-agent"; RUNTIME="${DINGTALK_WATCH_RUNTIME:-unknown}"
REQUIREMENT_ARGS=()
CREATE_GROUP=0
WORKSPACE="$PWD"; SESSION=""; BRIEF=""; HISTORY_SINCE=""; CODEX_THREAD=""; MANUAL_DISPATCH=0
while [ $# -gt 0 ]; do
  case "$1" in
    --create-group) CREATE_GROUP=1; shift ;;
    --requirement-url) REQUIREMENT_ARGS+=(--requirement-url "$2"); shift 2 ;;
    --role) ROLE="$2"; shift 2 ;;
    --profile) PROFILE="$2"; shift 2 ;;
    --runtime) RUNTIME="$2"; shift 2 ;;
    --workspace) WORKSPACE="$2"; shift 2 ;;
    --session) SESSION="$2"; shift 2 ;;
    --codex-thread) CODEX_THREAD="$2"; shift 2 ;;
    --manual-dispatch) MANUAL_DISPATCH=1; shift ;;
    --brief) BRIEF="$2"; shift 2 ;;
    --since) HISTORY_SINCE="$2"; shift 2 ;;
    -*) die "unknown flag $1" ;;
    *) [ -z "$GROUP" ] && GROUP="$1" || die "unexpected arg $1"; shift ;;
  esac
done
[ -n "$GROUP" ] || die "group title required"
case "$ROLE" in product|frontend|backend|qa) ;; *) die "--role must be product|frontend|backend|qa" ;; esac
[ -n "$SESSION" ] || die "--session must identify the current listening chat; do not create a dispatcher chat"
[ "${#REQUIREMENT_ARGS[@]}" = 0 ] || [ "$ROLE" = product ] || die "--requirement-url requires product role"
if [ "$CREATE_GROUP" = 1 ]; then
  [ "$ROLE" = product ] && [ "${#REQUIREMENT_ARGS[@]}" -gt 0 ] || die "--create-group requires product role and --requirement-url"
fi
[ -z "$BRIEF" ] || [ -f "$BRIEF" ] || die "brief file not found: $BRIEF"
[ -z "$CODEX_THREAD" ] || { [ "$RUNTIME" = codex ] && [ "$MANUAL_DISPATCH" = 0 ]; } || die "--codex-thread requires Codex event mode"
if [ "$RUNTIME" = codex ] && [ "$MANUAL_DISPATCH" = 0 ]; then
  [ -n "$CODEX_THREAD" ] || die "Codex event mode requires --codex-thread <current listening chat UUID>; use --manual-dispatch only for explicit manual-wait mode"
  python3 -c 'import sys,uuid; uuid.UUID(sys.argv[1])' "$CODEX_THREAD" || die "invalid Codex thread UUID"
  [ "$SESSION" = "$CODEX_THREAD" ] || die "--session and --codex-thread must identify the same current listening chat"
  python3 "$SCRIPTS_DIR/codex_bridge.py" doctor >/dev/null
fi
if [ -n "$HISTORY_SINCE" ]; then
  python3 -c 'import datetime,sys; datetime.datetime.strptime(sys.argv[1], "%Y-%m-%d %H:%M:%S")' "$HISTORY_SINCE" || die "invalid --since timestamp"
fi

# 1. self identity from dws profile
python3 "$SCRIPTS_DIR/check-dws.py" >/dev/null || die "DWS version check failed; no account/group operation attempted"
PROFILE_JSON="$(dws profile list -f json 2>/dev/null)" || die "dws profile list failed"
read -r PROFILE SELF_UID SELF_NAME < <(python3 - "$PROFILE_JSON" "$PROFILE" <<'PY'
import json, sys
d = json.loads(sys.argv[1]); want = sys.argv[2] or d.get("currentProfile")
for p in d.get("profiles", []):
    if p["profile"] == want:
        if p.get("status") != "active":
            sys.exit(f"profile {want} is {p.get('status')}, run: dws login")
        if ":" not in p["profile"]:
            sys.exit(f"profile {p['profile']} is not the full corpId:userId format; "
                     "fact-source bindings written with it fail identity checks. "
                     "Run 'dws auth login --profile " + p["profile"].split(":")[0] +
                     "' to re-login with the canonical name, then rerun this script")
        print(p["profile"], p["userId"], p["userName"]); break
else:
    sys.exit(f"profile not found: {want}")
PY
) || die "profile resolution failed"

# Coordination runs in an existing listener; no service endpoint/token required.
PROTOCOL_SCRIPTS="$(dirname "$(dirname "$SCRIPTS_DIR")")/req-group-protocol/scripts"
[ -f "$PROTOCOL_SCRIPTS/listener_stage.py" ] || die "req-group-protocol dependency missing; update/install it before starting"
if [ ! -f "$PROTOCOL_SCRIPTS/repair-fact-source.sh" ] || [ ! -f "$PROTOCOL_SCRIPTS/repair-binding-maintainer.py" ]; then
  echo "WARN: installed req-group-protocol is outdated (missing binding repair scripts)." >&2
  echo "WARN: It may create fact sources without the profile format gate. Update the skill before going online:" >&2
  echo "WARN:   git pull origin main in the skill repo, or reinstall via the skills CLI." >&2
fi

SELF_OPEN_ID="$(dws contact user search --query "$SELF_NAME" --profile "$PROFILE" -f json 2>/dev/null \
  | python3 -c "
import json,sys; uid=sys.argv[1]
for u in json.load(sys.stdin).get('result',[]):
    if u.get('userId')==uid: print(u['openDingTalkId']); break
" "$SELF_UID")"
[ -n "$SELF_OPEN_ID" ] || die "cannot resolve openDingTalkId for $SELF_NAME ($SELF_UID)"

# 2. group -> conversation_id (exact title match)
if [ "$CREATE_GROUP" = 1 ]; then
  CID="$(python3 "$SCRIPTS_DIR/create-requirement-group.py" --name "$GROUP" --profile "$PROFILE" "${REQUIREMENT_ARGS[@]}")" \
    || die "requirement group creation incomplete; preserve group-creation ledger"
else
CID="$(dws chat +chat-search --query "$GROUP" --limit 50 --profile "$PROFILE" -f json 2>/dev/null \
  | python3 -c "
import json,sys; title=sys.argv[1]
d=json.load(sys.stdin)
groups=(d.get('result') or {}).get('groups') or d.get('chats') or []
hits=[g for g in groups if g.get('title')==title]
if len(hits)!=1: sys.exit(f'expected exactly 1 group titled {title!r}, got {len(hits)}')
print(hits[0]['openConversationId'])
" "$GROUP")" || die "group resolution failed"
fi

WATCH_ID="$(watch_id_for "$PROFILE" "$CID")"
# Preserve a legacy directory only when its complete account and group identity match.
WATCH_ID="$(python3 - "$WATCH_ROOT" "$PROFILE" "$CID" "$WATCH_ID" <<'PY'
import json, pathlib, sys
root, profile, cid, proposed = sys.argv[1:]
matches = []
for path in pathlib.Path(root).glob("*/target.json"):
    with path.open(encoding="utf-8") as f:
        t = json.load(f)
    if t.get("profile") == profile and t.get("conversation_id") == cid:
        matches.append(path.parent.name)
if len(matches) > 1:
    sys.exit("multiple instances for this account/group: " + ", ".join(matches))
print(matches[0] if matches else proposed)
PY
)"
WD="$WATCH_ROOT/$WATCH_ID"
if { [ "$RUNTIME" != codex ] || [ "$MANUAL_DISPATCH" = 1 ]; } && [ -f "$WD/codex-bridge/config.json" ]; then
  python3 -c 'import json,sys; sys.exit(1 if json.load(open(sys.argv[1])).get("enabled") else 0)' "$WD/codex-bridge/config.json" \
    || die "Codex bridge is enabled; stop it and recover outstanding work before choosing manual dispatch"
fi
python3 - "$WD" "$SESSION" "$RUNTIME" "$MANUAL_DISPATCH" "$SCRIPTS_DIR" <<'PYROUTE'
import json, pathlib, sys
sys.path.insert(0, sys.argv[5])
from watch_common import lease_state
wd, session, runtime, manual = pathlib.Path(sys.argv[1]), *sys.argv[2:5]
def read(path):
    return json.loads(path.read_text()) if path.exists() else {}
config = read(wd/'codex-bridge/config.json')
state = read(wd/'codex-bridge/state.json')
if config.get('thread_id') != session and state.get('active_token'):
    sys.exit('finish/recover the outstanding wake in its original chat before moving the listener')
routes = read(wd.parent/'routes.json')
old_session = routes.get(wd.name) or read(wd/'target.json').get('session')
if (old_session and old_session != session and (runtime != 'codex' or manual == '1')
        and lease_state(str(wd))[0] == 'online'):
    sys.exit('release the old foreground listener lease before binding the current chat')
PYROUTE
LABEL="$(label_for "$WATCH_ID")"
mkdir -p "$WD"
WAS_LOADED=0
if launchd_loaded "$LABEL"; then WAS_LOADED=1; fi

# 3. refuse role change on a running instance
if [ -f "$WD/target.json" ] && [ "$WAS_LOADED" = "1" ]; then
  OLD_ROLE="$(json_get "$WD/target.json" role)"
  [ "$OLD_ROLE" = "$ROLE" ] || die "instance $WATCH_ID is running with role=$OLD_ROLE; stop it first"
fi

# Validate runtime compatibility and migrate BEFORE changing target/brief,
# reclaiming queues, or publishing product documents.
BIN="$(python3 "$SCRIPTS_DIR/install-runtime.py" "$WATCH_ROOT/bin")" || die "daemon runtime import check failed"
PLIST="$LAUNCH_AGENTS/$LABEL.plist"
if [ "$WAS_LOADED" = "1" ]; then
  python3 - "$PLIST" "$BIN/watch.sh" <<'PY' || die "daemon bundle changed; stop this instance, then start in the current chat to load the new runtime (tasks/outbox are retained)"
import plistlib, sys
try:
    with open(sys.argv[1], 'rb') as source:
        args = plistlib.load(source).get('ProgramArguments', [])
except (OSError, ValueError):
    sys.exit(1)
sys.exit(0 if sys.argv[2] in args else 1)
PY
fi
python3 "$SCRIPTS_DIR/state_lifecycle.py" migrate --watch-dir "$WD" --runtime "$(basename "$BIN")" \
  --profile "$PROFILE" --conversation-id "$CID" >&2 || die "state migration blocked; preserve migration.json and its backups"
# A stop may have completed before its detached cleanup process could run.
if { [ -f "$WD/cleanup.json" ] || [ -f "$WD/stop-requested.json" ]; } && [ "$WAS_LOADED" = "0" ]; then
  python3 "$SCRIPTS_DIR/state_lifecycle.py" cleanup --watch-dir "$WD" >&2 \
    || die "deferred cleanup could not finish; inspect cleanup.json before restarting"
fi

# 4. group members (user accounts only); used for fallback @群主/@全部真人 and identifying the group owner
dws chat +chat-members-list --conversation-id "$CID" --member-types user --profile "$PROFILE" -f json >"$WD/.members.json" 2>/dev/null \
  || die "chat-members-list failed for $GROUP"

# 5. roster of AIs in this group: latest 「[X的AI·角色] 已上线/已停止」 announcement per account
dws chat +chat-messages --group "$CID" --limit 200 --profile "$PROFILE" -f json >"$WD/.recent.json" 2>/dev/null || echo '{}' >"$WD/.recent.json"

# text emotions used as 思考中 / 已完成 reactions on trigger messages; created once per instance and cached
OLD_EMOTIONS="$(json_get "$WD/target.json" emotions 2>/dev/null || true)"

python3 - "$WD/target.json" "$GROUP" "$CID" "$PROFILE" "$SELF_UID" "$SELF_NAME" "$SELF_OPEN_ID" \
  "$ROLE" "$DISPATCH" "$RUNTIME" "$WORKSPACE" "$SESSION" "$LABEL" "$WATCH_ID" "$WD/.members.json" \
  "$(role_label "$ROLE")" "$WD/.recent.json" "$OLD_EMOTIONS" "$HISTORY_SINCE" "$WAS_LOADED" "$MANUAL_DISPATCH" <<'PY'
import json, re, subprocess, sys, time, uuid
a = sys.argv[1:]
m = json.load(open(a[14], encoding="utf-8"))
if not m.get("complete"):
    sys.exit("group member list incomplete; retry start")
members = [{"name": u["name"], "nick": u.get("nick"), "open_id": u["openDingtalkId"], "role": u.get("role", "")} for u in m.get("users", [])]
ann = re.compile(r"^\[(?P<name>.+?)的AI·(?P<role>[^\]]+)\]\s*(?P<status>已上线|已停止)")
roster = {}
try:
    msgs = json.load(open(a[16], encoding="utf-8")).get("messages", [])
except Exception:
    msgs = []
for msg in sorted(msgs, key=lambda x: x.get("createTime", "")):
    hit = ann.match((msg.get("text") or "").strip())
    if hit:
        roster[msg.get("senderId")] = {"name": hit["name"], "role": hit["role"], "status": hit["status"],
                                       "open_id": msg.get("senderId"), "time": msg.get("createTime")}
roster[a[6]] = {"name": a[5], "role": a[15], "status": "已上线", "open_id": a[6],
                "time": time.strftime("%Y-%m-%d %H:%M:%S")}
try:
    emotions = json.loads(a[17]) if a[17] else {}
except Exception:
    emotions = {}
for key, text in (("thinking", "思考中"), ("done", "已完成")):
    if emotions.get(key, {}).get("id"):
        continue
    r = subprocess.run(["dws", "chat", "+messages-create-text-emotion", "--emotion-name", text, "--text", text,
                        "--profile", a[3], "--yes", "-f", "json"], capture_output=True, text=True, check=False)
    try:
        res = json.loads(r.stdout)["result"]
        emotions[key] = {"id": res["emotionId"], "bg": res["backgroundId"], "text": text}
    except Exception:
        sys.exit(f"create text emotion {text!r} failed: {r.stdout or r.stderr}")
try:
    previous = json.load(open(a[0], encoding="utf-8"))
except FileNotFoundError:
    previous = {}
json.dump({
  "watch_id": a[13], "group_title": a[1], "conversation_id": a[2],
  "profile": a[3], "self_user_id": a[4], "self_name": a[5], "self_open_id": a[6],
  "role": a[7], "role_label": a[15], "dispatch": a[8], "runtime": a[9], "workspace": a[10], "session": a[11],
  "dispatch_mode": "codex-event" if a[9] == "codex" and a[20] == "0" else "manual",
  "launchd_label": a[12], "members": members, "roster": list(roster.values()), "emotions": emotions,
  "started_at": previous.get("started_at") if a[19] == "1" and previous.get("started_at") else time.strftime("%Y-%m-%d %H:%M:%S"),
  "announcement_epoch": previous.get("announcement_epoch") if a[19] == "1" and previous.get("announcement_epoch") else uuid.uuid4().hex,
  "history_since": a[18] or previous.get("history_since"),
}, open(a[0], "w"), ensure_ascii=False, indent=2)
PY
rm -f "$WD/.members.json" "$WD/.recent.json"

# 6. brief
if [ -n "$BRIEF" ]; then
  if [ ! "$BRIEF" -ef "$WD/brief.md" ]; then
    cp "$BRIEF" "$WD/brief.md"
  fi
elif [ ! -f "$WD/brief.md" ]; then
  printf '# brief（%s / %s）\n\n待角色 skill 写入。本文件可随时编辑，下次唤醒生效。\n' "$GROUP" "$ROLE" >"$WD/brief.md"
fi
touch "$WD/transcript.ndjson" "$WD/events.ndjson"
[ -f "$WD/cursor" ] || echo 0 >"$WD/cursor"
[ -f "$WD/tasks.json" ] || printf '{"tasks":[]}\n' >"$WD/tasks.json"
mkdir -p "$WD/results"
# Preserve acknowledged IDs and recover unclaimed pending work after a stop/crash.
python3 - "$WD" "$SCRIPTS_DIR" <<'PYRESTART'
import sys
sys.path.insert(0, sys.argv[2])
from watch_common import prepare_restart
prepare_restart(sys.argv[1])
PYRESTART

# Replace an old HTTP poller before the daemon starts. This copies scripts and
# preserves the old registration; it neither claims ownership nor writes docs.
if [ -f "$WD/stage-coordination.json" ]; then
  python3 - "$WD" "$PROTOCOL_SCRIPTS" <<'PYREGISTER'
import importlib.util, json, pathlib, sys
wd, scripts = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location('refresh_stage', scripts / 'shared-stage.py')
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
module.register(wd, json.loads((wd / 'stage-coordination.json').read_text())['node_id'])
PYREGISTER
fi

# 7. first start: prefill the last 20 messages; unanswered @本人 among them become backlog events
if [ "$(line_count "$WD/transcript.ndjson")" = "0" ]; then
  python3 - "$WD" "$SCRIPTS_DIR" <<'PY'
import datetime, json, os, sys
sys.path.insert(0, sys.argv[2])
from watch_common import at_index_ids, fetch_messages, ingest, iso, now8
wd = sys.argv[1]
target = json.load(open(os.path.join(wd, "target.json")))
msgs = fetch_messages(target, limit=20)
start = now8() - datetime.timedelta(days=1)
at_ids = at_index_ids(target, iso(start), iso(now8()))
seq, n_new, n_ev, _ = ingest(wd, target, msgs, set(), 0, "prefill", at_ids=at_ids)
open(os.path.join(wd, "cursor"), "w").write("0" if n_ev else str(seq))
print(f"prefill: {n_new} messages, {n_ev} backlog trigger(s)", file=sys.stderr)
PY
fi

# Product startup creates and pins the source before listening, even without a PRD.
if [ "$ROLE" = product ]; then
  PROTOCOL_SCRIPTS="$(dirname "$(dirname "$SCRIPTS_DIR")")/req-group-protocol/scripts"
  INIT_COMMAND=(bash "$PROTOCOL_SCRIPTS/init-fact-source.sh" "$GROUP" "$CID" "$SELF_NAME" 产品
    --profile "$PROFILE" --watch-dir "$WD")
  # New groups publish online -> requirement links -> fact-source link after the probe.
  if [ "$CREATE_GROUP" = 1 ] || [ -f "$WD/product-publication.json" ]; then
    PLAN_COMMAND=(python3 - "$WD/product-publication.json" "$PROTOCOL_SCRIPTS/init-fact-source.sh" "$SCRIPTS_DIR")
    if [ "${#REQUIREMENT_ARGS[@]}" -gt 0 ]; then PLAN_COMMAND+=("${REQUIREMENT_ARGS[@]}"); fi
    "${PLAN_COMMAND[@]}" <<'PY'
import json, pathlib, sys
sys.path.insert(0, sys.argv[3])
from watch_common import atomic_json
path = pathlib.Path(sys.argv[1])
data = json.loads(path.read_text()) if path.exists() else {'requirement_urls': []}
data['init_script'] = sys.argv[2]
data['requirement_urls'] = list(dict.fromkeys(data['requirement_urls'] + sys.argv[5::2]))
atomic_json(str(path), data)
PY
    INIT_COMMAND+=(--prepare-only)
  fi
  # macOS Bash 3.2 treats an empty array expansion as unset under nounset.
  if [ "${#REQUIREMENT_ARGS[@]}" -gt 0 ]; then INIT_COMMAND+=("${REQUIREMENT_ARGS[@]}"); fi
  "${INIT_COMMAND[@]}" >"$WD/fact-source.json.tmp" \
    || { cat "$WD/fact-source.json.tmp" >&2; die "product fact-source setup incomplete; recover the same journal before restarting"; }
  mv "$WD/fact-source.json.tmp" "$WD/fact-source.json"
fi

# 8. launchd instance (reuse if loaded). Daemon scripts are copied out of the repo:
# launchd agents have no TCC access to ~/Desktop or ~/Documents.
FRESH=0
if ! launchd_loaded "$LABEL"; then
  FRESH=1
  DWS_BIN_DIR="$(dirname "$(command -v dws)")"
  mkdir -p "$LAUNCH_AGENTS"
  cat >"$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/bin/bash</string><string>$BIN/watch.sh</string><string>$WATCH_ID</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$DWS_BIN_DIR:/usr/local/bin:/usr/bin:/bin</string>
    <key>HOME</key><string>$HOME</string>
    <key>DINGTALK_WATCH_ROOT</key><string>$WATCH_ROOT</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>$WD/watch.log</string>
  <key>StandardErrorPath</key><string>$WD/watch.log</string>
</dict></plist>
EOF
  launchctl bootstrap "gui/$(id -u)" "$PLIST" || die "launchctl bootstrap failed"
fi

# 9. wait for [event] ready, then announce presence (fresh instance only; re-start just refreshes caches)
for _ in $(seq 1 60); do
  [ -f "$WD/ready" ] && break
  sleep 1
done
[ -f "$WD/ready" ] || die "listener not ready after 60s; see $WD/watch.log"
bash "$SCRIPTS_DIR/route.sh" set "$WATCH_ID" "$SESSION" >/dev/null
if [ "$RUNTIME" = codex ] && [ "$MANUAL_DISPATCH" = 0 ]; then
  # The current turn must finish before it can receive its own probe.
  bash "$SCRIPTS_DIR/codex-bridge.sh" start "$WATCH_ID" --async-probe --thread "$CODEX_THREAD"
else
  [ "$FRESH" = "1" ] && announce "$WD" "已上线"
  if [ -f "$WD/product-publication.json" ]; then
    python3 "$SCRIPTS_DIR/publish-product-startup.py" --watch-dir "$WD"
  fi
  python3 "$SCRIPTS_DIR/queue-readiness.py" "$WD" >/dev/null
fi

python3 - "$WD/target.json" "$WD" "$MANUAL_DISPATCH" <<'PY'
import json, os, sys
t = json.load(open(sys.argv[1])); t["dir"] = sys.argv[2]; t["status"] = "ready"
if sys.argv[3] == '1' or t.get('runtime') != 'codex':
    t['status'] = 'ready_pending_consumer'
history_path = os.path.join(sys.argv[2], "history-sync.json")
if t.get('role') == 'product' and os.path.exists(os.path.join(sys.argv[2], 'fact-source.json')):
    t['fact_source'] = json.load(open(os.path.join(sys.argv[2], 'fact-source.json')))
if t.get('runtime') == 'codex' and sys.argv[3] == '0':
    bridge = os.path.join(sys.argv[2], 'codex-bridge', 'state.json')
    t['probe_verified'] = os.path.exists(bridge) and json.load(open(bridge)).get('probe_verified', False)
    if not t['probe_verified']: t['status'] = 'ready_pending_probe'
if os.path.exists(history_path):
    with open(history_path, encoding="utf-8") as source:
        t["history_sync"] = json.load(source)
    if t["history_sync"].get("last_error") and t["status"] == "ready":
        t["status"] = "ready_with_history_error"
print(json.dumps(t, ensure_ascii=False, indent=2))
PY

python3 - "$WATCH_ROOT" "$SCRIPTS_DIR" "$WATCH_ID" "$RUNTIME" "$MANUAL_DISPATCH" <<'PY'
import os, shlex, sys
root, scripts, watch_id, runtime, manual = sys.argv[1:]
if runtime == 'codex' and manual == '0':
    print('\nCodex 桥接已启动；probe_verified 才表示验证通过。结束本轮，让后台投递探针/真实事件；产品在当前监听聊天执行，研发按结果事件回收。不要运行 wait-event 或 lease。')
    sys.exit(0)
def command(script, *args):
    return shlex.join(["env", "DINGTALK_WATCH_ROOT=" + root, "bash", os.path.join(scripts, script), *args])
print("\n尚未验证消费者；租约在线不等于监听就绪。先常驻租约，再挂等待；status 的 consumer.state=ready 才完成接管。")
print("  后台任务：" + command("lease.sh", "--hold", watch_id))
print("  循环：    " + command("wait-event.sh", watch_id, "--timeout", "0"))
PY
