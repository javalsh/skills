#!/usr/bin/env bash
set -euo pipefail

SCRIPT_NAME="$(basename "$0")"
REPO_PATH="."

# ── Helpers ──────────────────────────────────────────────────────────

die()  { echo "ERROR: $*" >&2; exit 1; }
info() { echo "  $*"; }

# 统一配置读取（~/.zhaopin/team-config.yaml，缺失即报错，无硬编码回退）
team_cfg() { python3 "$HOME/.zhaopin/team_config.py" get "$@"; }

usage() {
  cat <<EOF
Usage: $SCRIPT_NAME <action> [options]

Actions:
  init <source-branch> [--repo-path <path>] [--clone-url <url>]
      Prepare the doc branch for wiki generation.
      - Validates source-branch against repo_wiki_sync.branch_map in team config
      - Clones the repository first when --clone-url is given and the
        repo directory does not exist yet
      - Creates or checks out the corresponding doc branch, merging the
        latest source-branch code into it (an existing doc branch only
        accumulates wiki commits and would otherwise generate wiki from
        stale code)
      - Outputs JSON: source_branch, doc_branch, repo_path

  generate-wiki <source-branch> [--repo-path <path>] [--language <lang>]
                [--output-format <human|json>] [--hang-timeout <sec>] [--regenerate]
      Generate wiki using Qoder CLI.
      - Default: incremental update (reuses existing wiki data)
      - Cleans SDK environment variables to avoid conflicts
      - Checks Qoder CLI is installed
      - Runs 'qoder wiki' in background and polls progress
      - Prints each new progress line once; warns when progress stalls
      - Detects failure markers and hangs (no progress for --hang-timeout)
      - Exits 0 on success, 1 on failure (e.g. not authenticated)

      --regenerate         Force full regeneration from scratch (deletes
                           existing wiki data, skips all reuse paths). Use
                           when repo structure changed drastically or wiki
                           layout is outdated.
      --output-format FMT  'human' (default) or 'json'. JSON gives structured
                           logs (status / error_code) for diagnosing failures.
      --hang-timeout SECS  Kill the wiki process after this long without any
                           new progress output (default: 1200).

  commit-push <doc-branch> <commit-message> [--repo-path <path>]
      Stage the wiki dir (repo_wiki_sync.wiki_dir), commit, and push to doc branch.
      Skips silently when there are no changes.

Options:
  --repo-path <path>   Path to the git repository (default: current dir)
  --language <lang>    Wiki language for generate-wiki
                       (default: repo_wiki_sync.wiki_language from team config)
  -n, --dry-run        Print git commands instead of executing them
  -h, --help           Show this help text
EOF
  exit 1
}

# ── Branch mapping（来自统一配置 repo_wiki_sync.branch_map）───────────

derive_doc_branch() {
  local src="$1"
  local doc
  doc="$(team_cfg repo_wiki_sync.branch_map --json \
    | python3 -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$src")"
  [[ -n "$doc" ]] || die "Unsupported source branch '$src'. Allowed branches are configured in repo_wiki_sync.branch_map (team config)."
  echo "$doc"
}

# ── init subcommand ──────────────────────────────────────────────────

