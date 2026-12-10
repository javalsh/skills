"""Mark messages at actual consumer pickup, never at background enqueue."""
import fcntl
import json
from pathlib import Path
import subprocess
import time

from watch_common import atomic_json, load_ndjson, pending_events


def mark_thinking(wd, message_ids):
    """Best effort, bounded IO; failures remain visible and retryable at pickup."""
    wd = Path(wd)
    if (wd / 'stop-requested.json').exists() or any(
            e.get('type') == 'stopped' for e in load_ndjson(str(wd / 'events.ndjson'))):
        return {'skipped': 'stopped'}
    with (wd / '.message-marks.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'deferred': 'another pickup is marking messages'}
        target = json.loads((wd / 'target.json').read_text())
        path = wd / 'marked.txt'
        marked = set(path.read_text().splitlines()) if path.exists() else set()
        error_path = wd / 'mark-errors.json'
        errors = json.loads(error_path.read_text()) if error_path.exists() else {}
        eligible = {e['message_id'] for e in pending_events(str(wd))
                    if not e.get('backlog') and not e.get('system_event')}
        done = {m.get('message_id') for m in load_ndjson(str(wd / 'transcript.ndjson'))
                if m.get('self_marked_done')}
        deadline = time.monotonic() + 10
        for mid in sorted(set(message_ids) & eligible - marked - done):
            try:
                emotion = target.get('emotions', {}).get('thinking', {})
                if not emotion.get('id'):
                    raise ValueError('thinking emotion missing; re-run start')
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError('pickup marking time budget exhausted; retry explicitly')
                command = ['dws', 'chat', '+messages-add-text-emotion',
                           '--conversation-id', target['conversation_id'], '--msg-id', mid,
                           '--profile', target['profile'], '--emotion-id', emotion['id'],
                           '--emotion-name', emotion['text'], '--text', emotion['text'],
                           '--background-id', emotion.get('bg', ''), '--yes', '-f', 'json']
                result = subprocess.run(command, capture_output=True, text=True, timeout=min(5, remaining))
                if result.returncode:
                    raise ValueError('thinking reaction failed (exit ' + str(result.returncode) + ')')
                with path.open('a') as output:
                    output.write(mid + '\n')
                marked.add(mid); errors.pop(mid, None)
            except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
                errors[mid] = {'at': time.time(), 'error': str(exc)}
        atomic_json(str(error_path), errors)
        return {'marked': sorted(set(message_ids) & marked), 'errors': errors}
