#!/usr/bin/env python3
"""Deterministic task queue operations for /插话 /取消任务 /查询任务进度."""
import argparse
import json
import subprocess
import time
import uuid
from pathlib import Path

from watch_common import atomic_json, queue_lock

ACTIVE = ('pending', 'running')


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def tasks_of(wd):
    return read(Path(wd) / 'tasks.json', {'tasks': []})['tasks']


def save(wd, tasks):
    atomic_json(str(Path(wd) / 'tasks.json'), {'tasks': tasks})


def ordered_pending(tasks):
    return sorted((t for t in tasks if t.get('status') == 'pending'),
                  key=lambda t: (t.get('queue_seq') or 0, t.get('created_at') or 0))


def renumber(tasks):
    for i, t in enumerate(ordered_pending(tasks), 1):
        t['queue_seq'] = i


def label(t):
    return (t.get('summary') or t.get('checkpoint') or t.get('trigger_message_id') or t.get('task_id') or '')


def resolve(tasks, token, only_pending=False):
    """编号（pending 顺序 1..N）或摘要关键词，唯一命中才返回。"""
    ordered = ordered_pending(tasks)
    try:
        n = int(token)
    except ValueError:
        n = None
    if n is not None:
        if not 1 <= n <= len(ordered):
            raise ValueError('queue number %d out of range (pending has %d)' % (n, len(ordered)))
        return ordered[n - 1]
    pool = [t for t in tasks if t.get('status') in (('pending',) if only_pending else ACTIVE)]
    found = [t for t in pool if token in str(t.get('summary') or '') or token in str(t.get('checkpoint') or '')
             or token in str(t.get('trigger_message_id') or '') or token in str(t.get('task_id') or '')]
    if len(found) != 1:
        raise ValueError('keyword matches %d queue tasks; use the task number' % len(found))
    return found[0]


def position_index(ordered, position):
    if len(position) == 1 and position[0] == 'head':
        return 0
    if len(position) != 2 or position[0] not in ('before', 'after'):
        raise ValueError('position must be head, before <编号>, or after <编号>')
    try:
        n = int(position[1])
    except ValueError:
        raise ValueError('position number must be the pending queue number')
    if not 1 <= n <= len(ordered):
        raise ValueError('queue number %d out of range (pending has %d)' % (n, len(ordered)))
    return n - 1 if position[0] == 'before' else n


def insert(wd, content, position, trigger_message_id=None):
    with queue_lock(str(wd)):
        tasks = tasks_of(wd)
        if trigger_message_id:
            existing = [t for t in tasks if t.get('trigger_message_id') == trigger_message_id
                        and t.get('status') == 'pending']
            if existing:
                return {'status': 'existing', 'task_id': existing[0]['task_id']}
        now = time.time()
        task = {'task_id': uuid.uuid4().hex, 'trigger_message_id': trigger_message_id,
                'status': 'pending', 'summary': content[:240], 'inserted': True,
                'created_at': now, 'updated_at': now}
        tasks.append(task)
        ordered = ordered_pending(tasks)
        ordered.remove(task)
        ordered.insert(position_index(ordered, position), task)
        for i, t in enumerate(ordered, 1):
            t['queue_seq'] = i
        save(wd, tasks)
        return {'status': 'inserted', 'task_id': task['task_id'],
                'number': next(i for i, t in enumerate(ordered, 1) if t['task_id'] == task['task_id'])}


def reorder(wd, token, position):
    with queue_lock(str(wd)):
        tasks = tasks_of(wd)
        target = resolve(tasks, token, only_pending=True)
        ordered = ordered_pending(tasks)
        ordered.remove(target)
        ordered.insert(position_index(ordered, position), target)
        for i, t in enumerate(ordered, 1):
            t['queue_seq'] = i
            t['updated_at'] = time.time()
        save(wd, tasks)
        return {'status': 'reordered', 'task_id': target['task_id'],
                'number': next(i for i, t in enumerate(ordered, 1) if t['task_id'] == target['task_id'])}


def cancel(wd, token):
    with queue_lock(str(wd)):
        tasks = tasks_of(wd)
        if token == 'all':
            targets = ordered_pending(tasks)
            if not targets:
                raise ValueError('queue has no pending tasks')
            reason = '真人取消全部'
        else:
            targets = [resolve(tasks, token)]
            reason = '真人取消（%s）' % label(targets[0])[:40]
        for t in targets:
            t.update(status='cancelled', checkpoint=reason, updated_at=time.time())
            t.pop('queue_seq', None)
        renumber(tasks)
        save(wd, tasks)
        return {'status': 'cancelled', 'task_ids': [t['task_id'] for t in targets]}


