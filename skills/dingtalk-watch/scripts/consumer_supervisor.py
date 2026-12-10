"""Out-of-band consumer supervision. Never discard a wake or retry business work."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import subprocess
import time
import uuid
from consumer_state import evaluate
from consumer_activity import policy
from watch_common import atomic_json, load_ndjson, mention_decision, message_record, own_message_ids, lease_state

GRACE = 15
STARTUP_GRACE = 120
COOLDOWN = 30
RECEIPT_TIMEOUT = 300
ALERT_GRACE = 60


def read(path, default=None):
    return json.loads(Path(path).read_text()) if Path(path).exists() else default


def save(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(str(path), value)


def epoch(target):
    return target.get('announcement_epoch') or target.get('started_at')


def stopped(wd):
    wd = Path(wd)
    if (wd / 'stop-requested.json').exists():
        return True
    if any(e.get('type') == 'stopped' for e in load_ndjson(str(wd / 'events.ndjson'))):
        return True
    cfg = read(wd / 'codex-bridge/config.json')
    return bool(cfg is not None and cfg.get('enabled') is False)


def stop_intent(wd):
    wd = Path(wd)
    save(wd / 'stop-requested.json', {'at': time.time(), 'epoch': epoch(read(wd / 'target.json', {}))})
    # The tombstone itself is also a recovery signal if this journal write fails.
    try:
        from state_lifecycle import request_cleanup
        request_cleanup(wd)
    except (OSError, ValueError):
        pass  # Housekeeping must never prevent stopping the listener.


def recovery_barrier(wd):
    """After publishing stop intent, wait for any bounded service launch to end.

    Callers then bootout the bridge, so an in-flight bootstrap cannot register a
    service after shutdown. This lock is never held across DingTalk IO.
    """
    with (Path(wd) / '.consumer-supervisor.lock').open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)


def valid_command(wd, target, event):
    if event.get('type') != 'control' or event.get('command') != '/唤醒AI' or event.get('epoch') != epoch(target):
        return False
    row = message_record(str(wd), event.get('message_id'))
    if (not row or not row.get('sender_open_dingtalk_id')
            or event.get('sender_open_dingtalk_id') != row['sender_open_dingtalk_id']
            or event.get('content') != row.get('content')):
        return False
    # Only original stored evidence, not a caller-created control event, can
    # authorize recovery. AI identity/outbox echoes retain their exclusion.
    decision = mention_decision(row.get('content', ''), row['sender_open_dingtalk_id'] == target['self_open_id'],
        target['self_name'], row.get('at_index') is True,
        row.get('outbox', False) or row['message_id'] in own_message_ids(str(wd)))
    return decision['action'] == 'wake'


class Adapter:
    """Only Codex's already-configured bridge has a verified background route."""
    def __init__(self, wd):
        self.wd = Path(wd)

    def observe(self):
        target = read(self.wd / 'target.json')
        cfg = read(self.wd / 'codex-bridge/config.json')
        bridge = None
        if cfg is not None:
            from codex_bridge import Bridge
            bridge = Bridge(self.wd).status()
        result = {'consumer': evaluate(self.wd, bridge), 'bridge': bridge,
                  'receipt': (bridge or {}).get('last_receipt')}
        if target.get('dispatch_mode') == 'codex-event' and cfg is None:
            result['consumer'] = {'state': 'degraded', 'mode': 'codex-event', 'reason': 'bridge_unconfigured'}
        return result

    def recover(self, key):
        if stopped(self.wd):
            return {'status': 'cancelled', 'reason': 'stopped'}
        target = read(self.wd / 'target.json')
        if target.get('dispatch_mode') != 'codex-event':
            return {'status': 'blocked', 'reason': 'manual_endpoint_unavailable'}
        from codex_bridge import Bridge
        bridge = Bridge(self.wd)
        cfg = bridge.config()  # Validates profile/group/watch/thread without changing routing.
        status = self.observe()
        decision = disposition(status)
        if decision != 'recover':
            return {'status': decision, 'reason': status['consumer'].get('reason', 'active_wake')}
        if status['bridge']['bridge'] != 'running' and lease_state(str(self.wd))[0] in ('online', 'stale'):
            return {'status': 'blocked', 'reason': 'lease_owned'}
        from stage_watch import emit
        emit(self.wd, 'consumer-probe:' + key,
             '消费者恢复接手检查：在原监听聊天处理此本地检查及队列积压，按原任务/op-id 续办。此事件不授权阶段推进；无需重复发送恢复公告，后台会报告真实接手结果。',
             kind='consumer_recovery')
        if status['bridge']['bridge'] != 'running':
            # Never kill/restart a live bridge. Only rearm the registered service,
            # preserving its active token, queue, identity, and immutable bundle.
            label = 'com.dingtalk-watch.codex.' + target['watch_id']
            directory = Path(os.environ.get('DINGTALK_WATCH_LAUNCH_AGENTS', '~/Library/LaunchAgents')).expanduser()
            path = directory / (label + '.plist')
            with path.open('rb') as source:
                plist = plistlib.load(source)
            args = plist.get('ProgramArguments', [])
            expected = self.wd / 'codex-bridge/bin/codex_bridge.py'
            if (plist.get('Label') != label or len(args) != 5 or args[1:] != [str(expected), '--watch-dir', str(self.wd), 'run']
                    or not Path(args[0]).is_absolute() or not expected.is_file()
                    or cfg['thread_id'] != target['session']):
                raise ValueError('registered bridge service does not match original instance')
            address = f'gui/{os.getuid()}/{label}'
            exists = subprocess.run(['launchctl', 'print', address], capture_output=True, text=True, timeout=5)
            if stopped(self.wd):
                return {'status': 'cancelled', 'reason': 'stopped'}
            command = ['launchctl', 'kickstart', address] if exists.returncode == 0 else ['launchctl', 'bootstrap', f'gui/{os.getuid()}', str(path)]
            launched = subprocess.run(command, capture_output=True, text=True, timeout=5)
            if launched.returncode:
                raise ValueError('bridge service could not be resumed; inspect launchd registration')
        if stopped(self.wd):
            return {'status': 'cancelled', 'reason': 'stopped'}
        return {'status': 'waiting', 'reason': 'awaiting_original_chat_receipt'}


