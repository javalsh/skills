#!/usr/bin/env python3
"""Versioned local-state migration and conservative, stop-triggered housekeeping.

Business evidence stays at its original path. Never replay remote operations here.
"""
import argparse
import contextlib
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid

from watch_common import atomic_json, queue_lock

SCHEMA = 1
DAY = 86400


def read(path, default=None):
    if path.is_symlink():
        raise ValueError('state symlink is not supported: ' + str(path))
    return json.loads(path.read_text()) if path.exists() else default


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError('refuse state symlink: ' + str(path))
    atomic_json(str(path), data)
    path.chmod(0o600)


def digest(path):
    if path.is_symlink():
        raise ValueError('refuse state symlink: ' + str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


@contextlib.contextmanager
def lock(wd):
    wd.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (wd / '.lifecycle.lock').open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


@contextlib.contextmanager
def start_guard(root):
    """Serialize startup with offline housekeeping, across all instances."""
    root = root.resolve()
    if os.environ.get('DINGTALK_WATCH_START_GUARD') == str(root):
        yield True
        return
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / '.start.lock').open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def alive(pid):
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # Unproven shutdown is not permission to delete.
    return True


def busy(wd):
    reasons = []
    for name in ('watch.pid', 'filter.pid'):
        path = wd / name
        if path.exists() and alive(int(path.read_text().strip() or 0)):
            reasons.append(name)
    for name in ('sentinel.json', 'codex-bridge/heartbeat.json'):
        if alive(read(wd / name, {}).get('pid')):
            reasons.append(name)
    if (wd / 'ready').exists():
        reasons.append('ready')
    return reasons


def rows(path):
    """Migration must not silently skip corrupt lines as a diagnostic reader can."""
    if path.is_symlink():
        raise ValueError('refuse state symlink: ' + str(path))
    result = []
    if path.exists():
        for number, line in enumerate(path.read_text().splitlines(), 1):
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError('expected object')
                result.append(row)
            except ValueError as exc:
                raise ValueError(f'{path.name}:{number}: invalid record; preserve and repair explicitly') from exc
    return result


def inspect(wd):
    events = rows(wd / 'events.ndjson')
    rows(wd / 'transcript.ndjson')
    ack = read(wd / 'acknowledged.json')
    if ack is not None and (not isinstance(ack, list) or any(not isinstance(x, str) for x in ack)):
        raise ValueError('acknowledged.json must contain message IDs')
    cursor = int((wd / 'cursor').read_text().strip() or 0) if (wd / 'cursor').exists() else 0
    if cursor < 0:
        raise ValueError('negative cursor')
    if ack is None:
        # Same legacy conversion as watch_common._acknowledged; never use the
        # cursor again once the ID ledger exists (late events can have old seq).
        ack = sorted({e['message_id'] for e in events if e.get('type') == 'message'
                      and e.get('message_id') and e.get('seq', 0) <= cursor})
    tasks = read(wd / 'tasks.json', {'tasks': []})['tasks']
    if not isinstance(tasks, list) or any(not isinstance(t, dict) for t in tasks):
        raise ValueError('invalid tasks.json')
    # Parse receipts without guessing missing fields or promoting status.
    uncertain = []
    for directory in ('outbox', 'results', 'snapshots', 'handoffs', 'codex-bridge/wakes',
                      'stage-cache/relay-requests', 'stage-cache/relay-inbox'):
        for path in sorted((wd / directory).glob('*.json')):
            value = read(path)
            if not isinstance(value, dict):
                raise ValueError('expected object: ' + str(path))
            if value.get('status') in ('unknown', 'sending', 'accepted', 'enqueue_started', 'delivery_unknown'):
                uncertain.append(str(path.relative_to(wd)))
    for name in ('dispatch-claims.json', 'result-delivery.json', 'outbox-message-claims.json',
                 'history-sync.json', 'history-poll.json', 'codex-bridge/state.json'):
        value = read(wd / name, {})
        if not isinstance(value, dict):
            raise ValueError('expected object: ' + name)
    return ack, {'pending_messages': len({e.get('message_id') for e in events
                   if e.get('type') == 'message' and e.get('message_id') not in ack}),
                 'retained_tasks': len(tasks), 'needs_review': uncertain,
                 'tasks_needing_review': [t.get('task_id') for t in tasks
                                         if not t.get('checkpoint') or not t.get('issue_review')],
                 'replay': False, 'history_watermark': 'preserved'}


