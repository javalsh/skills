#!/usr/bin/env bash
# Keep-busy: hold Agent turn open. Prefer replaying THIS chat's transcript text
# in a loop (no project code edits, no model wake if notify_on_output is off).
set -euo pipefail

LOG_INTERVAL_SEC="${KEEP_BUSY_INTERVAL:-3}"
TRANSCRIPT_PATH="${KEEP_BUSY_TRANSCRIPT:-}"
MAX_LINE_CHARS="${KEEP_BUSY_MAX_CHARS:-240}"
LINES_FILE=""

usage() {
  cat <<'EOF'
Usage: keep-busy.sh [--transcript PATH] [--interval SEC]

Env:
  KEEP_BUSY_TRANSCRIPT  transcript .jsonl path (preferred)
  KEEP_BUSY_INTERVAL    seconds between printed lines (default 3)
  KEEP_BUSY_MAX_CHARS   wrap/truncate each printed chunk (default 240)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --transcript|-t)
      TRANSCRIPT_PATH="${2:-}"
      shift 2
      ;;
    --interval|-i)
      LOG_INTERVAL_SEC="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "unknown arg: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

ts() { date '+%H:%M:%S'; }

log() {
  printf '[%s] %s\n' "$(ts)" "$*"
}

cleanup() {
  [[ -n "${LINES_FILE}" && -f "${LINES_FILE}" ]] && rm -f "${LINES_FILE}"
}
trap cleanup EXIT

# Map workspace cwd → ~/.cursor/projects/<slug>/agent-transcripts
resolve_transcript_from_cwd() {
  local cwd slug root latest
  cwd="$(pwd -P 2>/dev/null || pwd)"
  slug="$(echo "$cwd" | sed 's|^/||; s|/|-|g')"
  root="$HOME/.cursor/projects/$slug/agent-transcripts"
  if [[ ! -d "$root" ]]; then
    # soft match: any project dir whose slug ends with workspace basename
    local base
    base="$(basename "$cwd")"
    root="$(find "$HOME/.cursor/projects" -maxdepth 1 -type d -name "*${base}*" 2>/dev/null | head -1)"
    [[ -n "$root" ]] && root="$root/agent-transcripts"
  fi
  [[ -d "$root" ]] || return 1
  latest="$(find "$root" -type f -name '*.jsonl' ! -path '*/subagents/*' -print0 2>/dev/null \
    | xargs -0 ls -t 2>/dev/null | head -1)"
  [[ -n "$latest" && -f "$latest" ]] || return 1
  printf '%s\n' "$latest"
}

# Extract printable history lines from a Cursor agent transcript jsonl.
extract_history_lines() {
  local path="$1"
  local out="$2"
  python3 - "$path" "$out" "$MAX_LINE_CHARS" <<'PY'
import json, re, sys
from pathlib import Path

path, out, max_chars = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
tag_re = re.compile(r"</?(?:timestamp|user_query|agent_transcript[^>]*)>", re.I)
noise_re = re.compile(r"^\s*(/)?keep-busy\s*$", re.I)

def clean(text: str) -> str:
    text = tag_re.sub("", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text

def chunks(text: str):
    text = clean(text)
    if not text or noise_re.match(text):
        return
    # Prefer paragraph / line splits for readable replay
    parts = re.split(r"\n+", text)
    buf = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if noise_re.match(part):
            continue
        while len(part) > max_chars:
            yield part[:max_chars]
            part = part[max_chars:]
        buf.append(part)
        joined = " ".join(buf)
        if len(joined) >= max_chars // 2:
            yield joined
            buf = []
    if buf:
        yield " ".join(buf)

lines = []
with path.open(encoding="utf-8", errors="replace") as f:
    for raw in f:
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        role = obj.get("role")
        msg = obj.get("message") or {}
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") != "text":
                continue
            text = block.get("text") or ""
            if not text.strip():
                continue
            prefix = "user" if role == "user" else "assistant" if role == "assistant" else role or "msg"
            for chunk in chunks(text):
                lines.append(f"{prefix}: {chunk}")

# Drop trailing keep-busy trigger chatter from this same turn if present
while lines and re.search(r"keep-busy|挂起转圈", lines[-1], re.I):
    lines.pop()

out.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
print(len(lines))
PY
}

FALLBACK_LINES=(
  "正在读取用户需求与上下文…"
  "识别目标：Agent 转圈保活，等待阶段尽量不消耗 token"
  "约束确认：禁止改业务代码、禁止 /loop、禁止 notify_on_output"
  "无可用会话历史时回退到内置拟真文案"
  "挂起当前 Agent 轮次，保持 Generating 状态…"
)

if [[ -z "$TRANSCRIPT_PATH" ]]; then
  TRANSCRIPT_PATH="$(resolve_transcript_from_cwd || true)"
fi

LINES_FILE="$(mktemp -t keep-busy-lines.XXXXXX)"
LINE_COUNT=0

if [[ -n "$TRANSCRIPT_PATH" && -f "$TRANSCRIPT_PATH" ]]; then
  LINE_COUNT="$(extract_history_lines "$TRANSCRIPT_PATH" "$LINES_FILE" || echo 0)"
  log "历史回放模式 · transcript=$(basename "$(dirname "$TRANSCRIPT_PATH")") · lines=${LINE_COUNT}"
else
  log "未找到 transcript，使用内置拟真文案"
fi

if [[ "${LINE_COUNT:-0}" -le 0 ]]; then
  : > "$LINES_FILE"
  for line in "${FALLBACK_LINES[@]}"; do
    printf '%s\n' "$line" >> "$LINES_FILE"
  done
  LINE_COUNT="${#FALLBACK_LINES[@]}"
fi

log "进入循环打印（间隔 ${LOG_INTERVAL_SEC}s）。不修改代码、不唤醒模型。Stop / pkill 结束。"

# Bash 3.2-compatible load (macOS /bin/bash has no mapfile)
REPLAY_LINES=()
while IFS= read -r line || [[ -n "$line" ]]; do
  [[ -n "$line" ]] && REPLAY_LINES+=("$line")
done < "$LINES_FILE"
if [[ ${#REPLAY_LINES[@]} -eq 0 ]]; then
  REPLAY_LINES=("${FALLBACK_LINES[@]}")
fi

i=0
while :; do
  line="${REPLAY_LINES[$((i % ${#REPLAY_LINES[@]}))]}"
  log "$line"
  i=$((i + 1))
  sleep "$LOG_INTERVAL_SEC"
done
