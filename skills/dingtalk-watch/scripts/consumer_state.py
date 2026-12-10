"""Consumer readiness is distinct from the lifetime sentinel lease."""
import json
import os
from pathlib import Path
import time

from watch_common import atomic_json, lease_state
from consumer_activity import activity, classify, policy


def read(wd, name):
    try:
        return json.loads((Path(wd) / name).read_text())
    except FileNotFoundError:
        return {}


def record(wd, state, now=None):
    target = read(wd, 'target.json')
    lease, info = lease_state(str(wd))
    value = {'state': state, 'updated_at': time.time() if now is None else now,
             'pid': os.getpid(), 'lease_pid': info.get('pid'), 'session': target.get('session')}
    atomic_json(str(Path(wd) / 'consumer.json'), value)
    return value


def progress(wd):
    # Task checkpoints reflect actual work, not a background pretend-progress heartbeat.
    update_processing(wd, 'processing')


def finish(wd):
    update_processing(wd, 'needs_wait')


def update_processing(wd, state):
    current = read(wd, 'consumer.json')
    _, lease = lease_state(str(wd))
    if (current.get('state') == 'processing' and current.get('lease_pid') == lease.get('pid')
            and current.get('session') == read(wd, 'target.json').get('session')):
        record(wd, state)


def evaluate(wd, bridge=None, now=None):
    now = time.time() if now is None else now
    target = read(wd, 'target.json')
    codex = target.get('dispatch_mode') == 'codex-event' or bool(bridge and bridge.get('enabled'))
    if codex:
        if not bridge or not bridge.get('enabled') or bridge.get('bridge') != 'running':
            reason = 'bridge_offline'
        elif not bridge.get('probe_verified'):
            reason = 'probe_unverified'
        elif bridge.get('startup', {}).get('status') in ('pending', 'running'):
            reason = 'startup_incomplete'
        elif bridge.get('activity'):
            return classify(bridge['activity'], 'codex-event')
        elif bridge.get('wake_status') in ('delivery_unknown', 'enqueue_started'):
            reason = 'wake_delivery_unverified'
        elif bridge.get('stalled'):
            reason = 'wake_stalled'
        else:
            return {'state': 'ready', 'mode': 'codex-event', 'phase': bridge.get('wake_status', 'idle')}
        return {'state': 'degraded', 'mode': 'codex-event', 'reason': reason}
    lease, info = lease_state(str(wd))
    value = read(wd, 'consumer.json')
    reason = 'consumer_not_attached'
    if lease != 'online':
        reason = 'lease_' + lease
    elif value.get('lease_pid') == info.get('pid') and value.get('session') == target.get('session'):
        phase = value.get('state')
        age = max(0, now - value.get('updated_at', 0))
        if phase == 'waiting':
            try:
                os.kill(int(value.get('pid') or 0), 0)
                alive = bool(value.get('pid'))
            except OSError:
                alive = False
            if alive and age <= 30:
                return {'state': 'ready', 'mode': 'manual', 'phase': 'waiting'}
            reason = 'waiter_not_alive'
        elif phase == 'processing':
            limits = policy(wd)
            current = activity(wd, None, now)
            if current['phase'] == 'idle':
                current = {'key': 'manual:' + str(value.get('session')), 'phase': 'processing',
                           'age_sec': int(age), 'reason': 'processing_stalled',
                           'check_due': age >= limits['progress_check_sec'],
                           'alert_due': age >= limits['progress_alert_sec']}
            return classify(current, 'manual')
    return {'state': 'degraded', 'mode': 'manual', 'reason': reason}
