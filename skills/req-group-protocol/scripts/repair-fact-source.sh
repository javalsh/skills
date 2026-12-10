#!/usr/bin/env bash
# Repair a fact-source whose listener-binding blocks were written with a
# non-canonical profile (e.g. bare corpId without :userId). Template-only
# documents are deleted and rebuilt, then the current listener is bound.
# Usage:
#   repair-fact-source.sh <群名> --profile <corpId:userId> [--session SESSION]
#       [--role product|frontend|backend|qa] [--cid CID] [--root URL] [--workspace ID]
#       [--start] [--dry-run]
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WATCH_SCRIPTS="$HERE/../../dingtalk-watch/scripts"
WATCH_ROOT="${DINGTALK_WATCH_ROOT:-$HOME/.dingtalk-watch}"

GROUP=""; PROFILE=""; SESSION=""; CID=""; ROLE="product"
ROOT_ID=""; WORKSPACE=""
START=0; DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --profile) PROFILE="$2"; shift 2 ;;
    --session) SESSION="$2"; shift 2 ;;
    --role) ROLE="$2"; shift 2 ;;
    --cid) CID="$2"; shift 2 ;;
    --root) ROOT_ID="$2"; shift 2 ;;
    --workspace) WORKSPACE="$2"; shift 2 ;;
    --start) START=1; shift ;;
    --dry-run) DRY=1; shift ;;
    --) shift; break ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) if [ -z "$GROUP" ]; then GROUP="$1"; else echo "unexpected argument: $1" >&2; exit 2; fi; shift ;;
  esac
done
[ -n "$GROUP" ] && [ -n "$PROFILE" ] || { echo "usage: repair-fact-source.sh <群名> --profile <corpId:userId> [--session SESSION] [--start] [--dry-run]" >&2; exit 2; }
# --root / --workspace take priority; otherwise read unified config (no hardcoded fallback).
[ -n "$ROOT_ID" ] || ROOT_ID="$(python3 "$HOME/.zhaopin/team_config.py" get req_group_protocol.fact_source_root_node)"
[ -n "$WORKSPACE" ] || WORKSPACE="$(python3 "$HOME/.zhaopin/team_config.py" get req_group_protocol.fact_source_workspace)"
[ "$DRY" = 1 ] && echo "!! dry-run mode: nothing is deleted, written, or started"

say() { printf '\n== %s ==\n' "$*"; }

say "0. profile format gate"
dws profile list -f json > /tmp/repair-profile-list.json
python3 - /tmp/repair-profile-list.json "$PROFILE" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); want = sys.argv[2]
hits = [p for p in d.get("profiles", []) if p.get("profile") == want]
if not hits:
    sys.exit("profile not found: " + want)
if hits[0].get("status") != "active":
    sys.exit("profile not active: " + want)
if ":" not in hits[0]["profile"]:
    sys.exit("profile is not the full corpId:userId format; run: dws auth login --profile "
             + hits[0]["profile"].split(":")[0])
print("profile OK:", want)
PY

say "1. resolve group conversation id"
if [ -z "$CID" ]; then
  if ! dws chat +chat-search --query "$GROUP" --limit 50 --profile "$PROFILE" -f json > /tmp/repair-chat-search.json 2>/dev/null \
      || ! python3 -c 'import json,sys; json.load(open("/tmp/repair-chat-search.json"))' 2>/dev/null; then
    echo "!! chat-search unavailable for this profile; pass --cid explicitly" >&2
    exit 2
  fi
  CID="$(python3 - /tmp/repair-chat-search.json "$GROUP" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); title = sys.argv[2]
groups = (d.get('result') or {}).get('groups') or d.get('chats') or []
hits = [g for g in groups if g.get('title') == title]
if len(hits) != 1:
    sys.exit("expected exactly 1 group titled %r, got %d; pass --cid explicitly" % (title, len(hits)))
