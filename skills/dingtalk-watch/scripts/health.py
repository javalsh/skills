"""Local receive-chain health. No network calls or model wake-ups."""
import json
import time
from pathlib import Path
from watch_common import atomic_json, parse_stamp


def read(root, name):
    try:
        return json.loads((Path(root) / name).read_text())
    except FileNotFoundError:
        return {}


def evaluate(root, running=True, now=None):
    now = time.time() if now is None else now
    target = read(root, 'target.json')
    sync, poll = read(root, 'history-sync.json'), read(root, 'history-poll.json')
    recent, recent_poll = read(root, 'recent-history.json'), read(root, 'recent-poll.json')
    limit = max(60, int(target.get('history_lag_limit_sec', 300)))
    stall = max(60, int(target.get('history_stall_limit_sec', 300)))
    started = parse_stamp(target.get('started_at'))
    watermark = parse_stamp(sync.get('history_synced_until'))
    base = watermark or started
    age = max(0, now - base.timestamp()) if base else None
    codes = []
    if running:
        if sync.get('last_error') or poll.get('last_error'):
            codes.append('history_query_failed')
        if age is not None and age > limit:
            codes.append('history_watermark_lagging')
        last = poll.get('updated_at') or (started.timestamp() if started else now)
        due = poll.get('next_attempt_at')
        # A scheduled backoff is healthy until its deadline plus grace expires.
        deadline = due + 60 if isinstance(due, (int, float)) else last + stall
        if now > deadline:
            codes.append('history_poller_stalled')
        if recent.get('last_error') or recent_poll.get('last_error'):
            codes.append('recent_query_failed')
        if recent_poll:
            recent_due = recent_poll.get('next_attempt_at')
            deadline = recent_due + 60 if isinstance(recent_due, (int, float)) else recent_poll.get('updated_at', now) + stall
            if now > deadline:
                codes.append('recent_poller_stalled')
    return {'state': 'stopped' if not running else 'degraded' if codes else 'healthy',
            'codes': codes, 'watermark_age_sec': int(age) if age is not None else None,
            'lag_limit_sec': limit, 'stall_limit_sec': stall, 'checked_at': now}


def monitor(root, running=True, now=None):
    """One transition per cause; recovery clears active alarms, no repeated spam."""
    current = evaluate(root, running, now)
    prior = read(root, 'history-health.json')
    old, new = set(prior.get('codes', [])), set(current['codes'])
    changes = [{'code': c, 'state': 'raised'} for c in sorted(new - old)]
    changes += [{'code': c, 'state': 'resolved'} for c in sorted(old - new)]
    current['transitions'] = (prior.get('transitions', []) +
        [{**item, 'at': current['checked_at']} for item in changes])[-50:]
    atomic_json(str(Path(root) / 'history-health.json'), current)
    return changes