def interrupt(wd, token, steer=None, stop=False):
    if bool(steer) == stop:
        raise ValueError('interrupt requires exactly one of --steer TEXT or --stop')
    with queue_lock(str(wd)):
        tasks = tasks_of(wd)
        target = resolve(tasks, token)
        if target.get('status') != 'running':
            raise ValueError('interrupt targets the running task; use insert to queue ahead of pending work')
        if not target.get('child_session_id') or not target.get('dispatch_receipt'):
            raise ValueError('running task lacks a confirmed worker dispatch receipt; cannot interrupt')
        if stop:
            target.update(status='cancelled', interrupt_requested=True,
                          checkpoint='真人插话打断', updated_at=time.time())
            save(wd, tasks)
            return {'status': 'cancelled', 'task_id': target['task_id'],
                    'note': 'stop the worker in its host; its late result is discarded'}
        runtime = target.get('runtime')
        if runtime == 'qoder':
            # Qoder has no CLI injection primitive; the super agent delivers the
            # steer text into the running worker session. The instruction is
            # durable here and never lost, whatever the app dispatch mode.
            target.update(steer_text=steer, steer_at=time.time(),
                          steer_delivery='super-agent-session-send', updated_at=time.time())
            save(wd, tasks)
            return {'status': 'steer_pending', 'task_id': target['task_id'],
                    'delivery': 'super-agent-session-send',
                    'note': '将插话指令原样发送进运行中 worker 会话（Qoder 运行中发送方式 steer 时立即转向，queued 时当轮结束转向）'}
        if runtime not in ('codex-thread', 'codex-agent'):
            raise ValueError('steer requires a codex or qoder worker (runtime=%s); use --stop to interrupt and requeue'
                             % runtime)
        cfg = read(Path(wd) / 'codex-bridge' / 'config.json', {})
        message = ('群内真人插话指令：%s\n（完成当前步后转向此指令；仍只写结果文件，不发群、不推进阶段。）' % steer)
        command = [cfg.get('codex') or 'codex', 'queue', '--thread', str(target['child_session_id']),
                   '--message', message, '--resume']
        if cfg.get('remote'):
            command += ['--remote', cfg['remote']]
        result = subprocess.run(command, cwd=cfg.get('workspace') or str(Path(wd).parent),
                                capture_output=True, text=True, timeout=30)
        if result.returncode or result.stderr.strip():
            raise ValueError('codex queue injection failed: ' + (result.stderr.strip() or result.stdout.strip())[:500])
        target.update(steer_text=steer, steer_at=time.time(), updated_at=time.time())
        save(wd, tasks)
        return {'status': 'steered', 'task_id': target['task_id']}


def status(wd):
    tasks = tasks_of(wd)
    running = [{'task_id': t['task_id'], 'summary': label(t), 'runtime': t.get('runtime')}
               for t in tasks if t.get('status') == 'running']
    pending = [{'number': i, 'task_id': t['task_id'], 'summary': label(t),
                'inserted': bool(t.get('inserted'))}
               for i, t in enumerate(ordered_pending(tasks), 1)]
    return {'running': running, 'pending': pending}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch-dir', type=Path, required=True)
    sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('insert'); p.add_argument('--content', required=True)
    p.add_argument('--position', nargs='+', required=True); p.add_argument('--trigger-message-id')
    p = sub.add_parser('reorder'); p.add_argument('--id', required=True)
    p.add_argument('--position', nargs='+', required=True)
    p = sub.add_parser('cancel'); p.add_argument('--id', required=True)
    p = sub.add_parser('interrupt'); p.add_argument('--id', required=True)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument('--steer'); group.add_argument('--stop', action='store_true')
    sub.add_parser('status')
    args = parser.parse_args()
    wd = str(args.watch_dir.resolve())
    try:
        if args.action == 'insert':
            value = insert(wd, args.content, args.position, args.trigger_message_id)
        elif args.action == 'reorder':
            value = reorder(wd, args.id, args.position)
        elif args.action == 'cancel':
            value = cancel(wd, args.id)
        elif args.action == 'interrupt':
            value = interrupt(wd, args.id, args.steer, args.stop)
        else:
            value = status(wd)
        print(json.dumps({'success': True, 'result': value}, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({'success': False, 'error': str(exc)}, ensure_ascii=False))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