cmd_init() {
  local source_branch=""
  local clone_url=""
  local dry_run=false

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --repo-path) REPO_PATH="$2"; shift 2 ;;
      --clone-url) clone_url="$2"; shift 2 ;;
      -n|--dry-run) dry_run=true; shift ;;
      -*)           die "Unknown option: $1" ;;
      *)
        if [[ -z "$source_branch" ]]; then
          source_branch="$1"; shift
        else
          die "Unexpected argument: $1"
        fi
        ;;
    esac
  done

  [[ -z "$source_branch" ]] && die "Missing <source-branch>. Usage: $SCRIPT_NAME init <source-branch> [--repo-path <path>]"

  local doc_branch
  doc_branch="$(derive_doc_branch "$source_branch")"

  # Ensure repo exists; clone first when --clone-url was provided
  if [[ ! -d "$REPO_PATH/.git" ]]; then
    if [[ -z "$clone_url" ]]; then
      die "REPO_PATH '$REPO_PATH' is not a git repository. Pass --clone-url <url> to clone it, or clone manually first."
    fi
    if $dry_run; then
      echo "  git clone $clone_url $REPO_PATH"
    else
      info "Cloning '$clone_url' into '$REPO_PATH' ..."
      git clone "$clone_url" "$REPO_PATH"
    fi
  fi

  cd "$REPO_PATH"

  # Fetch all remote refs
  if $dry_run; then
    echo "  git fetch --all"
  else
    info "Fetching latest from remote ..."
    git fetch --all --prune 2>/dev/null || git fetch --all
  fi

  # Checkout and update source branch
  if $dry_run; then
    echo "  git checkout $source_branch"
    echo "  git pull origin $source_branch"
  else
    info "Checking out source branch '$source_branch' ..."
    git checkout "$source_branch" 2>/dev/null || git checkout -b "$source_branch" "origin/$source_branch"
    git pull origin "$source_branch"
  fi

  # Handle doc branch
  if $dry_run; then
    echo "  git ls-remote --heads origin $doc_branch"
    echo "  # If doc branch exists remotely or locally:"
    echo "  git checkout $doc_branch && git pull origin $doc_branch"
    echo "  git merge --no-edit origin/$source_branch"
    echo "  # If doc branch does not exist:"
    echo "  git checkout -b $doc_branch origin/$source_branch && git push -u origin $doc_branch"
  else
    local has_remote has_local
    has_remote=$(git ls-remote --heads origin "$doc_branch" 2>/dev/null | grep -c "$doc_branch" || true)
    has_local=$(git branch --list "$doc_branch" | grep -c "$doc_branch" || true)

    if [[ "$has_remote" -gt 0 ]] || [[ "$has_local" -gt 0 ]]; then
      if [[ "$has_remote" -gt 0 ]]; then
        info "Switching to existing doc branch '$doc_branch' ..."
        if git branch --list "$doc_branch" | grep -q "$doc_branch"; then
          git checkout "$doc_branch"
        else
          git checkout -b "$doc_branch" "origin/$doc_branch"
        fi
        git pull origin "$doc_branch"
      else
        info "Using local doc branch '$doc_branch' ..."
        git checkout "$doc_branch"
      fi
      # Merge the latest source-branch code into the doc branch: the doc
      # branch only accumulates .qoder/repowiki commits and never tracks
      # source code changes, so without this merge wiki generation would
      # analyze the stale doc-branch snapshot instead of current code.
      info "Merging 'origin/$source_branch' into '$doc_branch' ..."
      if ! git merge --no-edit "origin/$source_branch"; then
        die "Merge of 'origin/$source_branch' into '$doc_branch' failed (conflicts?). Resolve them manually and re-run, or the wiki would be generated from stale code."
      fi
    else
      info "Creating new doc branch '$doc_branch' from 'origin/$source_branch' ..."
      git checkout -b "$doc_branch" "origin/$source_branch"
      git push -u origin "$doc_branch"
    fi
  fi

  # Output result as JSON
  local abs_path
  abs_path="$(cd "$REPO_PATH" && pwd)"
  cat <<EOF

{
  "source_branch": "$source_branch",
  "doc_branch": "$doc_branch",
  "repo_path": "$abs_path"
}
EOF
}

# ── generate-wiki subcommand ─────────────────────────────────────────

# Environment variables inherited from the Qoder IDE that interfere with
# standalone CLI invocations.  Unset them before calling `qoder wiki`.
_SDK_ENV_VARS=(
  QODER_AGENT_SDK_ENTRYPOINT
  QODER_AGENT_SDK_VERSION
  QODERCLI_RUNTIME_PACKAGING
  QODER_WORKER_RUNTIME_ASSET_ROOT
  QODER_SDK_AUTH_PAYLOAD_FILE
  QODER_MCP_LAZY
  QODER_CLI_MAX_SUBAGENT_SPAWN_DEPTH
  QODER_SESSION_TYPE
  QODER_WORKER_CWD
  QODER_FEATURE_CODEBASE_BACKFLOW
)

