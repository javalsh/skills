"""Fixed listener writer; DingTalk is the durable request/receipt transport.

No inbound port, remote credential bundle, automatic election or timeout takeover.
"""
import base64
import copy
from contextlib import contextmanager
import datetime
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

from fact_writer import Builder, Conflict, Dws, document_phase, section, section_range, words
from shared_stage import SharedStage, gates, hashed, operation_id, read, save, TITLE as LEDGER

TITLE = '监听写入绑定'
MARKER = '[req-group-relay:v1]'
NAMES = ['00-总控', '01-需求', '02-前端方案', '03-后端方案', '04-接口契约', '05-测试与上线', '06-缺陷记录']
HERE = Path(__file__).resolve().parent


def watch_scripts(wd):
    candidates = [Path(wd) / 'codex-bridge/bin', HERE.parents[1] / 'dingtalk-watch/scripts']
    cfg = read(Path(wd) / 'stage-coordination.json', {})
    if cfg.get('watch_scripts'):
        candidates.insert(0, Path(cfg['watch_scripts']))
    for path in candidates:
        if (path / 'watch_common.py').is_file() and (path / 'send-message.py').is_file():
            sys.path.insert(0, str(path))
            return path
    raise ValueError('dingtalk-watch runtime is required')


@contextmanager
def locked(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def identity(wd):
    wd = Path(wd)
    with locked(wd.parent / '.writer-identity.lock'):
        host = wd.parent / '.writer-host.json'
        if not host.exists():
            save(host, {'id': uuid.uuid4().hex})
        host_id = read(host)['id']
        path = wd / 'writer-instance.json'
        target = read(wd / 'target.json')
        scope = {k: target[k] for k in ('profile', 'conversation_id')}
        if not path.exists():
            save(path, {**scope, 'instance_id': uuid.uuid4().hex, 'host_id': host_id})
        value = read(path)
        if value.get('host_id') != host_id or any(value.get(k) != v for k, v in scope.items()):
            raise Conflict('copied/mismatched writer identity; use explicit handoff, never clone a listener')
        return value


def binding(tree):
    headings = [n for n in tree if isinstance(n, list) and n[0] == 'h2' and words(n).strip() == TITLE]
    if not headings:
        return None
    blocks = [n for n in section(tree, TITLE) if not (isinstance(n, list) and n[0] == 'p' and not words(n).strip())]
    if len(headings) != 1 or len(blocks) != 1 or blocks[0][0] != 'code':
        raise Conflict('invalid writer binding')
    value = json.loads(blocks[0][1]['code'])
    if (value.get('schema') != 1 or not re.fullmatch(r'[a-f0-9]{32}', value.get('instance_id', ''))
            or ':' not in value.get('profile', '') or not value.get('conversation_id')
            or type(value.get('generation')) is not int or value['generation'] < 1
            or value.get('document_name') not in NAMES):
        raise Conflict('invalid writer identity/scope')
    return value


def new_binding(wd, name, control=None):
    i = identity(wd)
    return {'schema': 1, 'instance_id': i['instance_id'], 'profile': i['profile'],
            'conversation_id': i['conversation_id'], 'generation': 1,
            'document_name': name, 'control_node': control}


def render_binding(tree, value):
    tree = copy.deepcopy(tree)
    block = ['code', {'uuid': hashed(['binding', value['document_name']])[:32],
                      'syntax': 'json', 'code': json.dumps(value, ensure_ascii=False, sort_keys=True)}]
    if binding(tree):
        start, end = section_range(tree, TITLE); tree[start:end] = [block]
    else:
        tree.extend([Builder('listener-binding').paragraph(TITLE, 'h2'), block])
    return tree


def coordinator_module():
    spec = importlib.util.spec_from_file_location('local_stage_executor', HERE / 'stage-coordinator.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


class OwnAccount:
    """Logical caller evidence is separate from the account doing the DWS write."""
    def __init__(self, api, profile):
        self.api, self.profile = api, profile
    def canonical(self, node, profile): return self.api.canonical(node, self.profile)
    def read(self, node, profile): return self.api.read(node, self.profile)
    def write(self, node, profile, tree, revision): return self.api.write(node, self.profile, tree, revision)


class DingTalkTransport:
    def __init__(self, wd, api):
        self.wd, self.api = Path(wd), api
        self.scripts = watch_scripts(wd)
        self.target = read(self.wd / 'target.json')
        self.members_cache = {}
        self.member_rows = None

    def messages(self):
        from watch_common import load_ndjson
        return load_ndjson(str(self.wd / 'transcript.ndjson'))

    def member(self, profile):
        if profile in self.members_cache:
            return self.members_cache[profile]
        corp, uid = profile.split(':', 1)
        if corp != self.target['profile'].split(':')[0]:
            raise Conflict('cross-corporation request')
        data = self.member_rows or self.api.call(['chat', '+chat-members-list', '--conversation-id', self.target['conversation_id'],
                                                '--member-types', 'user'], self.target['profile'])
        if data.get('complete') is not True:
            raise RuntimeError('complete group membership required')
        self.member_rows = data
        matches = []
        for member in data.get('users', []):
            if member.get('userId') == uid:
                matches.append(member)
            elif not member.get('userId'):
                found = self.api.call(['contact', 'user', 'search', '--query', member['name']], self.target['profile'])
                if any(p.get('userId') == uid and p.get('openDingTalkId') == member.get('openDingtalkId')
                       for p in found.get('result', [])):
                    matches.append(member)
        if len(matches) != 1:
            raise Conflict('request account is not a uniquely verified group member')
        self.members_cache[profile] = matches[0]
        return matches[0]

    def authenticate(self, row, profile):
        return row.get('sender_open_dingtalk_id') == self.member(profile)['openDingtalkId']

    def role(self, profile):
        if profile == self.target['profile']:
            return self.target['role']
        from ai_policy import roster
        person = self.member(profile)
        value = roster(self.target, self.messages()).get(person['openDingtalkId'], {})
        if value.get('status') != '已上线':
            raise RuntimeError('verified current role announcement required')
        return {'产品': 'product', '前端': 'frontend', '后端': 'backend', '测试': 'qa'}.get(value.get('role'))

    def verify_event(self, event, profile):
        # Never promote an AI relay itself to a human gate. Locate the original
        # server-delivered message and query its addressed account in OUR view.
        from watch_common import at_index_ids, parse_stamp, iso, fetch_messages
        matches = [r for r in self.messages() if r.get('message_id') == event['message_id']]
        proof_path = self.wd / 'stage-cache/original-messages' / (hashed(event['message_id']) + '.json')
        cached = read(proof_path)
        if not matches and cached and cached.get('profile') == self.target['profile']:
            matches = [cached['message']]
        if not matches and parse_stamp(event.get('create_time')):
            since = (parse_stamp(event['create_time']) - datetime.timedelta(seconds=1)).strftime('%Y-%m-%d %H:%M:%S')
            rows = fetch_messages(self.target, since=since)
            hits = [r for r in rows if r['messageId'] == event['message_id']
                    and r.get('conversationId', self.target['conversation_id']) == self.target['conversation_id']]
            if len(hits) == 1:
                row = hits[0]
                matches = [{'message_id': row['messageId'], 'content': row.get('text'),
                            'sender_open_dingtalk_id': row.get('senderId'), 'create_time': row['createTime']}]
                save(proof_path, {'profile': self.target['profile'], 'message': matches[0]})
        if not matches:
            raise RuntimeError('original message not yet backfilled')
        original = matches[0]
        sender = self.member(event['corp_id'] + ':' + event['sender_user_id'])
        if (original.get('content') != event['text'] or original.get('outbox')
                or original.get('sender_open_dingtalk_id') != sender['openDingtalkId']
                or gates().AI_LINE.match(event['text'].lstrip())):
            raise Conflict('original human message verification failed')
        recipient = self.member(profile)
        own_prefix = (event['sender_user_id'] == profile.split(':')[1]
                      and gates().self_addressed(event['text'], recipient['name']))
        if not own_prefix:
            stamp = parse_stamp(original.get('create_time'))
            if not stamp:
                raise RuntimeError('original message timestamp unavailable')
            query = dict(self.target, self_open_id=recipient['openDingtalkId'])
            ids = at_index_ids(query, iso(stamp - datetime.timedelta(seconds=1)),
                               iso(stamp + datetime.timedelta(seconds=1)), max_pages=100, require_complete=True)
            if event['message_id'] not in ids:
                raise RuntimeError('original true mention not yet verified in server index')
        gates().validate_event(event, {'corp_id': event['corp_id'], 'conversation_id': self.target['conversation_id'],
                                      'node_id': event.get('node_id'), 'epoch': 1}, profile)

    def send(self, opid, payload):
        encoded = base64.b64encode(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).decode()
        if len(encoded) > 16000:
            raise ValueError('relay exceeds 16000 characters; split document changes into scoped operations')
        spec = importlib.util.spec_from_file_location('listener_relay_outbox', self.scripts / 'send-message.py')
        outbox = importlib.util.module_from_spec(spec); spec.loader.exec_module(outbox)
        label = self.target.get('role_label') or {'product': '产品', 'frontend': '前端', 'backend': '后端', 'qa': '测试'}[self.target['role']]
        text = f'[{self.target["self_name"]}的AI·{label}]\n协作写入凭据（后台处理）\n{MARKER}\n{encoded}'
        path = Path(outbox.operation_path(str(self.wd), opid))
        # Unknown/accepted sends are read back, never issued under a new ID.
        old = read(path, {})
        if old.get('status') in ('sending', 'accepted', 'unknown', 'reconciled'):
            return outbox.send_message(str(self.wd), opid, reconcile_only=True)
        return outbox.send_message(str(self.wd), opid, text, [], origin_operation=opid)


def envelopes(messages):
    for row in messages:
        text = row.get('content', '')
        if not gates().AI_LINE.match(text.lstrip()) or text.count(MARKER) != 1:
            continue
        try:
            match = re.search(re.escape(MARKER) + r'\s+([A-Za-z0-9+/=]+)(?:\s|$)', text)
            if not match:
                continue
            line = match[1]
            if len(line) > 16000:
                continue
            value = json.loads(base64.b64decode(line, validate=True))
            if isinstance(value, dict):
                yield row, value
        except (ValueError, IndexError, KeyError):
            continue


class ListenerStage:
    def __init__(self, wd, api=None, transport=None):
        self.wd = Path(wd).resolve(); self.target = read(self.wd / 'target.json')
        self.root = self.wd / 'stage-cache'
        self.api = api or Dws()
        self.transport = transport or DingTalkTransport(self.wd, self.api)
        self.identity = identity(self.wd)

    def locate(self, node):
        node = self.api.canonical(node, self.target['profile'])
        tree, _ = self.api.read(node, self.target['profile']); bound = binding(tree)
        if not bound:
            raise Conflict('writer_unbound: this source has no listener writer binding section (likely created '
                           'by an older toolchain). Follow listener-coordination.md 首次绑定 for the one-time '
                           'binding first: upgrade the legacy instance or have a human confirm real retirement '
                           'evidence, then run listener-binding.py bind-existing; shared writes and stage '
                           'advancement wait until then')
        if (bound['conversation_id'] != self.target['conversation_id']
                or bound['profile'].split(':')[0] != self.target['profile'].split(':')[0]):
            raise Conflict('writer binding belongs to another group')
        control = bound.get('control_node') or node
        control_tree, _ = self.api.read(control, self.target['profile']); primary = binding(control_tree)
        if not primary or any(primary[k] != bound[k] for k in ('instance_id', 'profile', 'conversation_id', 'generation')):
            raise Conflict('document binding migration/handoff incomplete')
        manifest = primary.get('documents', {})
        if (primary['document_name'] != NAMES[0] or set(manifest) != set(NAMES)
                or len(set(manifest.values())) != 7 or manifest[NAMES[0]] != control
                or manifest.get(bound['document_name']) != node):
            raise Conflict('document is outside the bound seven-document manifest')
        return node, control, bound

    def is_owner(self, bound):
        return (bound['instance_id'] == self.identity['instance_id'] and bound['profile'] == self.target['profile']
                and not (self.wd / 'writer-retired.json').exists()
                and all(read(self.wd / name, {}).get('status') != 'applying'
                        for name in ('writer-adoption.json', 'writer-binding-setup.json')))

    def status(self, *, profile, conversation_id, node_id):
        self.check_scope(profile, conversation_id)
        _, node, bound = self.locate(node_id)
        stage = SharedStage(self.root / 'observed', self.api, 'listener:' + bound['instance_id'])
        value = stage.status(profile=profile, conversation_id=conversation_id, node_id=node)
        value.update(writer=bound, is_writer=self.is_owner(bound))
        return value

    def check_scope(self, profile, cid):
        if profile != self.target['profile'] or cid != self.target['conversation_id']:
            raise Conflict('listener identity/group mismatch')

    def payload(self, action, values, bound):
        op = (operation_id(values['event'], values['node_id']) if action == 'apply'
              else values['operation']['operation_id'])
        key = 'relay-' + hashed([self.target['conversation_id'], self.target['profile'], action, op])
        return {'kind': 'request', 'request_id': key, 'profile': self.target['profile'],
                'binding': bound, 'action': action, 'values': values}

    def submit(self, action, values, node):
        _, control, bound = self.locate(node)
        if action == 'apply':
            values = {**values, 'node_id': control}
        payload = self.payload(action, values, bound)
        key = payload['request_id']; path = self.root / 'relay-requests' / (key + '.json')
        with locked(self.wd / '.relay-submit.lock'):
            old = read(path)
            if action == 'apply':
                values = dict(values)
                values['expected_phase'] = (old['payload']['values']['expected_phase'] if old else
                    values.get('expected_phase') or self.status(profile=self.target['profile'],
                    conversation_id=bound['conversation_id'], node_id=control)['phase'])
                payload['values'] = values
            if old and (old['payload']['values'] != values or old['payload']['action'] != action):
                raise Conflict('same request ID with different original operation')
            state = old or {'payload': payload, 'status': 'pending', 'created_at': time.time()}
            state['payload'] = payload; save(path, state)
            if state['status'] in ('done', 'committed', 'already_committed', 'conflict'):
                return state['result']
            if (self.wd / 'stop-requested.json').exists():
                raise RuntimeError('listener stopped; original request retained without sending')
            if self.is_owner(bound):
                result = self.execute(payload)
                self.record_result(path, state, result)
                return result
            send_id = key + ':g' + str(bound['generation'])
            receipt = self.transport.send(send_id, payload)
            state.update(status='waiting_writer', transport_status=receipt.get('status')); save(path, state)
            return {'status': 'waiting_writer', 'request_id': key, 'writer': bound,
                    'reason': 'durable request queued; no timeout takeover'}

    def apply(self, *, event, profile, node_id):
        self.check_scope(profile, event['conversation_id'])
        gates().validate_event(event, {'corp_id': profile.split(':')[0], 'conversation_id': event['conversation_id'],
                                      'node_id': node_id, 'epoch': 1}, profile)
        return self.submit('apply', {'event': event, 'node_id': node_id}, node_id)

    def write_document(self, operation):
        self.check_scope(operation['profile'], self.target['conversation_id'])
        return self.submit('write-document', {'operation': operation}, operation['target'])

    def document_status(self, operation):
        key = self.payload('write-document', {'operation': operation}, {})['request_id']
        path = self.root / 'relay-requests' / (key + '.json')
        old = read(path)
        if not old or old['payload']['values'] != {'operation': operation}:
            raise Conflict('original document request required; no implicit replay')
        return old.get('result') or {'status': 'waiting_writer', 'request_id': key}

    def handover(self, *, event, profile, node_id):
        """Group-command writer handover; the verified human 口令 authorizes the cutover.

        The binding-section generation fences a returning writer server-side;
        no heartbeat or offline detection is ever trusted as stop evidence.
        """
        self.check_scope(profile, self.target['conversation_id'])
        node = self.api.canonical(node_id, self.target['profile'])
        self.transport.verify_event(event, profile)
        reason = gates().handover_command(event['text'])
        if not reason:
            raise Conflict('handover requires the literal /更换写者 command plus a nonempty reason')
        tree, _ = self.api.read(node, self.target['profile'])
        bound = binding(tree)
        if not bound:
            raise Conflict('no writer binding exists; complete the explicit existing-group migration first')
        documents = bound.get('documents', {})
        if (set(documents) != set(NAMES) or len(set(documents.values())) != 7
                or documents.get(NAMES[0]) != node):
            raise Conflict('seven-document manifest must be complete and rooted at the control document')
        if (bound['instance_id'] == self.identity['instance_id']
                and bound.get('last_handover', {}).get('message_id') != event.get('message_id')):
            raise Conflict('this listener is already the bound writer; hand over by addressing another AI')
        spec = importlib.util.spec_from_file_location('listener_binding', HERE / 'listener-binding.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        command = {k: event[k] for k in ('message_id', 'sender_user_id', 'text', 'create_time') if k in event}
        evidence = {'all_previous_writers_stopped': True, 'unknown_operations_reconciled': True,
                    'reason': reason}
        result = module.bind_existing(self.wd, documents, evidence, self.api,
                                      source_instance=bound['instance_id'], command_evidence=command)
        return {'status': result['status'], 'writer_instance': result.get('writer_instance'),
                'generation': result.get('generation'), 'reason': reason,
                'already_handed_over': bool(result.get('already_handed_over'))}

    @staticmethod
    def record_result(path, state, result):
        state.update(result=result, status=result['status']); save(path, state)

    def verify_intake(self, event, node):
        tree, _ = self.api.read(node, self.target['profile']); bound = binding(tree)
        documents = bound.get('documents', {})
        if set(documents) != set(NAMES):
            raise RuntimeError('seven-document registration is not complete')
        for name, child in documents.items():
            _, control, doc_binding = self.locate(child)
            if control != node or doc_binding['document_name'] != name:
                raise Conflict('intake document scope mismatch')
        requirements, _ = self.api.read(documents['01-需求'], self.target['profile'])
        content = json.dumps(section(requirements, '需求文档'), ensure_ascii=False)
        if not event.get('material_refs') or any(url not in content for url in event['material_refs']):
            raise Conflict('intake materials are not registered in the verified source')

    def execute(self, payload):
        values, action, profile = payload['values'], payload['action'], payload['profile']
        if profile.split(':')[0] != self.target['profile'].split(':')[0]:
            raise Conflict('cross-corporation operation')
        node = values['node_id'] if action in ('apply', 'notification') else values['operation']['target']
        with locked(self.wd / '.listener-writer.lock'):
            node, control, bound = self.locate(node)
            if not self.is_owner(bound) or any(payload['binding'].get(k) != bound[k]
                    for k in ('instance_id', 'profile', 'conversation_id', 'generation')):
                raise Conflict('writer is retired, changed or on another device')
            if (self.wd / 'stop-requested.json').exists():
                raise RuntimeError('writer stopped; retain request until explicit restart')
            if action == 'apply':
                event = values['event']
                if event.get('source') == 'verified-materials':
                    self.verify_intake(event, control)
                else:
                    self.transport.verify_event(event, profile)
                current = SharedStage(self.root / 'execution-observed', self.api,
                                      'listener:' + bound['instance_id']).status(
                    profile=self.target['profile'], conversation_id=bound['conversation_id'], node_id=control)
                if (not any(r['operation_id'] == operation_id(event, control) for r in current['operations'])
                        and current['phase'] != values['expected_phase']):
                    raise Conflict('original request phase changed; do not reinterpret an old command')
            elif action == 'write-document':
                role = self.transport.role(profile)
                allowed = {'01-需求': {'product'}, '02-前端方案': {'frontend'}, '03-后端方案': {'backend'},
                           '05-测试与上线': {'product', 'frontend', 'backend', 'qa'},
                           '06-缺陷记录': {'qa'}}
                material_only = (bound['document_name'] == '01-需求' and role in {'product', 'frontend', 'backend', 'qa'}
                                 and all(c.get('section') == '需求文档' for c in values['operation']['changes']))
                if not material_only and role not in allowed.get(bound['document_name'], {'product', 'frontend', 'backend'}):
                    raise Conflict('role cannot write this fact-source document')
                if any(c.get('section') in {'状态', LEDGER, TITLE} for c in values['operation']['changes']):
                    raise Conflict('reserved metadata requires the stage/binding adapter')
            elif action != 'notification':
                raise Conflict('unsupported relay action')
            module = coordinator_module()
            root = self.wd / 'writer-coordinator'
            root.mkdir(exist_ok=True)
            identity_path = root / 'identity.json'
            expected = 'listener:' + bound['instance_id']
            if not identity_path.exists():
                save(identity_path, {'coordinator_id': expected})
            if read(identity_path)['coordinator_id'] != expected:
                raise Conflict('writer execution journal identity mismatch')
            config = {'clients': {'local': {'profile': profile, 'conversation_ids': [bound['conversation_id']]}}}
            executor = module.Coordinator(root, config, OwnAccount(self.api, self.target['profile']))
            try:
                if not executor.api.reconcile(node):
                    return {'status': 'unknown', 'reason': 'original remote write unresolved; later writes fenced'}
                if action == 'write-document':
                    registry = read(root / 'documents.json', {})
                    registry[node] = {'corp_id': profile.split(':')[0], 'conversation_id': bound['conversation_id']}
                    save(root / 'documents.json', registry)
                    op = copy.deepcopy(values['operation'])
                    # Document action IDs are scoped to their original account.
                    op['operation_id'] = 'document-' + hashed([profile, node, op['operation_id']])
                    result = executor.execute('local', action, profile, {'operation': op})
                    return {**result, 'execution_operation_id': result.get('operation_id'),
                            'operation_id': values['operation']['operation_id']}
                return executor.execute('local', action, profile, {k: values[k] for k in ('event', 'node_id')} if action == 'apply'
                                        else {**values, 'conversation_id': bound['conversation_id']})
            finally:
                executor.close()

    def notification(self, *, profile, **values):
        self.check_scope(profile, values['conversation_id'])
        _, _, bound = self.locate(values['node_id'])
        if not self.is_owner(bound):
            return {'status': 'pending', 'action': 'claimed_elsewhere'}
        return self.execute({'profile': profile, 'binding': bound, 'action': 'notification', 'values': values})

    def pump(self, node):
        """Only script work; ordinary transport envelopes never wake a model."""
        if (self.wd / 'stop-requested.json').exists():
            return []
        _, control, primary = self.locate(node)
        jobs = []
        with locked(self.wd / '.relay-pump.lock'):
            for row, payload in envelopes(self.transport.messages()):
                kind = payload.get('kind'); key = payload.get('request_id', '')
                if not isinstance(key, str) or not re.fullmatch(r'relay-[a-f0-9]{64}', key):
                    continue
                try:
                    if kind == 'request' and self.is_owner(primary):
                        if payload.get('action') not in ('apply', 'write-document'):
                            continue
                        bound = payload.get('binding', {})
                        if any(bound.get(k) != primary[k] for k in ('instance_id', 'profile', 'conversation_id', 'generation')):
                            continue
                        path = self.root / 'relay-inbox' / (key + '.json')
                        previous = read(path)
                        if (previous and previous.get('receipt_generation') == primary['generation']
                                and previous.get('status') in ('done', 'committed', 'already_committed', 'conflict')
                                and previous.get('values') == payload.get('values')):
                            continue  # Already authenticated, committed and delivered; no repeated DWS calls.
                        if not self.transport.authenticate(row, payload['profile']):
                            continue
                        # payload() uses local profile; recompute requester-scoped ID.
                        op = operation_id(payload['values']['event'], payload['values']['node_id']) if payload['action'] == 'apply' else payload['values']['operation']['operation_id']
                        if key != 'relay-' + hashed([primary['conversation_id'], payload['profile'], payload['action'], op]):
                            raise Conflict('relay identity mismatch')
                        if previous and previous['values'] != payload['values']:
                            raise Conflict('relay original operation changed')
                        if previous and previous.get('status') in ('done', 'committed', 'already_committed', 'conflict'):
                            result = previous['result']
                        else:
                            save(path, {'values': payload['values'], 'status': 'pending'})
                            try:
                                result = self.execute(payload)
                            except Conflict as exc:
                                result = {'status': 'conflict', 'error': str(exc)}
                            save(path, {'values': payload['values'], 'status': result['status'], 'result': result})
                        response = {'kind': 'receipt', 'request_id': key, 'binding': primary,
                                    'request_hash': hashed(payload['values']), 'result': result}
                        delivered = self.transport.send(key + ':receipt:' + str(primary['generation']) + ':' + hashed(result), response)
                        if delivered.get('status') == 'reconciled':
                            current = read(path); current['receipt_generation'] = primary['generation']; save(path, current)
                    elif kind == 'receipt':
                        bound = payload.get('binding', {})
                        if any(bound.get(k) != primary[k] for k in ('instance_id', 'profile', 'conversation_id', 'generation')):
                            continue
                        path = self.root / 'relay-requests' / (key + '.json'); state = read(path)
                        if not state or payload.get('request_hash') != hashed(state['payload']['values']):
                            continue
                        if state['status'] in ('done', 'committed', 'already_committed', 'conflict'):
                            continue
                        if not self.transport.authenticate(row, primary['profile']):
                            continue
                        result = payload['result']
                        if result.get('status') in ('committed', 'already_committed'):
                            observed = self.status(profile=self.target['profile'], conversation_id=primary['conversation_id'], node_id=control)
                            opid = operation_id(state['payload']['values']['event'], control)
                            if not any(r['operation_id'] == opid for r in observed['operations']):
                                raise RuntimeError('receipt is ahead of verified document state')
                        self.record_result(path, state, result)
                        jobs.append({'key': key + ':' + result['status'], 'request_id': key, 'outcome': result})
                except (RuntimeError, ValueError, KeyError, TypeError, AttributeError) as exc:
                    # Preserve the source envelope; retry only against original
                    # journals. A broken request cannot block other groups/jobs.
                    error_path = self.root / 'relay-errors' / (key + '.json')
                    error = read(error_path, {})
                    error.update(error=str(exc), at=time.time(), checks=error.get('checks', 0) + 1)
                    save(error_path, error)
                    if error['checks'] >= 3:
                        jobs.append({'key': key + ':relay-review', 'status': 'needs_review', 'reason': str(exc)})
            for path in (self.root / 'relay-requests').glob('*.json'):
                state = read(path)
                if state['status'] in ('pending', 'waiting_writer', 'unknown', 'retryable'):
                    payload = state['payload']
                    try:
                        outcome = self.submit(payload['action'], payload['values'],
                                    payload['values'].get('node_id') or payload['values']['operation']['target'])
                        if outcome['status'] != state['status']:
                            jobs.append({'key': path.stem + ':' + outcome['status'], 'request_id': path.stem, 'outcome': outcome})
                        if outcome['status'] in ('unknown', 'waiting_writer'):
                            current = read(path)
                            current['recovery_checks'] = current.get('recovery_checks', 0) + 1
                            save(path, current)
                            if current['recovery_checks'] >= 3:
                                jobs.append({'key': path.stem + ':waiting', 'status': outcome['status'],
                                             'reason': outcome.get('reason', 'original result still unconfirmed')})
                    except (RuntimeError, ValueError) as exc:
                        jobs.append({'key': path.stem + ':waiting', 'status': 'waiting_writer', 'reason': str(exc)})
        return jobs


def client_for_operation(operation, api=None):
    """Resolve one local watch; never silently route an unbound fact document."""
    root = Path(os.environ.get('DINGTALK_WATCH_ROOT', '~/.dingtalk-watch')).expanduser()
    matches = []
    api = api or Dws()
    tree, _ = api.read(operation['target'], operation['profile']); bound = binding(tree)
    if not bound:
        raise Conflict('fact source has no listener binding; complete the explicit existing-group migration')
    for path in root.glob('*/target.json'):
        target = read(path)
        if target.get('profile') == operation['profile'] and target.get('conversation_id') == bound['conversation_id']:
            matches.append(path.parent)
    if len(matches) != 1:
        raise Conflict('require exactly one matching local listener for this fact source')
    return ListenerStage(matches[0], api)