def migrate(wd, runtime, profile=None, conversation_id=None, dry_run=False):
    wd = Path(wd)
    with start_guard(wd.parent) as guarded, lock(wd), queue_lock(str(wd)):
        if not guarded:
            raise ValueError('another startup/cleanup is in progress; retry after it finishes')
        target = read(wd / 'target.json', {})
        for field, expected in (('profile', profile), ('conversation_id', conversation_id)):
            if expected and target and target.get(field) != expected:
                raise ValueError('state identity mismatch: ' + field)
        version = read(wd / 'state-version.json', {})
        schema = version.get('schema_version', 0)
        if type(schema) is not int or schema not in (0, SCHEMA):
            raise ValueError('unsupported state schema; update skill, never downgrade/reset data')
        journal_path = wd / 'migration.json'
        journal = read(journal_path, {})
        pending = journal.get('status') == 'applying'
        if pending and journal.get('runtime') != runtime:
            raise ValueError('unfinished migration: resume with its recorded runtime before another upgrade')
        if not pending and schema == SCHEMA and version.get('runtime') == runtime:
            return {'status': 'current', 'schema_version': SCHEMA}
        blockers = busy(wd)
        if blockers:
            raise ValueError('stop listener before migration: ' + ', '.join(blockers))
        ack, report = inspect(wd)
        plan = {'status': 'planned', 'from_schema': schema, 'schema_version': SCHEMA,
                'runtime': runtime, 'audit': report}
        if dry_run:
            return plan
        if not pending:
            transaction = uuid.uuid4().hex
            backup = wd / 'migration-backups' / transaction
            backup.mkdir(parents=True, mode=0o700)
            writes = {'state-version.json': {'schema_version': SCHEMA, 'runtime': runtime,
                       'previous_runtime': version.get('runtime'), 'migrated_at': time.time()}}
            if not (wd / 'acknowledged.json').exists():
                writes['acknowledged.json'] = ack
            originals = {}
            # Back up precisely the files this migration can modify. All other
            # business files are read-only, including claims and unknown effects.
            for name in writes:
                originals[name] = digest(wd / name)
                if originals[name] is not None:
                    with (backup / name).open('wb') as stream:
                        stream.write((wd / name).read_bytes()); stream.flush(); os.fsync(stream.fileno())
                    (backup / name).chmod(0o600)
            save(backup / 'plan.json', {'writes': writes, 'originals': originals, 'audit': report})
            journal = {**plan, 'status': 'applying', 'transaction': transaction,
                       'writes': writes, 'originals': originals, 'applied': []}
            save(journal_path, journal)  # Durable intent precedes every write.
        # A crash after a replacement but before progress save is harmless.
        for name, value in journal['writes'].items():
            current = read(wd / name)
            if current != value:
                if digest(wd / name) != journal['originals'][name]:
                    raise ValueError('migration input changed; review without overwriting: ' + name)
                save(wd / name, value)
            if name not in journal['applied']:
                journal['applied'].append(name)
                save(journal_path, journal)
        inspect(wd)
        journal.update(status='complete', completed_at=time.time())
        save(journal_path, journal)
        save(wd / 'migration-backups' / journal['transaction'] / 'complete.json',
             {'completed_at': journal['completed_at']})
        return journal


def request_cleanup(wd):
    """Persist separately from stop success; retry at the next explicit start."""
    wd = Path(wd)
    with lock(wd):
        state = read(wd / 'cleanup.json', {})
        if state.get('status') not in ('pending', 'deferred'):
            save(wd / 'cleanup.json', {'status': 'pending', 'requested_at': time.time()})


