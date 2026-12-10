#!/usr/bin/env bash
# Read/write the 事实源 directory. A requirement directory contains six fixed docs.
# Usage:
#   fact-source.sh list <dir-url> [--profile P]
#   fact-source.sh read <dir-or-doc-url> [--profile P]
#   fact-source.sh section <dir-or-doc-url> "<二级标题>" [--profile P]
#   section/read are rendered Markdown for reading; use snapshot JSONML blocks for lossless writes.
#   fact-source.sh snapshot <dir-or-doc-url> "<二级标题>" --profile P [--table-uuid U --key K [--key-column N]]
#   fact-source.sh write-section <dir-or-doc-url> "<二级标题>" (--content-file F | --content TEXT | --content -) [--append] [--profile P]
#   fact-source.sh upsert-row <dir-or-doc-url> "<二级标题>" --table-uuid U --key K --cells '["a","b"]' [--key-column N] [--expected-hash H] [--profile P]
#   upsert-row 新增行 --expected-hash 传 null；更新已有行传 snapshot --table-uuid/--key 返回的 row_hash。
set -uo pipefail

CMD="${1:-}"; DOC="${2:-}"
[ -n "$CMD" ] && [ -n "$DOC" ] || { sed -n '2,11p' "$0"; exit 2; }
shift 2

TITLE=""; CONTENT_FILE=""; CONTENT=""; APPEND=0; PROFILE=""; EXPECTED_HASH=""; OPERATION_ID=""
TABLE_UUID=""; KEY=""; KEY_COLUMN="0"; CELLS=""; CELLS_FILE=""
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
case "$CMD" in
  section|write-section|snapshot|upsert-row) TITLE="${1:?missing <二级标题>}"; shift ;;
  list|read) ;;
  *) echo "ERROR: unknown command $CMD" >&2; exit 2 ;;
esac
while [ $# -gt 0 ]; do
  case "$1" in
    --content-file) CONTENT_FILE="$2"; shift 2 ;;
    --content) CONTENT="$2"; shift 2 ;;
    --append) APPEND=1; shift ;;
    --profile) PROFILE="$2"; shift 2 ;;
    --expected-hash) EXPECTED_HASH="$2"; shift 2 ;;
    --operation-id) OPERATION_ID="$2"; shift 2 ;;
    --table-uuid) TABLE_UUID="$2"; shift 2 ;;
    --key) KEY="$2"; shift 2 ;;
    --key-column) KEY_COLUMN="$2"; shift 2 ;;
    --cells) CELLS="$2"; shift 2 ;;
    --cells-file) CELLS_FILE="$2"; shift 2 ;;
    *) echo "ERROR: unknown arg $1" >&2; exit 2 ;;
  esac
done
command -v dws >/dev/null 2>&1 || { echo "ERROR: missing command: dws" >&2; exit 1; }

dws_prof() { if [ -n "$PROFILE" ]; then dws "$@" --profile "$PROFILE"; else dws "$@"; fi; }

doc_info_raw() { dws_prof doc info --node "$1" -f json 2>/dev/null; }
is_folder() {
  doc_info_raw "$1" | python3 -c 'import sys, json
try:
    print("1" if json.load(sys.stdin).get("nodeType") == "folder" else "0")
except Exception:
    print("0")' 2>/dev/null | grep -q 1
}
folder_workspace() {
  doc_info_raw "$1" | python3 -c 'import sys, json
try:
    print(json.load(sys.stdin).get("workspaceId") or "")
except Exception:
    print("")' 2>/dev/null
}
list_folder_raw() {
  local ws; ws="$(folder_workspace "$1")"
  [ -n "$ws" ] || return 1
  python3 - "$ws" "$1" "$PROFILE" <<'PYNODES'
import json, subprocess, sys
workspace, folder, profile = sys.argv[1:]
rows, cursor, seen = [], None, set()
for _ in range(100):
    command = ["dws", "wiki", "node", "list", "--workspace", workspace, "--folder", folder, "--limit", "50", "--format", "json"]
    if profile: command += ["--profile", profile]
    if cursor: command += ["--cursor", cursor]
    r = subprocess.run(command, capture_output=True, text=True, timeout=90)
    try: data = json.loads(r.stdout)
    except ValueError: raise SystemExit("ERROR: invalid node-list response")
    if r.returncode or data.get("error") or data.get("success") is False or not isinstance(data.get("nodes"), list):
        raise SystemExit("ERROR: node-list failed; cannot choose/create a document")
    rows.extend(data["nodes"])
    if data.get("hasMore") is False:
        print(json.dumps({"nodes": rows, "hasMore": False}, ensure_ascii=False)); break
    if data.get("hasMore") is not True:
        raise SystemExit("ERROR: node-list completeness is unproven")
    cursor = data.get("pageToken") or data.get("nextToken")
    if not cursor or cursor in seen: raise SystemExit("ERROR: node-list pagination stalled")
    seen.add(cursor)
else:
    raise SystemExit("ERROR: node-list page limit reached")
PYNODES
}
resolve_doc_url() {
  list_folder_raw "$1" | python3 -c '
import sys, json
try:
    data = json.load(sys.stdin)
    matches = [n for n in data["nodes"] if n.get("nodeType") == "file" and n.get("name") == sys.argv[1]]
    if len(matches) != 1: raise ValueError("expected one matching document, found " + str(len(matches)))
    n = matches[0]
    print(n.get("docUrl") or ("https://alidocs.dingtalk.com/i/nodes/" + n["nodeId"]))
except (ValueError, KeyError, TypeError) as exc:
    print("ERROR: cannot uniquely resolve document: " + str(exc), file=sys.stderr); sys.exit(1)
' "$2"
}
section_doc_name() {
  case "$1" in
    状态|参与者|待真人解决项|变更记录) echo "00-总控" ;;
    需求文档|细节决策索引) echo "01-需求" ;;
    前端方案) echo "02-前端方案" ;;
    后端方案) echo "03-后端方案" ;;
    接口契约) echo "04-接口契约" ;;
    测试范围|上线清单) echo "05-测试与上线" ;;
    缺陷记录) echo "06-缺陷记录" ;;
    *) echo "" ;;
  esac
}