def disposition(snapshot):
    bridge = snapshot.get('bridge') or {}
    phase = bridge.get('wake_status')
    consumer = snapshot['consumer']
    if consumer['state'] == 'waiting':
        return 'pending'
    if consumer['state'] == 'observing':
        return 'observing'
    if consumer['state'] == 'ready' and consumer.get('phase') in ('processing', 'finalizing'):
        return 'busy'
    if consumer['state'] == 'degraded' and consumer.get('reason') in ('processing_stalled', 'handoff_stalled'):
        return 'blocked'
    if phase in ('enqueue_started', 'delivery_unknown'):
        return 'blocked'
    if phase in ('received', 'submitted'):
        return 'blocked' if bridge.get('stalled') or consumer['state'] == 'degraded' else 'busy'
    if snapshot['consumer'].get('mode') == 'manual':
        return 'busy' if snapshot['consumer']['state'] == 'ready' else 'blocked'
    return 'recover'


REASONS = {
    'manual_endpoint_unavailable': '我现在没在监听，这段时间的消息都已记下。回 Qoder 打开当初开启监听的会话即可继续处理。',
    'consumer_not_attached': '我现在没在接收消息，消息都已记下。回 Qoder 打开当初开启监听的会话即可继续处理。',
    'waiter_not_alive': '接收新消息的连接断了，消息都已记下。回 Qoder 打开当初开启监听的会话即可继续处理。',
    'processing_stalled': '这项任务较久没有更新进度，可能卡住了。回 Qoder 打开当初开启监听的会话看下。',
    'wake_stalled': '这项任务较久没有更新进度，可能卡住了。回 Qoder 打开当初开启监听的会话看下。',
    'handoff_stalled': '任务结果已记下，但监听还没恢复。回 Qoder 打开当初开启监听的会话收个尾。',
    'wake_delivery_unverified': '还没确认我开始处理这条消息。回 Qoder 打开当初开启监听的会话看下。',
    'bridge_offline': '后台连接断了。回 Qoder 打开当初开启监听的会话恢复连接。',
    'bridge_unconfigured': '还没连上监听聊天。回 Qoder 打开当初开启监听的会话重新开启监听。',
    'lease_owned': '监听还被上一个进程占着。回 Qoder 打开当初开启监听的会话看下。',
    'adapter_error': '暂时连不上监听聊天，已有任务都留着。回 Qoder 打开当初开启监听的会话看下。',
    'receipt_timeout': '恢复还没确认成功。回 Qoder 打开当初开启监听的会话看下。',
}


