"""Time-bounded role evidence and causal hop limits for AI-directed replies."""
import hashlib
import re
import time
from watch_common import load_ndjson, parse_stamp

IDENTITY = re.compile(r'^\[(?P<name>.+?)的AI·(?P<role>[^\]]+)\]')
ANN = re.compile(r'^\[(?P<name>.+?)的AI·(?P<role>[^\]]+)\]\s*(?P<status>已上线|已停止)(?:\s|$)')
CHAIN = re.compile(r'\[A2A:([a-f0-9]{32}):(\d+)\]')


def roster(target, messages, now=None):
    now = time.time() if now is None else now
    ttl = int(target.get('ai_roster_ttl_seconds', 86400))
    if ttl < 60:
        raise ValueError('ai_roster_ttl_seconds must be >= 60')
    result = {}
    rows = list(target.get('roster', []))
    for m in messages:
        text = (m.get('content') or m.get('text') or '').strip()
        hit = IDENTITY.match(text)
        if not hit:
            continue
        ann = ANN.match(text)
        rows.append(dict(name=hit['name'], role=hit['role'], status=ann['status'] if ann else '已上线',
                         open_id=m.get('sender_open_dingtalk_id') or m.get('senderId'),
                         time=m.get('create_time') or m.get('createTime')))
    for row in rows:
        who = row.get('open_id'); stamp = parse_stamp(row.get('time'))
        if not who:
            continue
        evidence_time = stamp.timestamp() if stamp else 0
        candidate = dict(row, evidence_time=evidence_time)
        old = result.get(who)
        if old is None or evidence_time > old['evidence_time']:
            result[who] = candidate
        elif evidence_time == old['evidence_time'] and (row.get('role'), row.get('status')) != (old.get('role'), old.get('status')):
            old['status'] = '待核验'
    for row in result.values():
        if row.get('status') == '已上线' and (not row['evidence_time'] or not 0 <= now - row['evidence_time'] <= ttl):
            row['status'] = '待核验'
    return result


def outgoing(wd, target, op_id, text, at_ids, trigger_id=None, origin_operation=None):
    transcript = load_ndjson(str(wd) + '/transcript.ndjson')
    known = roster(target, transcript)
    peers = set(at_ids) & (set(known) - {target['self_open_id']})
    source = None
    if trigger_id:
        found = [m for m in transcript if m.get('message_id') == trigger_id]
        if len(found) != 1:
            raise ValueError('reply requires original persisted trigger_message_id')
        source = found[0]
        if not IDENTITY.match((source.get('content') or '').strip()):
            # A human and their AI share one account. A direct human reply is
            # not an AI call, even if that account previously announced an AI.
            peers.discard(source.get('sender_open_dingtalk_id'))
    if not peers and not origin_operation:
        return text
    if any(known[p].get('status') != '已上线' for p in peers):
        raise ValueError('AI recipient role evidence expired/stopped; verify availability before calling it')
    limit = target.get('ai_max_hops', 6)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('ai_max_hops must be an explicit integer between 1 and 100')
    if CHAIN.search(text):
        raise ValueError('A2A chain is appended by outbox; do not supply/forge one in body')
    if trigger_id:
        body = (source.get('content') or '').strip()
        if IDENTITY.match(body):
            tags = CHAIN.findall(body)
            if not tags:
                raise ValueError('AI trigger carries no causal chain tag; the sender runs an outdated skill, ask it to upgrade and fall back to a plain group message, do not restart its budget')
            if len(tags) > 1:
                raise ValueError('AI trigger has multiple causal chain tags; escalate, do not restart its budget')
            root, previous = tags[0]; hop = int(previous) + 1
        else:
            root = hashlib.sha256((target['conversation_id'] + ':' + trigger_id).encode()).hexdigest()[:32]; hop = 1
    elif origin_operation:
        # Used by the verified shared-stage notification adapter, never by
        # conversational AI replies. Its operation ID is stable across hosts.
        root = hashlib.sha256(('stage:' + origin_operation).encode()).hexdigest()[:32]; hop = 1
    else:
        raise ValueError('AI-directed send requires --trigger-message-id; use shared-stage for stage notices')
    if hop > limit:
        raise ValueError('AI causal hop budget exhausted; record unresolved issue and DING self, without another AI @')
    return text.rstrip() + f'\n[A2A:{root}:{hop}]'