read_md() {
  dws_prof doc read --node "$1" -f json 2>/dev/null | python3 -c 'import sys,json
try:
    markdown = json.load(sys.stdin)["markdown"]
    if not isinstance(markdown, str): raise ValueError("markdown must be a string")
except (ValueError, KeyError, TypeError) as exc:
    print("ERROR: invalid document read: " + str(exc), file=sys.stderr); sys.exit(1)
print(markdown, end="")'
}
extract_section() {  # $1=markdown file, $2=title ; prints body (without heading) ; exit 3 if missing
  python3 - "$1" "$2" <<'PY'
import re, sys
md = open(sys.argv[1], encoding="utf-8").read(); title = sys.argv[2].strip()
lines = md.split("\n"); start = None
for i, l in enumerate(lines):
    m = re.match(r"^##\s+(.*?)\s*$", l)
    if m and m.group(1).strip() == title: start = i; break
if start is None: print(f"ERROR: section '{title}' not found", file=sys.stderr); sys.exit(3)
end = len(lines)
for j in range(start + 1, len(lines)):
    if re.match(r"^##\s+", lines[j]): end = j; break
print("\n".join(lines[start + 1:end]).strip("\n"))
PY
}

IS_DIR=0; is_folder "$DOC" && IS_DIR=1
if [ "$CMD" = "list" ] && [ "$IS_DIR" = 0 ]; then
  echo "ERROR: list expects a fact-source directory URL" >&2; exit 2
fi
TARGET="$DOC"; DOC_NAME=""
if [ "$IS_DIR" = 1 ]; then
  if [ "$CMD" = "read" ] || [ "$CMD" = "list" ]; then
    TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
    list_folder_raw "$DOC" >"$TMP" || { echo "ERROR: cannot list fact-source directory (check url / permission)" >&2; exit 1; }
    python3 - "$TMP" "$DOC" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8")); dir_url = sys.argv[2]
print("事实源目录：" + dir_url)
print()
print("| 文档 | 链接 |")
print("|---|---|")
order = ["00-总控", "01-需求", "02-前端方案", "03-后端方案", "04-接口契约", "05-测试与上线", "06-缺陷记录"]
nodes = [n for n in d.get("nodes") or [] if n.get("nodeType") == "file"]
nodes.sort(key=lambda n: order.index(n.get("name")) if n.get("name") in order else len(order))
for n in nodes:
    url = n.get("docUrl") or ("https://alidocs.dingtalk.com/i/nodes/" + (n.get("nodeId") or ""))
    print("| %s | %s |" % (n.get("name") or "", url))
PY
    exit 0
  fi
  DOC_NAME="$(section_doc_name "$TITLE")"
  [ -n "$DOC_NAME" ] || { echo "ERROR: section '$TITLE' is not in the seven-doc fact source; pass a doc URL for custom sections" >&2; exit 2; }
  TARGET="$(resolve_doc_url "$DOC" "$DOC_NAME")"
  [ -n "$TARGET" ] || { echo "ERROR: doc '$DOC_NAME' missing in $DOC; run init-fact-source.sh" >&2; exit 3; }
fi