def cleanup(wd, dry_run=False, now=None):
    wd = Path(wd); now = now or time.time()
    with start_guard(wd.parent) as guarded, lock(wd), queue_lock(str(wd)):
        prior = read(wd / 'cleanup.json', {})
        blockers = busy(wd) + ([] if guarded else ['startup_in_progress'])
        if blockers:
            result = {**prior, 'status': 'deferred', 'blockers': blockers}
            if not dry_run:
                save(wd / 'cleanup.json', result)
            return result
        if read(wd / 'migration.json', {}).get('status') == 'applying':
            result = {**prior, 'status': 'deferred', 'blockers': ['migration_in_progress']}
            if not dry_run:
                save(wd / 'cleanup.json', result)
            return result
        actions = []
        # Only known, reproducible caches. Never remove *.tmp indiscriminately:
        # fact-source.json.tmp can be the only evidence of an uncertain write.
        for name in ('.members.json', '.recent.json'):
            path = wd / name
            if path.is_file() and not path.is_symlink():
                actions.append(('delete_cache', path))
        # Keep the latest two completed migration backups; interrupted or
        # uncommitted backups are retained regardless of age.
        backups = [p for p in (wd / 'migration-backups').glob('*')
                   if not p.is_symlink() and (p / 'complete.json').is_file()]
        backups.sort(key=lambda p: (p / 'complete.json').stat().st_mtime, reverse=True)
        for path in backups[2:]:
            if now - (path / 'complete.json').stat().st_mtime > 30 * DAY:
                actions.append(('delete_backup', path))
        # Logs use a content hash: if interrupted between archive and unlink,
        # retry verifies/reuses exactly the same compressed copy.
        for name in ('watch.log', 'codex-bridge.log'):
            path = wd / name
            if path.is_file() and not path.is_symlink() and path.stat().st_size:
                actions.append(('archive_log', path))
        archive = wd / 'log-archive'
        for prefix in ('watch.log', 'codex-bridge.log'):
            files = sorted((p for p in archive.glob(prefix + '.*.gz') if not p.is_symlink()),
                           key=lambda p: p.stat().st_mtime, reverse=True)
            for path in files[3:]:
                if now - path.stat().st_mtime > 30 * DAY:
                    actions.append(('delete_archive', path))
        result = {**prior, 'status': 'planned' if dry_run else 'complete', 'actions': [
            {'action': action, 'path': str(path.relative_to(wd))} for action, path in actions],
            'preserved': ['messages', 'tasks', 'claims', 'snapshots', 'wakes', 'results', 'outbox',
                          'history_watermarks', 'stop_intent', 'runtime_bundles', 'shared_coordinator', 'remote_documents']}
        for stale_field in ('blockers', 'error', 'retry'):
            result.pop(stale_field, None)
        if dry_run:
            return result
        for action, path in actions:
            if action == 'archive_log':
                archive.mkdir(mode=0o700, exist_ok=True)
                data = path.read_bytes()
                destination = archive / (path.name + '.' + hashlib.sha256(data).hexdigest() + '.gz')
                if not destination.exists():
                    temporary = archive / ('.' + uuid.uuid4().hex + '.tmp')
                    with temporary.open('wb') as stream:
                        stream.write(gzip.compress(data)); stream.flush(); os.fsync(stream.fileno())
                    temporary.chmod(0o600); os.replace(temporary, destination)
                    fd = os.open(str(archive), os.O_RDONLY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                if gzip.decompress(destination.read_bytes()) != data or path.read_bytes() != data:
                    raise ValueError('log changed during cleanup; retry after all writers stop')
                path.unlink()
            elif action == 'delete_backup':
                shutil.rmtree(path)
            else:
                path.unlink()
        result['completed_at'] = now
        save(wd / 'cleanup.json', result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('migrate', 'cleanup', 'request-cleanup', 'start-guard'))
    parser.add_argument('--watch-dir', required=True, type=Path)
    parser.add_argument('--runtime', help='Verified installed bundle digest (migrate only)')
    parser.add_argument('--profile'); parser.add_argument('--conversation-id')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--wait', type=float, default=0, help='Bounded shutdown wait, 0..55 seconds')
    parser.add_argument('--command', nargs=argparse.REMAINDER, help='Internal startup wrapper command')
    args = parser.parse_args()
    try:
        if not 0 <= args.wait <= 55:
            raise ValueError('wait must be 0..55')
        if args.action == 'start-guard':
            if not args.command:
                raise ValueError('command required')
            with start_guard(args.watch_dir) as guarded:
                if not guarded:
                    raise ValueError('another startup/cleanup is in progress; retry after it finishes')
                env = dict(os.environ, DINGTALK_WATCH_START_GUARD=str(args.watch_dir.resolve()))
                return subprocess.run(args.command, env=env).returncode
        elif args.action == 'migrate':
            if not args.runtime or not re.fullmatch(r'[a-f0-9]{20}', args.runtime):
                raise ValueError('require verified 20-character runtime digest')
            result = migrate(args.watch_dir, args.runtime, args.profile, args.conversation_id, args.dry_run)
        elif args.action == 'request-cleanup':
            if args.dry_run:
                raise ValueError('request-cleanup does not support dry-run')
            request_cleanup(args.watch_dir); result = {'status': 'pending'}
        else:
            deadline = time.monotonic() + args.wait
            while True:
                result = cleanup(args.watch_dir, args.dry_run)
                if result['status'] != 'deferred' or time.monotonic() >= deadline:
                    break
                time.sleep(.2)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result['status'] != 'deferred' else 2
    except (OSError, ValueError, TypeError, KeyError) as exc:
        if args.action == 'cleanup' and not args.dry_run:
            try:
                with lock(args.watch_dir):
                    save(args.watch_dir / 'cleanup.json', {'status': 'deferred', 'error': str(exc),
                                                          'retry': 'next_start_or_cleanup_command'})
            except (OSError, ValueError):
                pass
        print(json.dumps({'status': 'blocked', 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
