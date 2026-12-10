---
name: keep-busy
description: >-
  Hang the current Agent turn so the chat stays on "Generating / 正在执行".
  In an existing chat, loop-print that conversation's historical transcript
  text locally without editing project code and without waking the model.
  Use when the user says /keep-busy, keep-busy, 挂起转圈, or 一直执行但不耗 token.
disable-model-invocation: true
---

# Keep Busy（Agent 转圈保活 · 历史回放）

Hold the current Agent turn open. Prefer **replaying this chat's transcript**
in a local loop so the terminal looks busy with real prior messages.

- Waiting does **not** call the model if `notify_on_output` stays off.
- Do **not** modify project / business source code for this skill.
- Startup still costs a small amount of tokens once; the wait phase is near zero.

## Triggers

- `/keep-busy`
- `keep-busy`
- `挂起转圈`
- `一直执行但不耗 token`

## Hard rules

- Do **not** claim finished while the wait is running.
- Do **not** edit, create, or delete project source files while running keep-busy.
- Do **not** use `/loop`, stop-hook follow-ups, or anything that re-wakes the model.
- Do **not** set Shell `block_until_ms: 0` as the primary path.
- Do **not** enable `notify_on_output` on the keep-busy process.
- Prefer bash script history replay. Optional Java entrypoint is secondary.

## Protocol

1. Check for an existing keep-busy process. If one already holds this turn, do not start another.
2. Resolve **this conversation's** transcript `.jsonl` (parent chat, not `subagents/`):
   - Prefer the agent-transcripts folder for the current workspace under
     `~/.cursor/projects/<slug>/agent-transcripts/<uuid>/<uuid>.jsonl`
   - If the conversation id is known from context, use that uuid directory.
   - Otherwise pick the most recently modified parent `.jsonl` for this workspace.
3. Start (pass transcript explicitly when known):

   ```bash
   "$HOME/.cursor/skills/keep-busy/scripts/keep-busy.sh" \
     --transcript "/absolute/path/to/<uuid>.jsonl"
   ```

   If the path cannot be resolved, still start the script (it falls back to built-in lines or cwd auto-detect):

   ```bash
   "$HOME/.cursor/skills/keep-busy/scripts/keep-busy.sh"
   ```

   Title: `Keep busy: replay history`.
4. Block the current turn with max `block_until_ms` (~7140000). If backgrounded, immediately `AwaitShell` with the same max. No user reply first.
5. On tool-wait timeout while still running: `AwaitShell` again only. No summary, no extra tools, no code changes.
6. Stop on user 停止 / 取消 / Stop click: `pkill` the script, do not re-arm.

## Stop

```bash
pkill -f '/.cursor/skills/keep-busy/scripts/keep-busy.sh' || true
pkill -f 'com.cursor.keepbusy.KeepBusyApplication' || true
```

## Expectations (only if asked)

- Existing chat → terminal loops prior user/assistant text from the transcript.
- No project code changes; wait phase ≈ no token use (do not wake on output).
- Fresh / empty history → built-in fallback lines.
- Click Stop to end.
