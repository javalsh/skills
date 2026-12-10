"""Persist dispatch receipts, task progress and deferred public issue reports."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
import time

from watch_common import atomic_json, queue_lock, finish_snapshot

sys.path.insert(0, str(Path.home() / '.zhaopin'))
from team_config import cfg

LEDGER = 'https://alidocs.dingtalk.com/i/nodes/' + cfg('dingtalk_watch.ledger_node_id')


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(str(path), value)


def review_valid(wd, review):
    if not isinstance(review, dict):
        return False
    if review.get('disposition') == 'none':
        return bool(str(review.get('reason', '')).strip())
    if review.get('disposition') == 'issue':
        return review.get('issue_key') in read(wd / 'issue-reports.json', {})
    return False


def validate_task(wd, task, product=False):
    if task.get('status') == 'done':
        from effects import validate
        validate(wd, task)
    if not review_valid(wd, task.get('issue_review')):
        raise ValueError('task requires issue_review: none with reason, or a durably queued issue_key')
    if task.get('status') == 'running' and not product:
        receipt = task.get('dispatch_receipt', {})
        child = task.get('child_session_id')
        if not child or receipt.get('child_session_id') != child or not receipt.get('tool_call_id'):
            raise ValueError('running task requires confirmed worker ID and tool-call dispatch receipt')
    elif task.get('status') in ('done', 'blocked', 'failed', 'cancelled', 'waiting_materials'):
        if not task.get('checkpoint'):
            raise ValueError('settled task requires checkpoint describing result or blocking reason')
    else:
        raise ValueError('persist a confirmed worker handoff or completed/blocked checkpoint before ack')


def handoff(watch_dir, token, decisions):
    """Input ack is safe only after durable task/skip evidence. Never waits on a worker."""
    wd = Path(watch_dir)
    if not re.fullmatch(r'[a-f0-9]{32}', token):
        raise ValueError('invalid snapshot token')
    if not isinstance(decisions, dict):
        raise ValueError('decisions must map message IDs to task_id or skip_reason + issue_review')
    snapshot = read(wd / 'snapshots' / (token + '.json'), {})
    if not snapshot or set(decisions) != set(snapshot['message_ids']):
        raise ValueError('decisions must cover exactly the snapshot message IDs')
    with queue_lock(str(wd)):
        tasks = read(wd / 'tasks.json', {'tasks': []})['tasks']
        product = read(wd / 'target.json', {}).get('role') == 'product'
        for mid, decision in decisions.items():
            if decision.get('skip_reason') and not decision.get('task_id'):
                if not review_valid(wd, decision.get('issue_review')):
                    raise ValueError('skip requires issue_review')
                continue
            found = [t for t in tasks if t.get('task_id') == decision.get('task_id')
                     and t.get('trigger_message_id') == mid]
            if len(found) != 1:
                raise ValueError('each input must name its unique persisted task or explicit skip')
            task = found[0]
            if task.get('status') == 'pending' and not product:
                owners = [t for t in tasks if t.get('task_id') == task.get('queued_after') and t.get('status') == 'running']
                if len(owners) != 1 or not review_valid(wd, task.get('issue_review')):
                    raise ValueError('queued task requires running predecessor and issue_review')
                validate_task(wd, owners[0])
            else:
                validate_task(wd, task, product)
        path = wd / 'handoffs' / (token + '.json')
        existing = read(path)
        if existing and existing['decisions'] != decisions:
            raise ValueError('snapshot already handed off with different decisions')
        save(path, existing or {'decisions': decisions, 'created_at': time.time()})
    # Crash here is recoverable with the same receipt and snapshot token.
    finish_snapshot(str(wd), token, True)
    from consumer_state import finish as consumer_finish
    consumer_finish(wd)
    return {'snapshot_token': token, 'handed_off': True}


def progress(watch_dir, task_id, checkpoint, review=None, result_sha=None):
    wd = Path(watch_dir)
    if not checkpoint.strip():
        raise ValueError('checkpoint must describe actual progress')
    with queue_lock(str(wd)):
        data = read(wd / 'tasks.json', {'tasks': []})
        tasks = [t for t in data['tasks'] if t.get('task_id') == task_id]
        if len(tasks) != 1:
            raise ValueError('task ID must exist exactly once')
        if review is not None and not review_valid(wd, review):
            raise ValueError('invalid issue_review or unknown issue_key')
        if result_sha is not None:
            if not re.fullmatch(r'[a-f0-9]{64}', result_sha) or not review_valid(wd, review):
                raise ValueError('result review requires exact result SHA256 and issue_review')
            tasks[0].setdefault('result_reviews', {})[result_sha] = review
        tasks[0].update(checkpoint=checkpoint, progress_at=time.time())
        if review is not None:
            tasks[0]['issue_review'] = review
        save(wd / 'tasks.json', data)
        from consumer_state import progress as consumer_progress
        consumer_progress(wd)
        return tasks[0]


def normalize_issue_markdown(markdown):
    lines = []
    for line in markdown.splitlines():
        match = re.match(r'^#{1,2}\s+', line)
        lines.append('### ' + line[match.end():] if match else line)
    return '\n'.join(lines)


def record_issue(watch_dir, issue_key, markdown):
    wd = Path(watch_dir)
    if not issue_key.strip() or not markdown.strip():
        raise ValueError('issue_key and redacted markdown are required')
    markdown = normalize_issue_markdown(markdown)
    with queue_lock(str(wd)):
        entries = read(wd / 'issue-reports.json', {})
        entry = entries.get(issue_key)
        if entry and entry['markdown'] != markdown:
            raise ValueError('issue_key already has different content; reuse it or use a distinct evidence key')
        if entry is None:
            target = read(wd / 'target.json')
            identity = target['profile'] + '\0' + target['conversation_id'] + '\0' + issue_key
            entry = {'issue_key': issue_key, 'markdown': markdown, 'status': 'pending',
                     'operation_id': 'issue:' + hashlib.sha256(identity.encode()).hexdigest(),
                     'created_at': time.time()}
            entries[issue_key] = entry
            save(wd / 'issue-reports.json', entries)
        return entry


def flush_issue(watch_dir, issue_key, writer_script):
    """Explicit authorized publish; failure stays pending and never blocks input ack."""
    wd = Path(watch_dir)
    import sys
    with queue_lock(str(wd)):
        entry = read(wd / 'issue-reports.json', {})[issue_key]
        if entry['status'] == 'recorded':
            return entry
        target = read(wd / 'target.json')
        operation = {'operation_id': entry['operation_id'], 'target': LEDGER, 'profile': target['profile'],
                     'changes': [{'kind': 'append-section', 'section': '问题与升级方案',
                                  'markdown': normalize_issue_markdown(entry['markdown'])}]}
        path = wd / 'issue-operations' / (entry['operation_id'].split(':')[1] + '.json')
        save(path, operation)
    try:
        status_run = subprocess.run([sys.executable, str(writer_script), 'status', entry['operation_id']],
                                    capture_output=True, text=True, timeout=60)
        already_done = json.loads(status_run.stdout or '{}').get('status') == 'done'
        if already_done:
            success = True
        else:
            result = subprocess.run([sys.executable, str(writer_script), 'submit', '--operation-file', str(path)],
                                    capture_output=True, text=True, timeout=120)
            payload = json.loads(result.stdout or '{}')
            success = result.returncode == 0 and payload.get('status') == 'done'
    except (OSError, ValueError, subprocess.TimeoutExpired):
        success = False
    with queue_lock(str(wd)):
        entries = read(wd / 'issue-reports.json', {})
        # A concurrent successful flush must not be downgraded by a failed one.
        if entries[issue_key]['status'] != 'recorded':
            entries[issue_key].update(status='recorded' if success else 'pending',
                                     last_attempt_at=time.time(), last_error=None if success else 'publish_not_verified')
            save(wd / 'issue-reports.json', entries)
        return entries[issue_key]


def diagnostics(watch_dir, now=None):
    wd = Path(watch_dir); now = time.time() if now is None else now
    claims = read(wd / 'dispatch-claims.json', {})
    tasks = read(wd / 'tasks.json', {'tasks': []})['tasks']
    return {'claim_count': len(claims),
            'expired_claim_count': sum(c.get('expires_at', 0) <= now for c in claims.values()),
            'running_tasks': [{'task_id': t['task_id'], 'child_session_id': t.get('child_session_id'),
                'progress_at': t.get('progress_at'),
                'progress_age_sec': max(0, int(now - t['progress_at'])) if t.get('progress_at') else None,
                'has_dispatch_receipt': bool(t.get('dispatch_receipt'))}
                for t in tasks if t.get('status') == 'running'],
            'pending_issue_keys': [k for k, v in read(wd / 'issue-reports.json', {}).items() if v['status'] == 'pending']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch-dir', required=True)
    sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('handoff'); p.add_argument('token'); p.add_argument('--decisions-file', required=True)
    p = sub.add_parser('progress'); p.add_argument('task_id'); p.add_argument('--checkpoint', required=True)
    p.add_argument('--review-file')
    p.add_argument('--result-sha')
    p = sub.add_parser('issue'); p.add_argument('issue_key'); p.add_argument('--content-file', required=True)
    p = sub.add_parser('flush-issue'); p.add_argument('issue_key'); p.add_argument('--writer-script', required=True)
    sub.add_parser('status')
    args = parser.parse_args()
    if args.action == 'handoff':
        value = handoff(args.watch_dir, args.token, read(Path(args.decisions_file)))
    elif args.action == 'progress':
        value = progress(args.watch_dir, args.task_id, args.checkpoint,
                         read(Path(args.review_file)) if args.review_file else None, args.result_sha)
    elif args.action == 'issue':
        value = record_issue(args.watch_dir, args.issue_key, Path(args.content_file).read_text())
    elif args.action == 'flush-issue':
        value = flush_issue(args.watch_dir, args.issue_key, args.writer_script)
    else:
        value = diagnostics(args.watch_dir)
    print(json.dumps(value, ensure_ascii=False))


if __name__ == '__main__':
    main()
