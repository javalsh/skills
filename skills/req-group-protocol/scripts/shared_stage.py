"""Coordinator-side transactions; call only while holding its server-wide lock.

Phase, immutable operation history and follow-up work use ONE document submission.
Local files retain requests/readbacks; they neither grant ownership nor deduplicate
other machines. Notification ownership is a separate remotely fenced operation.
"""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import time
import uuid

from fact_writer import Builder, Conflict, Dws, children, document_phase, encoded, section, section_range, words

TITLE = '阶段协调记录'
SCHEMA = 1


def gates():
    spec = importlib.util.spec_from_file_location('stage_validation', Path(__file__).with_name('stage-gate.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    with tmp.open('w') as f:
        f.write(encoded(value)); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def read(path, default=None):
    return json.loads(Path(path).read_text()) if Path(path).exists() else default


def hashed(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def operation_id(event, node):
    key = [event['corp_id'], event['conversation_id'], node, event['message_id'], event['command']]
    return 'stage-' + hashed(key)


def immutable(entry):
    return {k: v for k, v in entry.items() if k != 'notification'}


class SharedStage:
    def __init__(self, root, api=None, coordinator_id='isolated-test'):
        self.root, self.api = Path(root), api or Dws()
        self.coordinator_id = coordinator_id

    def scope(self, profile, conversation_id, node_id):
        corp, sep, user = profile.partition(':')
        if not sep or not corp or not user or not conversation_id:
            raise ValueError('canonical profile and conversation_id required')
        node = self.api.canonical(node_id, profile)
        return {'corp_id': corp, 'conversation_id': conversation_id, 'node_id': node}

    def cache_path(self, scope):
        return self.root / 'groups' / (hashed(scope) + '.json')

    def load(self, profile, scope):
        tree, rev = self.api.read(scope['node_id'], profile)
        phase = document_phase(tree)
        headings = [n for n in tree if isinstance(n, list) and n[0] == 'h2' and words(n).strip() == TITLE]
        prior = read(self.cache_path(scope))
        if not headings:
            if prior and prior.get('ledger_present'):
                raise Conflict('remote stage ledger disappeared; do not reinitialize')
            if phase not in gates().PHASES:
                raise Conflict('unknown current phase')
            ledger = {'schema': SCHEMA, 'coordinator_id': self.coordinator_id, 'scope': scope, 'initial_phase': phase, 'phase': phase,
                      'version': 0, 'operations': []}
        else:
            blocks = section(tree, TITLE)
            if len(blocks) != 1 or blocks[0][0] != 'code':
                raise Conflict('stage ledger must contain exactly one JSON code block')
            ledger = json.loads(blocks[0][1]['code'])
            self.validate(ledger, scope, phase)
            if ledger.get('coordinator_id') != self.coordinator_id:
                raise Conflict('control document belongs to another coordinator; no automatic takeover')
        if prior:
            old = prior['ledger']
            if ledger['version'] < old['version'] or ledger['initial_phase'] != old['initial_phase']:
                raise Conflict('stage history regressed or its baseline changed')
            for a, b in zip(old['operations'], ledger['operations']):
                if immutable(a) != immutable(b):
                    raise Conflict('committed stage history was changed')
        save(self.cache_path(scope), {'revision': rev, 'ledger': ledger, 'ledger_present': bool(headings)})
        return tree, rev, ledger

    @staticmethod
    def validate(ledger, scope, phase):
        g = gates()
        if ledger.get('schema') != SCHEMA or ledger.get('scope') != scope:
            raise Conflict('stage ledger schema/group/document mismatch')
        current, seen = ledger.get('initial_phase'), set()
        if current not in g.PHASES or not isinstance(ledger.get('operations'), list):
            raise Conflict('invalid stage history')
        for seq, entry in enumerate(ledger['operations'], 1):
            if (entry.get('sequence') != seq or entry.get('from_phase') != current
                    or g.TRANSITIONS.get(entry.get('command'), {}).get(current) != entry.get('to_phase')
                    or not entry.get('operation_id') or entry['operation_id'] in seen
                    or not entry.get('event_hash') or not entry.get('message_id')
                    or entry.get('status') != 'committed'):
                raise Conflict('invalid or duplicate stage transition history')
            current = entry['to_phase']; seen.add(entry['operation_id'])
            notification = entry.get('notification', {})
            if notification.get('status') not in {'pending', 'claimed', 'sending', 'done', 'needs_review'}:
                raise Conflict('invalid notification state')
        if ledger.get('version') != len(seen) or ledger.get('phase') != current or phase != current:
            raise Conflict('phase/version differs from committed stage history')

    def render(self, tree, ledger):
        tree = copy.deepcopy(tree)
        b = Builder('stage-ledger:' + hashed(ledger))
        found = []
        def visit(node):
            if not isinstance(node, list):
                return
            if node[0] == 'tr':
                cells = children(node)
                if len(cells) >= 2 and words(cells[0]).strip() == '当前阶段':
                    cell = cells[1]
                    offset = 2 if isinstance(cell[1], dict) else 1
                    cell[offset:] = [b.paragraph(ledger['phase'])]
                    found.append(node)
            for child in children(node):
                visit(child)
        for block in section(tree, '状态'):
            visit(block)
        if len(found) != 1:
            raise Conflict('expected one current phase row')
        block = ['code', {'uuid': uuid.uuid5(uuid.NAMESPACE_URL, hashed(ledger['scope'])).hex,
                          'syntax': 'json', 'code': encoded(ledger)}]
        if any(isinstance(n, list) and n[0] == 'h2' and words(n).strip() == TITLE for n in tree):
            start, end = section_range(tree, TITLE)
            tree[start:end] = [block]
        else:
            tree.extend([b.paragraph(TITLE, 'h2'), block])
        return tree

    def status(self, *, profile, conversation_id, node_id):
        scope = self.scope(profile, conversation_id, node_id)
        _, rev, ledger = self.load(profile, scope)
        return {'status': 'verified', 'revision': rev, **ledger}

    def apply(self, *, event, profile, node_id):
        scope = self.scope(profile, event['conversation_id'], node_id)
        g = gates()
        command, fingerprint = g.validate_event(event, {**scope, 'epoch': 1}, profile)
        opid = operation_id(event, scope['node_id'])
        path = self.root / 'requests' / (opid + '.json')
        prior = read(path)
        if prior and (prior['event_hash'] != fingerprint or prior['scope'] != scope or prior['profile'] != profile):
            raise Conflict('local operation identity changed')
        # Persist the original request BEFORE touching the network, including failed reads.
        request = prior or {'scope': scope, 'event': event, 'event_hash': fingerprint,
                            'profile': profile, 'status': 'prepared', 'operation_id': opid}
        save(path, request)
        for _ in range(3):
            tree, rev, ledger = self.load(profile, scope)
            existing = next((v for v in ledger['operations'] if v['operation_id'] == opid), None)
            if existing:
                if existing['event_hash'] != fingerprint:
                    raise Conflict('same message identity has different content')
                request.update(status='committed'); save(path, request)
                return {'status': 'already_committed', 'operation': existing, 'phase': ledger['phase'],
                        'version': ledger['version'], 'revision': rev}
            if request['status'] == 'unknown':
                return {'status': 'unknown', 'operation_id': opid, 'reason': 'readback cannot yet prove outcome'}
            expected = request.setdefault('expected_phase', ledger['phase'])
            save(path, request)
            if ledger['phase'] != expected or expected not in g.TRANSITIONS[command]:
                request.update(status='conflict'); save(path, request)
                raise Conflict('original command precondition changed; inspect current stage, do not reinterpret')
            entry = {'operation_id': opid, 'event_hash': fingerprint, 'message_id': event['message_id'],
                     'command': command, 'sender_user_id': event['sender_user_id'],
                     'executor_profile': (getattr(self.api, 'profile', None) or profile), 'from_phase': expected, 'to_phase': g.TRANSITIONS[command][expected],
                     'sequence': ledger['version'] + 1, 'committed_at': time.time(), 'status': 'committed',
                     'notification': {'status': 'pending', 'operation_id': opid + ':notice'}}
            updated = copy.deepcopy(ledger)
            updated['operations'].append(entry); updated.update(phase=entry['to_phase'], version=entry['sequence'])
            request.update(status='unknown', attempted_revision=rev); save(path, request)
            try:
                self.api.write(scope['node_id'], profile, self.render(tree, updated), rev)
            except Exception as exc:
                if 'revision mismatch' in str(exc) or 'unable to write to document concurrently' in str(exc):
                    request.update(status='prepared'); save(path, request)
                    continue  # Only an explicit CAS refusal proves this attempt did not write.
                request['error'] = str(exc); save(path, request)
            # Successful responses and ambiguous errors both require a remote ledger readback.
            _, after_rev, after = self.load(profile, scope)
            committed = next((v for v in after['operations'] if v['operation_id'] == opid), None)
            if committed and committed['event_hash'] == fingerprint:
                request.update(status='committed'); save(path, request)
                return {'status': 'committed', 'operation': committed, 'phase': after['phase'],
                        'version': after['version'], 'revision': after_rev}
            return {'status': 'unknown', 'operation_id': opid, 'reason': 'write outcome unresolved'}
        return {'status': 'retryable', 'operation_id': opid, 'reason': 'three CAS conflicts; retry original request'}

    def notification(self, *, profile, conversation_id, node_id, operation_id, action, token=None, receipt=None):
        """CAS-fenced follow-up: expiry permits takeover only before a send begins."""
        scope = self.scope(profile, conversation_id, node_id)
        for _ in range(3):
            tree, rev, ledger = self.load(profile, scope)
            row = next((r for r in ledger['operations'] if r['operation_id'] == operation_id), None)
            if not row:
                raise Conflict('unknown committed operation')
            n = row['notification']
            if n['status'] == 'done':
                return n
            if action == 'claim':
                if n['status'] == 'sending' or n['status'] == 'needs_review':
                    return {**n, 'action': 'reconcile_only'}
                if n['status'] == 'claimed' and n['lease_until'] > time.time():
                    return {**n, 'action': 'claimed_elsewhere'}
                n.update(status='claimed', profile=profile, token=uuid.uuid4().hex, lease_until=time.time() + 120)
            else:
                if n.get('token') != token or n.get('profile') != profile:
                    raise Conflict('notification token/account fenced')
                if action == 'begin':
                    if n['status'] != 'claimed' or n['lease_until'] <= time.time():
                        raise Conflict('claim expired or send already began; reconcile only')
                    n.update(status='sending', started_at=time.time())
                elif action == 'finish':
                    if n['status'] not in {'sending', 'needs_review'}:
                        raise Conflict('send must begin before receipt')
                    if (not receipt or receipt.get('status') != 'reconciled' or not receipt.get('message_id')
                            or receipt.get('profile') != profile or receipt.get('conversation_id') != conversation_id
                            or receipt.get('op_id') != n['operation_id']):
                        raise Conflict('require the original outbox reconciled receipt')
                    n.update(status='done', message_id=receipt['message_id'], completed_at=time.time())
                else:
                    raise ValueError('unknown notification action')
            try:
                self.api.write(scope['node_id'], profile, self.render(tree, ledger), rev)
            except Exception as exc:
                if 'revision mismatch' in str(exc) or 'unable to write to document concurrently' in str(exc):
                    continue
                # Ambiguous claim/begin must NOT release permission to send.
                _, _, current = self.load(profile, scope)
                actual = next(r for r in current['operations'] if r['operation_id'] == operation_id)['notification']
                if actual != n:
                    raise Conflict('notification CAS outcome unknown; reconcile before sending') from exc
                return actual
            _, _, current = self.load(profile, scope)
            actual = next(r for r in current['operations'] if r['operation_id'] == operation_id)['notification']
            if actual != n:
                raise Conflict('notification readback changed; no send permission')
            return actual
        raise Conflict('notification CAS contention; retry from a fresh read')


def ready_event(watch_dir, evidence_file):
    target = read(Path(watch_dir) / 'target.json')
    proof = read(evidence_file)
    profile, cid = target['profile'], target['conversation_id']
    corp, uid = profile.split(':', 1)
    if target.get('self_user_id') != uid or target.get('role') not in {'product', 'frontend', 'backend', 'qa'}:
        raise ValueError('watch identity mismatch')
    if (proof.get('source') != 'dws-doc-jsonml' or proof.get('verified') is not True
            or proof.get('profile') != profile or proof.get('conversation_id') != cid):
        raise ValueError('verified same-profile/group material readbacks required')
    names = ['00-总控', '01-需求', '02-前端方案', '03-后端方案', '04-接口契约', '05-测试与上线', '06-缺陷记录']
    docs = proof.get('documents', {})
    if any(not isinstance(docs.get(k), str) or not docs[k] for k in names) or len({docs[k] for k in names}) != 7:
        raise ValueError('seven distinct verified document nodes required')
    node = docs[names[0]]
    event = {'source': 'verified-materials', 'corp_id': corp, 'conversation_id': cid, 'node_id': node,
             'command': '__intake__', 'sender_user_id': uid, 'sender_kind': 'ai', 'documents_verified': True,
             'materials_registered': proof.get('materials_registered'), 'materials_verified': proof.get('materials_verified'),
             'material_refs': proof.get('material_refs'), 'text': '材料核实齐全，自动接入；非真人拍板'}
    event['message_id'] = 'ready-intake-' + hashed([corp, cid, node, '__intake__'])
    return event, profile, node
