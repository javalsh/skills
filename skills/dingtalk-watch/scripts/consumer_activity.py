"""Read actual task progress without confusing delivery, execution and liveness."""
from datetime import datetime
import json
import math
from pathlib import Path

DEFAULTS = {'pickup_timeout_sec': 300, 'progress_check_sec': 300, 'progress_alert_sec': 900}
SETTLED = {'done', 'blocked', 'failed', 'cancelled', 'waiting_materials'}


def read(wd, name, default=None):
    path = Path(wd) / name
    return json.loads(path.read_text()) if path.exists() else default


def policy(wd):
    values = {**DEFAULTS, **read(wd, 'consumer-policy.json', {})}
    for key in DEFAULTS:
        value = values[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError('consumer-policy.json: ' + key + ' must be a positive number')
    if values['progress_check_sec'] > values['progress_alert_sec']:
        raise ValueError('progress_check_sec must not exceed progress_alert_sec')
    return values


def stamp(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            pass
    return 0


def activity(wd, wake, now):
    limits = policy(wd)
    key = 'wake:' + wake.get('token', '') if wake else 'tasks'
    if wake and wake.get('status') not in ('received', 'completed'):
        age = max(0, now - wake['created_at'])
        return {'key': key, 'phase': 'waiting_pickup', 'age_sec': int(age),
                'alert_due': age >= limits['pickup_timeout_sec'], 'reason': 'wake_delivery_unverified'}
    tasks = read(wd, 'tasks.json', {'tasks': []})['tasks']
    baseline = 0
    if wake and wake.get('status') == 'received':
        snapshot = read(wd, 'snapshots/' + wake.get('snapshot_token', '') + '.json', {})
        mids = set(snapshot.get('message_ids', []))
        tids = {r['task_id'] for r in wake.get('results', [])}
        tasks = [t for t in tasks if t.get('trigger_message_id') in mids or t.get('task_id') in tids]
        baseline = stamp(wake.get('received_at', wake['created_at']))
    else:
        tasks = [t for t in tasks if t.get('status') == 'running']
        if not tasks:
            return {'key': 'idle', 'phase': 'idle', 'alert_due': False}
        key = 'tasks:' + ','.join(sorted(t['task_id'] for t in tasks))

    running = [t for t in tasks if t.get('status') == 'running']
    finalizing = bool(tasks and all(t.get('status') in SETTLED for t in tasks))
    candidates = []
    for task in running:
        at = max(baseline, stamp(task.get('progress_at')), stamp(task.get('created_at')))
        # A wake-level checkpoint can describe the sole task, but must not hide
        # another task's missing progress within a batch.
        if len(tasks) == 1 and wake:
            at = max(at, stamp(wake.get('progress_at')))
        candidates.append((at, task['task_id'], task.get('checkpoint', '')))
    if not candidates:
        at = max(baseline, stamp((wake or {}).get('progress_at')),
                 max((stamp(t.get('progress_at')) for t in tasks), default=0))
        candidates = [(at, None, (wake or {}).get('checkpoint', ''))]
    # Diagnose the least-recently progressing task, not the busiest sibling.
    at, _, note = min(candidates, key=lambda value: value[0])
    age = max(0, now - at) if at else None
    check_due = age is None or age >= limits['progress_check_sec']
    alert_due = age is not None and age >= limits['progress_alert_sec']
    phase = 'finalizing' if finalizing else ('progress_unverified' if check_due else 'processing')
    return {'key': key, 'phase': phase, 'alert_due': alert_due,
            'reason': 'handoff_stalled' if finalizing else ('wake_stalled' if wake else 'processing_stalled'),
            'progress_at': at or None, 'age_sec': int(age) if age is not None else None,
            'checkpoint': note, 'task_ids': [tid for ts, tid, _ in candidates if ts == at and tid],
            'check_due': check_due}


def classify(value, mode):
    phase = value['phase']
    state = ('degraded' if value['alert_due'] else 'waiting' if phase == 'waiting_pickup'
             else 'observing' if value.get('check_due') else 'ready')
    result = {'state': state, 'mode': mode, 'phase': phase, 'activity': value}
    if state == 'degraded':
        result['reason'] = value['reason']
    return result