_clean_sdk_env() {
  for var in "${_SDK_ENV_VARS[@]}"; do
    unset "$var"
  done
}

# CLI entry varies by environment: interactive shells expose `qoder` via
# ~/.qoder/entry, agent/Wake shells only have `qodercli`, and versioned
# binaries live at ~/.qoder/bin/qodercli/qodercli-*. Probe them in order.
_find_qoder_cli() {
  local candidate
  for candidate in qoder qodercli; do
    if command -v "$candidate" >/dev/null 2>&1; then
      echo "$candidate"
      return 0
    fi
  done
  if [[ -x "$HOME/.qoder/entry/qoder" ]]; then
    echo "$HOME/.qoder/entry/qoder"
    return 0
  fi
  local newest
  newest="$(ls -1t "$HOME"/.qoder/bin/qodercli/qodercli-* 2>/dev/null | head -1 || true)"
  if [[ -n "$newest" && -x "$newest" ]]; then
    echo "$newest"
    return 0
  fi
  return 1
}

# True when the wiki log contains a failure marker. Human logs print
# '[error]' or '✗ ... failed'; JSON logs carry '"level":"error"'.
_output_failed() {
  local log="$1"
  [[ -f "$log" ]] || return 1
  grep -qiE '✗|\[error\]|"level"[[:space:]]*:[[:space:]]*"error"' "$log" 2>/dev/null
}