class Supervisor:
    def __init__(self, wd, adapter=None, clock=time.time):
        self.wd = Path(wd); self.adapter = adapter or Adapter(wd); self.clock = clock
        self.path = self.wd / 'consumer-supervisor.json'

    def notice(self, state, item, outcome, reason=None):
        target = read(self.wd / 'target.json')
        key = item['key'] + ':' + outcome
        op = 'consumer:' + hashlib.sha256((str(epoch(target)) + ':' + key).encode()).hexdigest()
        path = self.wd / 'consumer-notices' / (hashlib.sha256(op.encode()).hexdigest() + '.json')
        publish = self.publishable(state, item, outcome, reason)
        existing = read(path)
        if existing:
            # An outage alert suppressed inside the grace window becomes
            # publishable once the outage outlasts it; nothing else changes.
            if existing.get('status') == 'suppressed' and publish:
                existing.update(status='pending', text=self.text(state, item, outcome, reason))
                save(path, existing)
            return
        role = target.get('role_label') or {'product': '产品', 'frontend': '前端', 'backend': '后端', 'qa': '测试'}.get(target['role'], target['role'])
        save(path, {'op_id': op, 'request_key': item['key'], 'outcome': outcome,
                    'epoch': epoch(target), 'status': 'pending' if publish else 'suppressed',
                    'created_at': self.clock(),
                    'profile': target['profile'], 'conversation_id': target['conversation_id'],
                    'text': self.text(state, item, outcome, reason),
                    'activity_key': (item.get('activity') or {}).get('key'), 'reason': reason,
                    'trigger_message_id': item.get('message_id'),
                    'recipient': item.get('sender') or target['self_open_id']})

    def publishable(self, state, item, outcome, reason):
        """Group-visible policy: at most one alert and one recovery line per outage.

        Human-command feedback keeps its historical visibility. Automatic
        task-stall alerts are per task; automatic outage alerts wait out the
        grace window so short consumer flaps never reach the group; a recovery
        line only follows an alert that was actually released.
        """
        if item.get('message_id'):
            return True
        if outcome == 'blocked' and reason in ('processing_stalled', 'wake_stalled'):
            return True
        incident = state.get('incident')
        if outcome == 'blocked':
            if incident and not incident.get('alerted') and self.clock() >= (incident.get('since') or 0) + ALERT_GRACE:
                incident['alerted'] = True
                state['incident'] = incident
                return True
            return False
        if outcome == 'recovered':
            return bool(incident and incident.get('alerted'))
        return False

    def text(self, state, item, outcome, reason=None):
        target = read(self.wd / 'target.json')
        role = target.get('role_label') or {'product': '产品', 'frontend': '前端', 'backend': '后端', 'qa': '测试'}.get(target['role'], target['role'])
        if outcome == 'blocked':
            label = '需要你看一下：' + self.detail(item, reason)
        elif outcome == 'recovered':
            pending = [i for i in state['requests'].values()
                       if i.get('status') == 'blocked' and i.get('key') != item.get('key')]
            label = ('已恢复，继续处理中。' if not pending
                     else f'已恢复，期间积压的 {len(pending)} 条消息会陆续处理。')
        else:
            current = item.get('activity') or {}
            busy = ('监听正常，正在等待新消息。' if item.get('phase') == 'waiting' else
                    '任务结果已记录，正在完成收尾。' if current.get('phase') == 'finalizing' else
                    '任务进行中，无需重复唤醒。')
            if current.get('checkpoint'):
                busy += '最近进度：' + str(current['checkpoint'])[:240]
            label = {'busy': busy,
                     'pending': '消息正在等待 AI 接手，暂时无需重复唤醒。',
                     'observing': 'AI 已接手任务，暂时没有新的进度记录。',
                     'waiting': '正在尝试恢复，已有任务和进度已保留。',
                     'cooldown': '正在核对上一条恢复请求，请稍候，无需重复发送。'}.get(outcome, '')
        return f'[{target["self_name"]}的AI·{role}]\n' + label

    def detail(self, item, reason):
        detail = REASONS.get(reason, '回 Qoder 打开当初开启监听的会话看下。')
        current = item.get('activity') or {}
        if reason in ('wake_stalled', 'processing_stalled'):
            excerpt = self.excerpt(item)
            if excerpt:
                detail = detail.replace('这项任务', f'「{excerpt}」这条')
            if current.get('age_sec') is not None:
                detail = detail.replace('较久', f"已有 {int(current['age_sec']) // 60} 分钟")
        return detail

    def excerpt(self, item):
        if not item.get('message_id'):
            return ''
        try:
            row = message_record(str(self.wd), item['message_id'])
        except Exception:
            return ''
        if not row:
            return ''
        text = (row.get('content') or '').strip().replace('\n', ' ')
        return text[:24] + ('…' if len(text) > 24 else '')

    def settle(self, state, item, outcome, reason=None):
        item.update(status=outcome, reason=reason, updated_at=self.clock())
        save(self.path, state)  # Durable decision before its outbox intent.
        if outcome != 'cancelled':
            self.notice(state, item, outcome, reason)

    def attempt(self, state, item, snapshot):
        item.update(activity=snapshot['consumer'].get('activity'), phase=snapshot['consumer'].get('phase'),
                    wake_token=(snapshot.get('bridge') or {}).get('active_token'))
        action = disposition(snapshot)
        if action in ('busy', 'pending', 'observing'):
            return self.settle(state, item, action, 'active_consumer')
        if action == 'blocked':
            reason = snapshot['consumer'].get('reason', 'wake_delivery_unverified')
            if snapshot['consumer'].get('mode') == 'manual' and reason not in ('processing_stalled',):
                reason = 'manual_endpoint_unavailable'
            return self.settle(state, item, 'blocked', reason)
        item.update(status='acting', baseline=(snapshot.get('receipt') or {}).get('token'), started_at=self.clock())
        state['last_attempt_at'] = self.clock(); save(self.path, state)
        try:
            result = self.adapter.recover(item['key'])
        except Exception as exc:
            result = {'status': 'blocked', 'reason': 'adapter_error'}
            item['error'] = str(exc)[:500]
        if stopped(self.wd):
            return self.settle(state, item, 'cancelled', 'stopped')
        self.settle(state, item, result['status'], result.get('reason'))

    def tick(self):
        with (self.wd / '.consumer-supervisor.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return None
            target = read(self.wd / 'target.json'); now = self.clock()
            receipt_timeout = policy(self.wd)['pickup_timeout_sec']
            state = read(self.path, {'requests': {}, 'incident': None})
            if state.get('epoch') != epoch(target):
                for item in state['requests'].values():
                    if item['status'] in ('acting', 'waiting', 'prepared'):
                        item.update(status='cancelled', reason='new_generation')
                state.update(epoch=epoch(target), incident=None, last_attempt_at=None)
            if stopped(self.wd):
                state['health'] = {'state': 'stopped'}
                for item in state['requests'].values():
                    if item['status'] in ('acting', 'waiting', 'prepared'):
                        item.update(status='cancelled', reason='stopped')
                save(self.path, state); return state
            if not (self.wd / 'ready').exists():
                return state
            try:
                snapshot = self.adapter.observe()
                state.pop('observe_error', None)
            except Exception as exc:
                state['observe_error'] = str(exc)[:500]
                snapshot = {'consumer': {'state': 'degraded', 'reason': 'adapter_error',
                            'mode': 'codex-event' if target.get('dispatch_mode') == 'codex-event' else 'manual'},
                            'bridge': None, 'receipt': None}
            state.update(health=snapshot['consumer'], checked_at=now)
            receipt = snapshot.get('receipt') or {}
            for item in state['requests'].values():
                if item['status'] == 'acting' and now - item['started_at'] < receipt_timeout:
                    try:
                        result = self.adapter.recover(item['key'])
                        self.settle(state, item, result['status'], result.get('reason'))
                    except Exception as exc:
                        item['error'] = str(exc)[:500]
                        self.settle(state, item, 'blocked', 'adapter_error')
                if item['status'] in ('acting', 'waiting'):
                    if (snapshot['consumer']['state'] == 'ready' and receipt.get('kind') == 'work'
                            and receipt.get('token') != item.get('baseline') and receipt.get('token')
                            and receipt.get('thread_id') == target.get('session')
                            and receipt.get('at', 0) >= item['started_at']):
                        self.settle(state, item, 'recovered')
                    elif now - item['started_at'] >= receipt_timeout and snapshot['consumer']['state'] not in ('waiting', 'observing'):
                        self.settle(state, item, 'blocked', 'receipt_timeout')
                # Publish decisions lost between state commit and notice creation.
                if item['status'] in ('busy', 'pending', 'observing', 'blocked', 'recovered', 'waiting') and item.get('epoch') == epoch(target):
                    self.notice(state, item, item['status'], item.get('reason'))
            for item in state['requests'].values():
                if item['status'] == 'coalesced':
                    owner = state['requests'].get(item.get('waiting_for'), {})
                    if owner.get('status') in ('recovered', 'blocked', 'cancelled'):
                        item.update(status='coalesced_' + owner['status'], updated_at=now)
            for event in load_ndjson(str(self.wd / 'events.ndjson')):
                key = event.get('message_id')
                if key in state['requests'] or not valid_command(self.wd, target, event):
                    continue
                item = {'key': key, 'message_id': key, 'sender': event['sender_open_dingtalk_id'],
                        'created_at': now, 'status': 'prepared', 'epoch': epoch(target)}
                state['requests'][key] = item; save(self.path, state)
            for item in list(state['requests'].values()):
                if item['status'] != 'prepared':
                    continue
                inflight = next((i for i in state['requests'].values() if i['key'] != item['key']
                                 and i['status'] in ('acting', 'waiting')), None)
                if inflight or (state.get('last_attempt_at') is not None and now - state['last_attempt_at'] < COOLDOWN):
                    item.update(status='coalesced' if inflight else 'cooldown', updated_at=now,
                                waiting_for=inflight['key'] if inflight else None)
                    # One group feedback per cooldown window, regardless of how
                    # many people repeat the command. Do not fan out mentions.
                    self.notice(state, {'key': 'cooldown:' + str(state['last_attempt_at'])}, 'cooldown')
                    save(self.path, state)
                else:
                    state['last_attempt_at'] = now
                    if state.get('incident') and state['incident']['key'] not in state['requests']:
                        state['incident']['key'] = item['key']
                    self.attempt(state, item, snapshot)
            if snapshot['consumer']['state'] == 'degraded':
                if not state.get('incident'):
                    active = [i for i in state['requests'].values() if i.get('epoch') == epoch(target)
                              and i['status'] in ('acting', 'waiting')]
                    recent = [i for i in state['requests'].values() if i.get('epoch') == epoch(target)
                              and i.get('message_id') and i['created_at'] == now and i['status'] not in ('cooldown', 'coalesced')]
                    owners = active or recent
                    state['incident'] = {'key': owners[-1]['key'] if owners else 'auto:' + uuid.uuid4().hex, 'since': now}
                incident = state['incident']; reason = snapshot['consumer'].get('reason')
                grace = STARTUP_GRACE if reason in ('probe_unverified', 'startup_incomplete') else GRACE
                if now - incident['since'] >= grace and incident['key'] not in state['requests']:
                    # An active human recovery attempt already owns this outage.
                    active = any(i['status'] in ('acting', 'waiting') for i in state['requests'].values())
                    if not active:
                        item = {'key': incident['key'], 'created_at': now, 'status': 'prepared', 'epoch': epoch(target)}
                        state['requests'][item['key']] = item
                        self.attempt(state, item, snapshot)
            elif snapshot['consumer']['state'] == 'ready' and state.get('incident'):
                key = state['incident']['key']; item = state['requests'].get(key)
                current = snapshot['consumer'].get('activity') or {}
                progress_resumed = (item and current.get('key') == (item.get('activity') or {}).get('key')
                                    and (current.get('progress_at') or 0) >= item['created_at'])
                completed = (snapshot.get('bridge') or {}).get('last_completion') or {}
                finished = (item and item.get('wake_token') and completed.get('token') == item['wake_token']
                            and completed.get('at', 0) >= item['created_at'])
                if (item and item['status'] == 'blocked'
                        and (snapshot['consumer'].get('mode') == 'manual'
                             or progress_resumed or finished
                             or (receipt.get('kind') == 'work' and receipt.get('thread_id') == target.get('session')
                                 and receipt.get('at', 0) >= item['created_at']))):
                    # Manual reattachment is proved by evaluate() checking the
                    # actual waiting process or fresh processing state.
                    self.settle(state, item, 'recovered')
                if not item or item['status'] != 'blocked':
                    state['incident'] = None
            save(self.path, state)
            return state


def deliver_notices(wd, send=None, adapter=None):
    wd = Path(wd)
    with (wd / '.consumer-notices.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        from maintenance import sender
        send = send or sender().send_message
        adapter = adapter or Adapter(wd)
        target = read(wd / 'target.json')
        paths = sorted((wd / 'consumer-notices').glob('*.json'),
                       key=lambda p: (read(p).get('created_at', 0), read(p).get('outcome') != 'waiting', p.name))
        for path in paths:
            notice = read(path)
            if stopped(wd):
                return
            if notice.get('epoch') != epoch(target) or notice.get('status') in ('reconciled', 'cancelled', 'suppressed'):
                continue
            if notice['profile'] != target['profile'] or notice['conversation_id'] != target['conversation_id']:
                raise ValueError('consumer notice scope mismatch')
            current = read(wd / 'consumer-supervisor.json', {}).get('requests', {}).get(notice['request_key'], {})
            outbox_path = wd / 'outbox' / (hashlib.sha256(notice['op_id'].encode()).hexdigest() + '.json')
            record = read(outbox_path, {})
            if record.get('status') in (None, 'prepared') and notice.get('status') not in ('accepted', 'unknown', 'sending'):
                superseded = (notice.get('outcome') == 'waiting' and current.get('status') not in ('acting', 'waiting'))
                if notice.get('outcome') == 'blocked':
                    superseded = superseded or current.get('status') in ('recovered', 'cancelled')
                    try:
                        fresh = adapter.observe()['consumer']
                        current_key = (fresh.get('activity') or {}).get('key')
                        superseded = superseded or fresh['state'] in ('ready', 'waiting', 'observing')
                        if notice.get('activity_key') and current_key and notice['activity_key'] != current_key:
                            superseded = True
                    except Exception:
                        pass  # Failed observation is not evidence of recovery.
                if notice.get('outcome') in ('busy', 'pending', 'observing') and notice.get('activity_key'):
                    try:
                        fresh = adapter.observe()['consumer']
                        value = fresh.get('activity') or {}
                        superseded = superseded or value.get('key') != notice['activity_key']
                        superseded = superseded or fresh.get('phase') != current.get('phase')
                        superseded = superseded or fresh['state'] == 'degraded'
                    except Exception:
                        pass
                if not notice.get('trigger_message_id') and notice.get('outcome') == 'waiting':
                    superseded = True  # Automatic recovery is quiet until it needs help.
                if not notice.get('trigger_message_id') and notice.get('outcome') == 'recovered':
                    warned = False
                    for previous in paths:
                        old = read(previous)
                        if old.get('request_key') != notice['request_key'] or old.get('outcome') != 'blocked':
                            continue
                        old_record = read(wd / 'outbox' / (hashlib.sha256(old['op_id'].encode()).hexdigest() + '.json'), {})
                        warned = old.get('status') in ('reconciled', 'accepted', 'unknown') or old_record.get('status') in ('reconciled', 'accepted', 'unknown', 'sending')
                    superseded = superseded or not warned
                if superseded:
                    notice.update(status='cancelled', reason='superseded_before_send')
                    save(path, notice); continue
            try:
                result = send(str(wd), notice['op_id'], notice['text'], [notice['recipient']],
                              defer_reconcile=True, trigger_message_id=notice.get('trigger_message_id'))
                notice['status'] = result['status']  # accepted is not confirmed delivery
            except Exception as exc:
                notice.update(status='unknown', error=str(exc)[:500])
            save(path, notice)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch-dir', type=Path, required=True)
    parser.add_argument('action', choices=['tick', 'status', 'notices'])
    args = parser.parse_args()
    if args.action == 'notices':
        deliver_notices(args.watch_dir); return
    value = Supervisor(args.watch_dir).tick() if args.action == 'tick' else read(args.watch_dir / 'consumer-supervisor.json', {})
    print(json.dumps(value, ensure_ascii=False))


if __name__ == '__main__':
    main()