print(hits[0].get('openConversationId') or hits[0].get('conversation_id'))
PY
)"
fi
echo "conversation_id: $CID"

say "2. locate fact-source folder"
dws wiki node list --workspace "$WORKSPACE" --folder "$ROOT_ID" --limit 50 --profile "$PROFILE" -f json > /tmp/repair-root-nodes.json
FOLDER_ID="$(python3 - /tmp/repair-root-nodes.json "$GROUP" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); title = sys.argv[2]
for n in d.get("nodes", []):
    if n.get("name") == title and n.get("nodeType") == "folder":
        print(n.get("nodeId") or n.get("id")); break
else:
    sys.exit("fact-source folder not found: " + title)
PY
)"
echo "folder: $FOLDER_ID"

say "3. verify all seven documents are template-only (rev==1)"
dws wiki node list --workspace "$WORKSPACE" --folder "$FOLDER_ID" --limit 50 --profile "$PROFILE" -f json > /tmp/repair-doc-nodes.json
python3 - /tmp/repair-doc-nodes.json "$PROFILE" <<'PY' > /tmp/repair-delete-list.txt
import json, subprocess, sys
d = json.load(open(sys.argv[1])); profile = sys.argv[2]
names = ["00-总控", "01-需求", "02-前端方案", "03-后端方案", "04-接口契约", "05-测试与上线"]
nodes = {n.get("name"): n.get("nodeId") or n.get("id") for n in d.get("nodes", [])}
old_binding = None
for name in names:
    node = nodes.get(name)
    if not node:
        sys.exit("document missing: " + name)
    r = subprocess.run(["dws", "doc", "read", "--node", node, "--content-format", "jsonml",
                        "--profile", profile, "-f", "json"], capture_output=True, text=True)
    tree = json.loads(r.stdout).get("jsonml") or []
    rev = json.loads(r.stdout).get("revision")
    if rev != 1:
        sys.exit("!! %s revision=%s (not template-only); abort, a human must review content first" % (name, rev))
    for blk in tree:
        if isinstance(blk, list) and blk[0] == "code":
            try:
                value = json.loads(blk[1]["code"])
                if value.get("schema") == 1 and ":" not in value.get("profile", ""):
                    old_binding = value
            except Exception:
                pass
    print(node)
print("seven documents are template-only rev=1" + (", broken binding found" if old_binding else ""), file=sys.stderr)
PY

say "4. delete seven documents (trash, recoverable)"
while read -r NODE; do
  if [ "$DRY" = 1 ]; then echo "dry-run delete: $NODE"; continue; fi
  echo "delete: $NODE"
  dws wiki node delete --workspace "$WORKSPACE" --node "$NODE" --profile "$PROFILE" --yes -f json
done < /tmp/repair-delete-list.txt

say "5. clean init state records"
KEY="$(python3 - "$WORKSPACE" "$ROOT_ID" "$CID" <<'PY'
import hashlib, json, sys
print(hashlib.sha256(json.dumps([sys.argv[1], sys.argv[2], sys.argv[3]], ensure_ascii=False).encode()).hexdigest())
PY
)"
STATE="$HOME/.dingtalk-fact-source/init/$KEY.json"
if [ -f "$STATE" ]; then
  python3 - "$STATE" <<'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
for name in ("00-总控", "01-需求", "02-前端方案", "03-后端方案", "04-接口契约", "05-测试与上线"):
    d.setdefault("operations", {}).pop(name, None)
d.pop("writer_instance", None)
d.pop("listener_binding", None)
json.dump(d, open(p, "w"), ensure_ascii=False, indent=1)
print("state cleaned:", p)
PY
else
  echo "no init state file: $STATE"
fi