cmd_generate_wiki() {
  local source_branch=""
  local language=""
  local output_format="human"
  local hang_timeout=1200
  local regenerate=false
  local dry_run=false

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --repo-path)       REPO_PATH="$2"; shift 2 ;;
      --language)        language="$2"; shift 2 ;;
      --output-format)   output_format="$2"; shift 2 ;;
      --hang-timeout)    hang_timeout="$2"; shift 2 ;;
      --regenerate)      regenerate=true; shift ;;
      -n|--dry-run)      dry_run=true; shift ;;
      -*)                die "Unknown option: $1" ;;
      *)
        if [[ -z "$source_branch" ]]; then
          source_branch="$1"; shift
        else
          die "Unexpected argument: $1"
        fi
        ;;
    esac
  done

  [[ -z "$source_branch" ]] && die "Missing <source-branch>. Usage: $SCRIPT_NAME generate-wiki <source-branch> [--repo-path <path>] [--language <lang>] [--regenerate]"
  [[ ! -d "$REPO_PATH/.git" ]] && die "'$REPO_PATH' is not a git repository."

  # 语言默认取统一配置（--language 优先）
  [[ -z "$language" ]] && language="$(team_cfg repo_wiki_sync.wiki_language)"

  case "$output_format" in
    human|json) ;;
    *) die "Unknown --output-format '$output_format'. Use 'human' or 'json'." ;;
  esac
  if [[ ! "$hang_timeout" =~ ^[0-9]+$ ]] || (( hang_timeout < 60 )); then
    die "--hang-timeout must be an integer >= 60 (seconds)."
  fi

  local abs_path
  abs_path="$(cd "$REPO_PATH" && pwd)"

  # Clean SDK environment variables
  _clean_sdk_env

  # Locate Qoder CLI
  local qoder_cli
  if ! qoder_cli="$(_find_qoder_cli)"; then
    die "Qoder CLI not found. Install it first: https://qoder.com"
  fi

  # Decide mode: explicit --regenerate, otherwise auto-detect
  local mode="update"
  if $regenerate; then
    mode="regenerate"
  else
    local wiki_dir
    wiki_dir="$(team_cfg repo_wiki_sync.wiki_dir)"
    local metadata_file="$abs_path/$wiki_dir/$language/meta/repowiki-metadata.json"
    if [[ ! -f "$metadata_file" ]]; then
      mode="generate"
    fi
  fi
  info "Mode: $mode (pass --regenerate to force full regeneration)"

  # Assemble the qoder command (shared by dry-run and real execution)
  local qoder_cmd=("$qoder_cli" wiki --repo "$abs_path" --language "$language" --branch "$source_branch")
  if [[ "$output_format" == "json" ]]; then
    qoder_cmd+=(--output json)
  fi
  if [[ "$mode" == "regenerate" ]]; then
    qoder_cmd+=(--regenerate)
  fi

  if $dry_run; then
    echo "  ${qoder_cmd[*]}"
    echo '{"status": "dry-run", "mode": "'"$mode"'"}'
    exit 0
  fi

  info "Starting wiki generation for '$abs_path' (branch: $source_branch, language: $language, output: $output_format) ..."

  # Global (not local): the EXIT trap runs after this function returns, when
  # locals are gone; set -u would otherwise fail with "unbound variable".
  output_file="$(mktemp /tmp/repo-wiki-sync.XXXXXX)"
  trap 'rm -f "$output_file"' EXIT

  # Launch qoder wiki in background, redirect all output to temp file
  "${qoder_cmd[@]}" > "$output_file" 2>&1 &
  local wiki_pid=$!

  local last_printed=""
  local last_change_ts now_ts
  last_change_ts="$(date +%s)"
  local stale_warned_ts=0
  local fail_seen=false fail_since=0
  local kill_reason=""

  # Poll progress every 5 seconds
  while kill -0 "$wiki_pid" 2>/dev/null; do
    local line
    line="$(tail -1 "$output_file" 2>/dev/null || true)"
    # Print only when the tail line actually changed, to avoid log spam.
    if [[ -n "$line" && "$line" != "$last_printed" ]]; then
      info "$line"
      last_printed="$line"
      last_change_ts="$(date +%s)"
    fi
    now_ts="$(date +%s)"

    # Failure markers can appear while the process is still alive; give a
    # short grace period, then stop waiting instead of hanging forever.
    if ! $fail_seen && _output_failed "$output_file"; then
      fail_seen=true
      fail_since="$now_ts"
      info "[warn] Failure marker detected in wiki output ..."
    fi

    # Warn about stalled progress roughly every 5 minutes.
    if (( now_ts - last_change_ts >= 300 )) && (( now_ts - stale_warned_ts >= 300 )); then
      info "[warn] No new wiki progress for $((now_ts - last_change_ts))s (hang timeout: ${hang_timeout}s)"
      stale_warned_ts="$now_ts"
    fi

    # Kill conditions: hang timeout, or failure marker without output for 60s.
    if (( now_ts - last_change_ts > hang_timeout )); then
      kill_reason="no new progress for ${hang_timeout}s"
    elif $fail_seen && (( now_ts - fail_since >= 60 )); then
      kill_reason="failure marker without new output for 60s"
    fi
    if [[ -n "$kill_reason" ]]; then
      info "[warn] Killing wiki process ($kill_reason) ..."
      kill -9 "$wiki_pid" 2>/dev/null || true
      wait "$wiki_pid" 2>/dev/null || true
      break
    fi

    sleep 5
  done

  # Wait for process exit code (no-op if already killed above)
  wait "$wiki_pid" 2>/dev/null
  local exit_code=$?

  # Auth failures are checked first, regardless of exit code
  if grep -qi "requires authentication\|not authenticated\|not logged in" "$output_file"; then
    echo "ERROR: Qoder CLI is not authenticated. Run 'qoder login' first, then retry." >&2
    exit 1
  fi

  # Exit code 0 alone is not a sufficient success signal: some CLI versions
  # exit 0 after printing an internal failure marker. Treat any failure
  # marker in the log as a failure.
  if [[ $exit_code -ne 0 ]] || _output_failed "$output_file"; then
    echo "ERROR: Wiki generation failed (exit code $exit_code)." >&2
    cat "$output_file" >&2
    echo "HINT: A failed/cancelled run can leave a PAUSED backend task that the next" >&2
    echo "      run resumes automatically. Re-run the same command to resume, or pass" >&2
    echo "      --regenerate to rebuild from scratch. Use --output-format json to get" >&2
    echo "      structured status / error_code for diagnosis." >&2
    exit 1
  fi

  # Success. The textual marker is only a secondary confirmation - CLI
  # wording can change between versions.
  if grep -q "✅\|Wiki update completed\|Wiki updated successfully" "$output_file"; then
    info "Wiki generation completed successfully."
  else
    info "Wiki generation succeeded (exit 0); no completion marker found in output."
  fi
  echo '{"status": "success"}'
}

