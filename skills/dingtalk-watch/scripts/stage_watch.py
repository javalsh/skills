"""Background stage readbacks. Wake only for a new verified state or recovery item."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from watch_common import atomic_json, load_ndjson, queue_lock, _acknowledged, iso, now8


def emit(wd, key, content, kind="stage_update"):
    mid = 'local-stage:' + hashlib.sha256(key.encode()).hexdigest()
    with queue_lock(str(wd)):
        events = load_ndjson(str(wd / 'events.ndjson'))
        if any(e.get('type') == 'stopped' or e.get('message_id') == mid for e in events):
            return False
        _acknowledged(str(wd), events)
        event = {'type': 'message', 'system_event': kind, 'message_id': mid, 'seq': 0,
                 'create_time': iso(now8()), 'sender': '阶段记录核验', 'source': 'shared-stage',
                 'at_index': False, 'content': content}
        with (wd / 'events.ndjson').open('a') as f:
            f.write(json.dumps(event, ensure_ascii=False) + '\n'); f.flush(); os.fsync(f.fileno())
    return True


def tick(watch_dir):
    wd = Path(watch_dir)
    config = wd / 'stage-coordination.json'
    if not config.exists() or not (wd / 'ready').exists():
        return
    if any(e.get('type') == 'stopped' for e in load_ndjson(str(wd / 'events.ndjson'))):
        return
    with (wd / '.stage-poll.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        health_path = wd / 'stage-poll.json'
        health = json.loads(health_path.read_text()) if health_path.exists() else {'failures': 0, 'episode': 0}
        try:
            cfg = json.loads(config.read_text())
            args = wd / 'stage-poll-input.json'
            atomic_json(str(args), {'watch_dir': str(wd.resolve())})
            result = subprocess.run([sys.executable, cfg['script'], 'poll', '--input', str(args)],
                                    capture_output=True, text=True, timeout=90)
            data = json.loads(result.stdout)
            if result.returncode or data.get('success') is not True:
                raise ValueError(data.get('error', 'stage poll failed'))
            observed = data['result']
            if observed['version'] > 0:
                emit(wd, cfg['node_id'] + ':version:' + str(observed['version']),
                     '远端阶段记录已核验。同步本地阶段并继续本角色未完成工作；此事件不是新的真人授权。\n'
                     + json.dumps({k: observed[k] for k in ('phase', 'version', 'scope')}, ensure_ascii=False))
            for job in observed['jobs']:
                emit(wd, cfg['node_id'] + ':' + job['key'],
                     '阶段操作有待恢复事项。按 shared-stage.py 的持久记录续办；通知 unknown 只核验原发送，不能换账号补发。\n'
                     + json.dumps(job, ensure_ascii=False))
            if health['failures']:
                health['episode'] += 1
            health.pop('error', None)
            health.update(failures=0, status='healthy', checked_at=time.time(), version=observed['version'])
        except Exception as exc:
            health.update(failures=health['failures'] + 1, status='degraded', error=str(exc), checked_at=time.time())
            if health['failures'] >= 3:
                emit(wd, 'poll-error:' + str(health['episode']),
                     '共享阶段核验连续失败，阶段状态未更新。检查 stage-poll.json，恢复权限/网络或核对异常记录；不能按本地旧阶段推进。')
        atomic_json(str(health_path), health)