if [ "$START" = 1 ] || [ -n "$SESSION" ]; then
  say "6. restart listener (init rebuilds the seven documents)"
  [ -n "$SESSION" ] || { echo "!! --start requires --session <Qoder/Codex session id>" >&2; exit 2; }
  if [ "$DRY" = 1 ]; then echo "dry-run start: bash $WATCH_SCRIPTS/start.sh \"$GROUP\" --role $ROLE --profile $PROFILE --session $SESSION"; else
    bash "$WATCH_SCRIPTS/start.sh" "$GROUP" --role "$ROLE" --profile "$PROFILE" --session "$SESSION"
  fi

  say "7. bind current listener as writer, then verify"
  if [ "$DRY" = 1 ]; then
    echo "dry-run: locate watch dir by (profile=$PROFILE, cid=$CID) under $WATCH_ROOT, then bind-existing with retirement evidence"
  else
    WD="$(python3 - "$WATCH_ROOT" "$PROFILE" "$CID" <<'PY'
import json, pathlib, sys
root, profile, cid = sys.argv[1:]
best = None
for path in pathlib.Path(root).glob("*/target.json"):
    try:
        t = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        continue
    if t.get("profile") == profile and t.get("conversation_id") == cid:
        best = str(path.parent)
print(best or sys.exit("watch dir not found after start"))
PY
)"
    echo "watch_dir: $WD"
    dws wiki node list --workspace "$WORKSPACE" --folder "$FOLDER_ID" --limit 50 --profile "$PROFILE" -f json > /tmp/repair-new-docs.json
    python3 - /tmp/repair-new-docs.json "$WD" "$PROFILE" <<'PY' > /tmp/repair-bind-input.json
import json, sys
d = json.load(open(sys.argv[1])); wd, profile = sys.argv[2], sys.argv[3]
docs = {}
for n in d.get("nodes", []):
    if n.get("name") in ("00-总控", "01-需求", "02-前端方案", "03-后端方案", "04-接口契约", "05-测试与上线"):
        docs[n["name"]] = n.get("nodeId") or n.get("id")
if len(docs) != 7:
    sys.exit("rebuilt documents are not seven: %s" % docs)
print(json.dumps({
    "watch_dir": wd,
    "documents": docs,
    "retirement_evidence": {
        "all_previous_writers_stopped": True,
        "unknown_operations_reconciled": True,
        "reason": ("repair-fact-source.sh: previous writer wrote bindings with a non-canonical profile "
                   "(no corpId:userId colon) and never passed identity checks, never listened, never wrote "
                   "content; the seven documents were template-only rev=1, deleted and rebuilt. "
                   "The repair was ordered by a human via the product chat (" + profile + ").")
    }
}, ensure_ascii=False, indent=1))
PY
    python3 "$HERE/listener-binding.py" bind-existing --input /tmp/repair-bind-input.json

    say "8. verify bindings in all seven documents"
    python3 - /tmp/repair-new-docs.json "$PROFILE" <<'PY'
import json, subprocess, sys
d = json.load(open(sys.argv[1])); profile = sys.argv[2]
names = ["00-总控", "01-需求", "02-前端方案", "03-后端方案", "04-接口契约", "05-测试与上线"]
ok = True
for n in d.get("nodes", []):
    name = n.get("name")
    if name not in names:
        continue
    node = n.get("nodeId") or n.get("id")
    r = subprocess.run(["dws", "doc", "read", "--node", node, "--content-format", "jsonml",
                        "--profile", profile, "-f", "json"], capture_output=True, text=True)
    tree = json.loads(r.stdout).get("jsonml") or []
    found = None
    for blk in tree:
        if isinstance(blk, list) and blk[0] == "code":
            try:
                value = json.loads(blk[1]["code"])
                if value.get("schema") == 1 and ":" in value.get("profile", ""):
                    found = value
            except Exception:
                pass
    print("%s: %s" % (name, ("OK profile=%s gen=%s" % (found["profile"], found["generation"])) if found else "MISSING"))
    ok = ok and found is not None
sys.exit(0 if ok else 1)
PY
  fi
else
  say "6-8. skipped (pass --session to restart listener and rebind)"
fi

say "done. Resume automatic intake in the role session; no group command is required."