# ── commit-push subcommand ───────────────────────────────────────────

cmd_commit_push() {
  local doc_branch=""
  local commit_message=""
  local dry_run=false

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --repo-path) REPO_PATH="$2"; shift 2 ;;
      -n|--dry-run) dry_run=true; shift ;;
      -*)           die "Unknown option: $1" ;;
      *)
        if [[ -z "$doc_branch" ]]; then
          doc_branch="$1"; shift
        elif [[ -z "$commit_message" ]]; then
          commit_message="$1"; shift
        else
          die "Unexpected argument: $1"
        fi
        ;;
    esac
  done

  [[ -z "$doc_branch" ]]    && die "Missing <doc-branch>. Usage: $SCRIPT_NAME commit-push <doc-branch> <commit-message>"
  [[ -z "$commit_message" ]] && die "Missing <commit-message>. Usage: $SCRIPT_NAME commit-push <doc-branch> <commit-message>"
  [[ ! -d "$REPO_PATH/.git" ]] && die "'$REPO_PATH' is not a git repository."

  cd "$REPO_PATH"

  # Safety: verify current branch
  local current_branch
  current_branch="$(git branch --show-current)"
  if [[ "$current_branch" != "$doc_branch" ]]; then
    die "Current branch is '$current_branch', expected '$doc_branch'. Refusing to commit on wrong branch."
  fi

  # Safety: only allow doc branches configured in repo_wiki_sync.branch_map
  local allowed_doc_branches
  allowed_doc_branches="$(team_cfg repo_wiki_sync.branch_map --json \
    | python3 -c 'import json,sys; print("\n".join(sorted(set(json.load(sys.stdin).values()))))')"
  if ! printf '%s\n' "$allowed_doc_branches" | grep -qxF "$doc_branch"; then
    die "Refusing to commit on '$doc_branch'. Only doc branches configured in repo_wiki_sync.branch_map are allowed."
  fi

  # Stage wiki files. -f: target repos may gitignore the wiki dir, plain add would fail.
  local wiki_dir
  wiki_dir="$(team_cfg repo_wiki_sync.wiki_dir)"
  if [[ -d "$wiki_dir" ]]; then
    git add -f "$wiki_dir/"
  else
    info "No $wiki_dir/ directory found. Nothing to commit."
    echo '{"status": "skipped", "reason": "no repowiki directory"}'
    exit 0
  fi

  # Check for staged changes
  if git diff --cached --quiet; then
    info "No changes in $wiki_dir/. Nothing to commit."
    echo '{"status": "skipped", "reason": "no changes"}'
    exit 0
  fi

  if $dry_run; then
    echo "  git commit -m \"$commit_message\""
    echo "  git push origin $doc_branch"
    echo '{"status": "dry-run", "doc_branch": "'"$doc_branch"'"}'
  else
    info "Committing wiki changes ..."
    git commit -m "$commit_message"
    info "Pushing to origin/$doc_branch ..."
    git push origin "$doc_branch"
    echo '{"status": "pushed", "doc_branch": "'"$doc_branch"'"}'
  fi
}

# ── main ─────────────────────────────────────────────────────────────

main() {
  [[ $# -lt 1 ]] && usage

  local action="$1"; shift
  case "$action" in
    init)           cmd_init "$@" ;;
    generate-wiki)  cmd_generate_wiki "$@" ;;
    commit-push)    cmd_commit_push "$@" ;;
    -h|--help)      usage ;;
    *)              die "Unknown action: '$action'. Run '$SCRIPT_NAME --help' for usage." ;;
  esac
}

main "$@"