case "$CMD" in
  read) read_md "$TARGET" || exit 1; echo ;;
  section)
    echo '阅读视图（Markdown 转义）；精确写回请使用 snapshot 的 JSONML blocks 和 section_hash。' >&2
    TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
    read_md "$TARGET" >"$TMP" || { echo "ERROR: cannot read document (check url / permission)" >&2; exit 1; }
    [ -s "$TMP" ] || { echo "ERROR: empty read (check url / permission)" >&2; exit 1; }
    extract_section "$TMP" "$TITLE" ;;
  snapshot)
    python3 "$SCRIPT_DIR/fact_writer.py" snapshot "$TARGET" "$TITLE" --profile "$PROFILE" \
      ${TABLE_UUID:+--table-uuid "$TABLE_UUID"} ${KEY:+--key "$KEY"} --key-column "$KEY_COLUMN" ;;
  upsert-row)
    [ -n "$PROFILE" ] || { echo "ERROR: pass full --profile corpId:userId" >&2; exit 2; }
    [ -n "$TABLE_UUID" ] || { echo "ERROR: upsert-row requires --table-uuid (from snapshot --table-uuid/--key)" >&2; exit 2; }
    [ -n "$KEY" ] || { echo "ERROR: upsert-row requires --key <stable row key>" >&2; exit 2; }
    if [ -n "$CELLS_FILE" ]; then CELLS="$(cat "$CELLS_FILE")" || exit 1
    elif [ "$CELLS" = "-" ]; then CELLS="$(cat)" || exit 1
    fi
    [ -n "$CELLS" ] || { echo "ERROR: upsert-row requires --cells '[\"a\",\"b\"]' (or --cells-file F)" >&2; exit 2; }
    TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
    export TITLE TABLE_UUID KEY KEY_COLUMN CELLS EXPECTED_HASH OPERATION_ID TARGET PROFILE
    python3 - "$TMP" <<'PYOP'
import json, os, sys, uuid
cells = json.loads(os.environ["CELLS"])
if not isinstance(cells, list) or not all(isinstance(c, str) for c in cells):
    raise SystemExit("ERROR: --cells must be a JSON array of strings")
key_column = int(os.environ["KEY_COLUMN"])
if key_column < 0:
    raise SystemExit("ERROR: --key-column must be a nonnegative integer")
raw_hash = (os.environ.get("EXPECTED_HASH") or "").strip()
expected_hash = None if raw_hash.lower() == "null" else (raw_hash or None)
change = {"kind": "upsert-row", "section": os.environ["TITLE"],
          "table_uuid": os.environ["TABLE_UUID"], "key": os.environ["KEY"],
          "key_column": key_column, "expected_hash": expected_hash,
          "cells": cells}
op = {"operation_id": os.environ["OPERATION_ID"] or str(uuid.uuid4()),
      "target": os.environ["TARGET"], "profile": os.environ["PROFILE"], "changes": [change]}
open(sys.argv[1], "w").write(json.dumps(op, ensure_ascii=False))
print("operation_id=" + op["operation_id"], file=sys.stderr)
PYOP
    python3 "$SCRIPT_DIR/fact_writer.py" submit --operation-file "$TMP" ;;
  write-section)
    [ -n "$PROFILE" ] || { echo "ERROR: pass full --profile corpId:userId" >&2; exit 2; }
    [ "$TITLE" != "状态" ] || { echo "ERROR: stage changes require shared-stage.py atomic remote transaction" >&2; exit 2; }
    if [ "$APPEND" = 0 ] && [ -z "$EXPECTED_HASH" ]; then
      echo "ERROR: replacement requires --expected-hash from fact-source.sh snapshot; merge against that snapshot" >&2; exit 2
    fi
    if [ -n "$CONTENT_FILE" ]; then NEW="$(cat "$CONTENT_FILE")" || exit 1
    elif [ "$CONTENT" = "-" ]; then NEW="$(cat)" || exit 1
    elif [ -n "$CONTENT" ]; then NEW="$CONTENT"
    else echo "ERROR: need --content-file, --content TEXT or --content -" >&2; exit 2; fi
    TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
    export NEW TITLE APPEND EXPECTED_HASH OPERATION_ID TARGET PROFILE
    python3 - "$TMP" <<'PYOP'
import json, os, sys, uuid
change = {"kind": "append-section" if os.environ["APPEND"] == "1" else "replace-section",
          "section": os.environ["TITLE"], "markdown": os.environ["NEW"]}
if change["kind"] == "replace-section": change["expected_hash"] = os.environ["EXPECTED_HASH"]
op = {"operation_id": os.environ["OPERATION_ID"] or str(uuid.uuid4()),
      "target": os.environ["TARGET"], "profile": os.environ["PROFILE"], "changes": [change]}
open(sys.argv[1], "w").write(json.dumps(op, ensure_ascii=False))
print("operation_id=" + op["operation_id"], file=sys.stderr)
PYOP
    python3 "$SCRIPT_DIR/fact_writer.py" submit --operation-file "$TMP" ;;
esac
