"""Durable startup and outbox readback, independent of active model turns."""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from watch_common import atomic_json, load_ndjson
from stage_watch import emit

SCRIPTS = Path(__file__).parent


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def sender():
    spec = importlib.util.spec_from_file_location('maintenance_sender', SCRIPTS / 'send-message.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def announce(wd):
    if not (wd / 'ready').exists() or not read(wd / 'codex-bridge/state.json', {}).get('probe_verified'):
        raise ValueError('transport and probe must both be ready')
    if any(e.get('type') == 'stopped' for e in load_ndjson(str(wd / 'events.ndjson'))):
        raise ValueError('instance stopped')
    if (wd / 'product-publication.json').exists():
        spec = importlib.util.spec_from_file_location('publication', SCRIPTS / 'publish-product-startup.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        module.publish(wd)
    else:
        target = read(wd / 'target.json')
        epoch = target.get('announcement_epoch') or target['started_at']
        record = sender().send_message(str(wd), 'system:已上线:' + epoch,
            '[' + target['self_name'] + '的AI·' + target.get('role_label', target['role']) + '] 已上线')
        atomic_json(str(wd / 'announce-last.json'), record)
        if record['status'] != 'reconciled':
            raise ValueError('online notice not verified')
    result = subprocess.run([sys.executable, str(SCRIPTS / 'queue-readiness.py'), str(wd)],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ValueError('readiness event not durably queued')


def startup(wd, publish=announce, force=False):
    wd = Path(wd)
    bridge = read(wd / 'codex-bridge/state.json', {})
    # Probe token is the durable startup intent. Crash immediately after probe
    # completion cannot lose this continuation; a new probe gets a new key.
    token = bridge.get('probe_token')
    if not bridge.get('probe_verified') or not token or not (wd / 'ready').exists():
        return
    with (wd / '.startup.lock').open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        path = wd / 'startup-continuation.json'
        state = read(path, {})
        if state.get('probe_token') != token:
            state = {'probe_token': token, 'status': 'pending', 'attempts': 0}
        if state['status'] == 'done' or (not force and state.get('next_attempt_at', 0) > time.time()):
            return state
        state.update(status='running', attempts=state['attempts'] + 1)
        atomic_json(str(path), state)
        try:
            publish(wd)
            state.update(status='done', error=None, completed_at=time.time())
        except Exception as exc:
            state.update(status='pending', error=str(exc), next_attempt_at=time.time() + min(300, 10 * 2 ** min(state['attempts'], 5)))
            if state['attempts'] >= 3:
                emit(wd, 'startup:' + token, '上线收尾连续失败；检查 startup-continuation.json。原 outbox 和初始化日志保留，不能换 op-id 补发。', kind='maintenance')
        atomic_json(str(path), state)
        return state


def reconcile_outbox(wd, reconcile=None):
    wd = Path(wd)
    reconcile = reconcile or (lambda op: sender().send_message(str(wd), op, reconcile_only=True))
    for path in sorted((wd / 'outbox').glob('*.json')):
        record = read(path, {})
        if record.get('status') not in ('sending', 'accepted', 'unknown', 'reconciled'):
            continue
        op = record.get('op_id')
        if not op:
            continue
        recovery_path = wd / 'recovery' / (hashlib.sha256(op.encode()).hexdigest() + '.json')
        state = read(recovery_path, {'attempts': 0})
        if state.get('status') == 'done' or state.get('next_attempt_at', 0) > time.time():
            continue
        # A fresh reconciled send needs no extra wake. Only previously uncertain
        # work has a continuation; business completion still needs task validation.
        if record['status'] == 'reconciled' and not state['attempts']:
            continue
        state['attempts'] += 1
        try:
            result = record if record['status'] == 'reconciled' else reconcile(op)
            if result.get('status') != 'reconciled':
                raise ValueError(result.get('reconcile_error') or 'delivery not verified')
            emit(wd, 'outbox-done:' + op, '发送已核验，请恢复关联任务并核验其他副作用后结案。op_id=' + op, kind='maintenance')
            state.update(status='done', message_id=result['message_id'], error=None)
        except Exception as exc:
            state.update(status='pending', error=str(exc), next_attempt_at=time.time() + min(300, 10 * 2 ** min(state['attempts'], 5)))
            if state['attempts'] >= 3:
                emit(wd, 'outbox-review:' + op, '发送仍未核验；检查 outbox 和 recovery，升级人工排查。仅核验原发送，不得重发。op_id=' + op, kind='maintenance')
        recovery_path.parent.mkdir(exist_ok=True)
        atomic_json(str(recovery_path), state)


def reconcile_facts(wd, run=subprocess.run):
    """Only declared local writer receipts. No arbitrary drain or remote retry."""
    wd = Path(wd)
    from effects import validate
    target = read(wd / 'target.json')
    for task in read(wd / 'tasks.json', {'tasks': []})['tasks']:
        for effect in task.get('effects', []):
            if effect.get('kind') != 'fact-write':
                continue
            key = task['task_id'] + ':' + effect['operation_id']
            path = wd / 'recovery' / ('fact-' + hashlib.sha256(key.encode()).hexdigest() + '.json')
            state = read(path, {'attempts': 0})
            if state.get('status') == 'done' or state.get('next_attempt_at', 0) > time.time():
                continue
            state['attempts'] += 1
            try:
                import sqlite3
                database = Path(effect['writer_root']).expanduser().resolve() / 'queue.sqlite3'
                with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
                    row = db.execute('SELECT payload,status,node FROM operations WHERE id=?', (effect['operation_id'],)).fetchone()
                if not row or json.loads(row[0])['profile'] != target['profile'] or row[2] != effect['node_id']:
                    raise ValueError('fact effect scope mismatch or missing receipt')
                if row[1] in ('applying', 'unknown', 'remote_done'):
                    script = Path(effect['writer_script']).expanduser().resolve()
                    if script.name != 'fact_writer.py' or not script.is_file():
                        raise ValueError('require local protocol fact_writer.py path')
                    result = run([sys.executable, str(script), '--root', str(database.parent), 'reconcile', effect['operation_id']],
                                 capture_output=True, text=True, timeout=90)
                    if result.returncode:
                        raise ValueError('fact readback failed')
                validate(wd, {'effects': [effect]})
                if state['attempts'] > 1 or row[1] != 'done':
                    emit(wd, 'fact-done:' + key, '事实源原写入已核验，请恢复任务：' + key, kind='maintenance')
                state.update(status='done', error=None)
            except Exception as exc:
                state.update(status='pending', error=str(exc), next_attempt_at=time.time() + min(300, 10 * 2 ** min(state['attempts'], 5)))
                if state['attempts'] >= 3:
                    emit(wd, 'fact-review:' + key, '事实源写入尚未核验；检查原 writer operation 并升级，不能重建操作或覆盖文档。任务：' + key, kind='maintenance')
            path.parent.mkdir(exist_ok=True)
            atomic_json(str(path), state)


def stop_notice(wd):
    wd = Path(wd); path = wd / 'stop-notice.json'; state = read(path)
    if not state or state.get('status') == 'reconciled':
        return
    try:
        result = sender().send_message(str(wd), state['op_id'], state['text'])
        state.update(status=result['status'])
    except Exception as exc:
        state.update(status='unknown', error=str(exc))
    atomic_json(str(path), state)


def tick(wd):
    wd = Path(wd)
    with (wd / '.maintenance.lock').open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        reconcile_outbox(wd)
        reconcile_facts(wd)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch-dir', type=Path, required=True)
    parser.add_argument('action', choices=['startup', 'tick', 'stop-notice'])
    args = parser.parse_args()
    if args.action == 'startup':
        result = startup(args.watch_dir, force=True)
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0 if result and result.get('status') == 'done' else 1)
    elif args.action == 'stop-notice':
        stop_notice(args.watch_dir)
    else:
        tick(args.watch_dir)
