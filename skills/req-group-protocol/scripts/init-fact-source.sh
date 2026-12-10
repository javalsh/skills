#!/usr/bin/env bash
# One durable initialization per (workspace, root folder, conversation), across local profiles.
# Usage: init-fact-source.sh GROUP CID SELF ROLE [--profile P] [--root URL] [--watch-dir DIR] [--materials-file JSON] [--requirement-url URL ...]
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$HERE" "$@" <<'PY'
import argparse
import datetime as dt
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

HERE = Path(sys.argv.pop(1))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path.home() / '.zhaopin'))
from team_config import cfg
from fact_writer import section, Conflict
NAMES = ['00-总控', '01-需求', '02-前端方案', '03-后端方案', '04-接口契约', '05-测试与上线', '06-缺陷记录']
TZ = dt.timezone(dt.timedelta(hours=8))

class Failure(Exception):
    def __init__(self, message, rejected=False):
        super().__init__(message)
        self.rejected = rejected

def stamp(value):
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=TZ)
    except (ValueError, TypeError):
        return None

def atomic(path, value):
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.' + path.name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            json.dump(value, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        directory = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def main():
    parser = argparse.ArgumentParser()
    for name in ('group', 'cid', 'self_name', 'role'):
        parser.add_argument(name)
    parser.add_argument('--profile', default='')
    parser.add_argument('--root', default='', help='Fact-source root folder URL; defaults to unified config req_group_protocol.fact_source_root_node')
    parser.add_argument('--watch-dir')
    parser.add_argument('--materials-file', help='JSON: materials[{name,url,summary,source}], gaps[string]')
    parser.add_argument('--requirement-url', action='append', default=[], help='Send each supplied requirement URL as a separate pinned message')
    parser.add_argument('--prepare-only', action='store_true', help='Create and verify documents without sending or pinning messages')
    parser.add_argument('--requirements-first', action='store_true', help='Publish requirement links before the fact-source link')
    args = parser.parse_args()
    args.root = args.root or 'https://alidocs.dingtalk.com/i/nodes/' + cfg('req_group_protocol.fact_source_root_node')
    args.requirement_url = list(dict.fromkeys(args.requirement_url))
    if any(not re.fullmatch(r'https?://[^\s<>]+', u) for u in args.requirement_url):
        raise Failure('requirement-url must be one complete HTTP(S) URL')
    if args.requirement_url and (not args.watch_dir or args.role not in ('product', '产品')):
        raise Failure('requirement-url requires product role and --watch-dir')
    seed = None
    if args.materials_file:
        seed = json.loads(Path(args.materials_file).read_text(encoding='utf-8'))
        if not isinstance(seed, dict) or not isinstance(seed.get('materials'), list) or not seed['materials']:
            raise Failure('materials-file must contain a nonempty materials array')
        for item in seed['materials']:
            if (not isinstance(item, dict) or not isinstance(item.get('name'), str) or not item['name'].strip()
                    or not isinstance(item.get('url'), str) or not re.fullmatch(r'https?://[^\s<>]+', item['url'])
                    or any(not isinstance(item.get(k, ''), str) for k in ('summary', 'source'))):
                raise Failure('each material requires name, HTTP(S) url and text summary/source')
        if not isinstance(seed.get('gaps', []), list) or any(not isinstance(g, str) for g in seed.get('gaps', [])):
            raise Failure('gaps must be an array of strings')
    args.role = {'product': '产品', 'frontend': '前端', 'backend': '后端', 'qa': '测试'}.get(args.role, args.role)
    if args.role not in ('产品', '前端', '后端', '测试'):
        raise Failure('role must be 产品/前端/后端/测试 (or product/frontend/backend/qa)')
    if '/i/p/' in args.root:
        raise Failure('root short link must first be resolved to its full node URL')
    templates = HERE.parent / 'assets' / 'fact-source'
    for name in NAMES:
        if not (templates / (name + '.md')).is_file():
            raise Failure('missing template: ' + name)
    profile = args.profile
    target = None
    wrapper = HERE.parents[1] / 'dingtalk-watch' / 'scripts' / 'send-message.py'
    if args.watch_dir:
        args.watch_dir = str(Path(args.watch_dir).resolve())
        target = json.loads((Path(args.watch_dir) / 'target.json').read_text(encoding='utf-8'))
        profile = profile or target['profile']
        if (target.get('profile') != profile or target.get('conversation_id') != args.cid
                or target.get('self_name') != args.self_name or target.get('role_label') != args.role):
            raise Failure('watch profile/CID/sender/role does not match initialization')
        if not wrapper.is_file():
            raise Failure('dingtalk-watch send-message.py dependency is missing')

    def call(command):
        cmd = ['dws'] + command + ['--format', 'json']
        if profile:
            cmd += ['--profile', profile]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            response = json.loads(result.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            raise Failure('dws response unknown: ' + str(exc)) from exc
        if not isinstance(response, dict):
            raise Failure('dws response must be an object')
        if (result.returncode or response.get('error') or response.get('ok') is False
                or response.get('success') is False or response.get('errorCode')):
            error = response.get('error') or {}
            category = error.get('category', '') if isinstance(error, dict) else ''
            # Only an explicit pre-operation rejection permits a new attempt.
            rejected = category in ('validation', 'authentication', 'authorization', 'permission')
            raise Failure('dws command failed: ' + json.dumps(response, ensure_ascii=False), rejected)
        return response

    if target:
        sender = target.get('self_open_id')
    else:
        listing = call(['profile', 'list'])
        profile = profile or listing.get('currentProfile')
        matches = [p for p in listing.get('profiles', []) if p.get('profile') == profile]
        if len(matches) != 1 or matches[0].get('status') != 'active' or matches[0].get('userName') != args.self_name:
            raise Failure('active profile does not uniquely match self_name')
        if ':' not in matches[0].get('profile', ''):
            raise Failure('profile is not the full corpId:userId format; bindings written with it fail identity '
                          'checks. Run: dws auth login --profile ' + matches[0].get('profile', '').split(':')[0])
        users = call(['contact', 'user', 'search', '--query', args.self_name]).get('result', [])
        ids = {u.get('openDingTalkId') for u in users if u.get('userId') == matches[0].get('userId')}
        ids.discard(None)
        if len(ids) != 1:
            raise Failure('cannot uniquely resolve profile-scoped self openDingTalkId')
        sender = ids.pop()
    if not sender or not profile:
        raise Failure('resolved profile and sender are required')

    root = call(['doc', 'info', '--node', args.root])
    workspace, root_id = root.get('workspaceId'), root.get('nodeId')
    if root.get('nodeType') != 'folder' or not workspace or not root_id:
        raise Failure('root must resolve to an accessible wiki folder with workspaceId/nodeId')
    key = hashlib.sha256(json.dumps([workspace, root_id, args.cid], ensure_ascii=False).encode()).hexdigest()
    state_dir = Path(os.environ.get('DINGTALK_FACT_SOURCE_ROOT', '~/.dingtalk-fact-source')).expanduser() / 'init'
    state_dir.mkdir(parents=True, exist_ok=True)
    state_path = state_dir / (key + '.json')

    def pages(command, field, cursor_key):
        rows, cursor, seen = [], '', set()
        for _ in range(500):
            response = call(command + (['--cursor', cursor] if cursor else []))
            if (not isinstance(response.get(field), list) or response.get('partial')
                    or response.get('failedCount', 0) or response.get('failures')
                    or response.get('complete') is False):
                raise Failure('incomplete ' + field + ' listing; no create/send/pin decision made')
            if any(not isinstance(row, dict) for row in response[field]):
                raise Failure('malformed entry in ' + field + ' listing')
            rows.extend(response[field])
            next_cursor = response.get(cursor_key) or ''
            more = response.get('hasMore')
            if more is False:
                return rows
            if not next_cursor:
                # wiki node list has a hasMore contract; pins use nextCursor.
                if more is True or (field == 'nodes' and more is not False):
                    raise Failure('pagination completeness unknown: ' + field)
                return rows
            if next_cursor in seen:
                raise Failure('pagination cursor repeated: ' + field)
            seen.add(next_cursor)
            cursor = next_cursor
        raise Failure('pagination limit exceeded: ' + field)

    def nodes(folder):
        return pages(['wiki', 'node', 'list', '--workspace', workspace, '--folder', folder, '--limit', '50'], 'nodes', 'nextPageToken')

    def unique(rows, name, kind):
        hits = {}
        for node in rows:
            if node.get('name') == name and node.get('nodeType') == kind:
                if not node.get('nodeId'):
                    raise Failure('matching node has no nodeId: ' + name)
                hits[node['nodeId']] = node
        if len(hits) > 1:
            raise Failure('multiple same-name ' + kind + ' nodes; choose explicitly before initialization: ' + name)
        return next(iter(hits.values()), None)

    def url(node):
        if not node or not node.get('docUrl'):
            raise Failure('node has no full docUrl; do not synthesize or strip query parameters')
        return node['docUrl']

    with (state_dir / (key + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {
            'group': args.group, 'cid': args.cid, 'workspace': workspace, 'root_id': root_id, 'operations': {}}
        if state['group'] != args.group:
            raise Failure('CID already initialized under another group name; reconcile rename explicitly')
        save = lambda: atomic(state_path, state)
        save()

        def record_existing(name, node):
            state['operations'][name] = {'status': 'done', 'node_id': node['nodeId'], 'url': url(node)}
            save()
            return node

        def create(name, command):
            old = state['operations'].get(name, {})
            if old.get('status') in ('pending', 'unknown', 'done'):
                raise Failure('previous create outcome unresolved but node not visible; do not recreate: ' + name)
            state['operations'][name] = {'status': 'pending', 'profile': profile}
            save()
            try:
                response = call(command)
            except Failure as exc:
                state['operations'][name].update(status='rejected' if exc.rejected else 'unknown', error=str(exc))
                save()
                raise
            state['operations'][name].update(status='done', response=response)
            save()
            return response.get('serverResponse', response)

        folder = unique(nodes(root_id), args.group, 'folder')
        created = folder is None
        if folder is None:
            if args.watch_dir:
                from listener_stage import identity
                state.setdefault('writer_instance', identity(args.watch_dir))
                save()
            folder = create('folder', ['wiki', 'node', 'create', '--workspace', workspace, '--folder', root_id,
                                       '--name', args.group, '--type', 'folder', '--yes'])
            if not folder.get('nodeId') or not folder.get('docUrl'):
                folder = unique(nodes(root_id), args.group, 'folder')
        if not folder:
            raise Failure('created folder not yet visible; retry only reconciliation')
        folder = record_existing('folder', folder)
        folder_id, folder_url = folder['nodeId'], url(folder)
        with tempfile.TemporaryDirectory() as temp:
            for name in NAMES:
                child = unique(nodes(folder_id), name, 'file')
                if child:
                    record_existing(name, child)
                    continue
                body = (templates / (name + '.md')).read_text(encoding='utf-8')
                body = body.replace('（需求群名）', args.group).replace('{{事实源目录链接}}', folder_url)
                if state.get('writer_instance'):
                    from listener_stage import identity, new_binding, TITLE as BINDING_TITLE
                    if not args.watch_dir or identity(args.watch_dir) != state['writer_instance']:
                        raise Failure('resume source creation on its original listener; do not create a second writer')
                    control = None if name == NAMES[0] else state['operations'][NAMES[0]]['node_id']
                    body += '\n\n## ' + BINDING_TITLE + '\n\n```json\n' + json.dumps(
                        new_binding(args.watch_dir, name, control), ensure_ascii=False, sort_keys=True) + '\n```\n'
                if name == '00-总控':
                    now = dt.datetime.now(TZ).strftime('%Y-%m-%d %H:%M')
                    body = body.replace('| | | | 创建事实源 | | |',
                                        f'| {now} | 全部 | — | 创建事实源 | {args.self_name}的AI·{args.role} | |')
                    body = body.replace('| 角色 | 本人 | 首次上线 |\n|---|---|---|\n| | | |',
                                        f'| 角色 | 本人 | 首次上线 |\n|---|---|---|\n| {args.role} | {args.self_name} | {now} |')
                if name == '01-需求' and seed:
                    def cell(value):
                        return value.replace('|', '\\|').replace('\r', ' ').replace('\n', ' ')
                    rows = '\n'.join('| ' + ' | '.join(cell(m.get(k, '')) for k in ('name', 'url', 'summary', 'source')) + ' |'
                                     for m in seed['materials'])
                    body = body.replace('| PRD | | | 产品真人钉住 |\n| UI 稿 | | | |\n| 评审纪要 | | | |', rows)
                    gaps = '\n'.join('- [ ] ' + cell(g) for g in seed.get('gaps', [])) or '本次预读未登记缺口；后续发现的问题按产品协议补充。'
                    body = body.replace('- [ ] 缺口 1\n- [ ] 缺口 2', gaps)
                body_file = Path(temp) / (name + '.md')
                body_file.write_text(body, encoding='utf-8')
                create(name, ['doc', 'create', '--folder', folder_id, '--name', name, '--content-file', str(body_file), '--yes'])
                child = unique(nodes(folder_id), name, 'file')
                if not child:
                    raise Failure('created document not yet visible; retry only reconciliation: ' + name)
                record_existing(name, child)
        all_docs = nodes(folder_id)
        docs = {name: url(unique(all_docs, name, 'file')) for name in NAMES}
        # Existing names alone do not prove that doc create populated content.
        for name in NAMES:
            content = call(['doc', 'read', '--node', docs[name], '--content-format', 'jsonml'])
            tree = content.get('jsonml')
            if not isinstance(tree, list) or not tree or tree[0] != 'root':
                raise Failure('document content readback failed: ' + name)
            template = (templates / (name + '.md')).read_text(encoding='utf-8')
            for title in re.findall(r'^## (.+)$', template, flags=re.M):
                section(tree, title)
            if name == '01-需求' and seed:
                registered = json.dumps(section(tree, '需求文档'), ensure_ascii=False)
                if any(m['url'] not in registered for m in seed['materials']):
                    raise Failure('material seed not present in existing 01-需求; use fact_writer to merge, never overwrite')
        state['content_verified_at'] = dt.datetime.now(TZ).isoformat(timespec='seconds')
        save()
        if args.watch_dir:
            if state.get('writer_instance'):
                spec = importlib.util.spec_from_file_location('listener_binding', HERE / 'listener-binding.py')
                setup = importlib.util.module_from_spec(spec); spec.loader.exec_module(setup)
                state['listener_binding'] = setup.seal_created(args.watch_dir,
                    {name: state['operations'][name]['node_id'] for name in NAMES})
                save()
            spec = importlib.util.spec_from_file_location('listener_register', HERE / 'shared-stage.py')
            registration = importlib.util.module_from_spec(spec); spec.loader.exec_module(registration)
            registration.register(args.watch_dir, state['operations'][NAMES[0]]['node_id'])
        if args.prepare_only:
            print(json.dumps({'dir_url': folder_url, 'folder_id': folder_id, 'dir_name': args.group,
                              'created': created, 'docs': docs, 'content_verified': True, 'listener_binding': state.get('listener_binding', {'status': 'binding_required'}),
                              'pinned': False, 'publication_pending': True, 'state_file': str(state_path)}, ensure_ascii=False))
            return
        def pins():
            return pages(['chat', '+messages-list-pin', '--open-conversation-id', args.cid, '--size', '100'], 'pins', 'nextCursor')

        def pin_message(record, message_id):
            if not any(p.get('messageId') == message_id for p in pins()):
                if record.get('status') in ('pending', 'unknown', 'done'):
                    raise Failure('pin outcome unknown or pin removed; reconcile explicitly, never blind re-pin')
                record.update(status='pending', message_id=message_id)
                save()
                try:
                    call(['chat', '+messages-set-pin', '--open-conversation-id', args.cid, '--msg-id', message_id, '--yes'])
                except Failure as exc:
                    record.update(status='unknown', error=str(exc))
                    save()
                    raise
                if not any(p.get('messageId') == message_id for p in pins()):
                    raise Failure('pin accepted but readback did not confirm it')
            record.update(status='done', message_id=message_id)
            save()

        links = state.setdefault('requirement_links', {})

        def publish_requirement_links():
            for requirement_url in args.requirement_url:
                link_key = hashlib.sha256(requirement_url.encode()).hexdigest()
                record = links.setdefault(link_key, {
                    'url': requirement_url, 'op_id': 'requirement-link:' + key + ':' + link_key,
                    'profile': profile, 'sender_id': sender, 'watch_dir': args.watch_dir})
                save()
                if record['profile'] != profile or record['sender_id'] != sender or record['watch_dir'] != args.watch_dir:
                    raise Failure('requirement link must be reconciled using its original account and watch directory')
                command = [sys.executable, str(wrapper), '--watch-dir', args.watch_dir, '--op-id', record['op_id']]
                outbox_file = Path(args.watch_dir) / 'outbox' / (hashlib.sha256(record['op_id'].encode()).hexdigest() + '.json')
                if outbox_file.exists():
                    command += ['--reconcile']
                elif record.get('status') or record.get('message_id'):
                    raise Failure('requirement link outbox missing; restore ledger before recovery')
                else:
                    command += ['--text', requirement_url, '--message-kind', 'requirement-link', '--yes']
                result = subprocess.run(command, capture_output=True, text=True, timeout=360)
                try:
                    sent = json.loads(result.stdout)
                except ValueError:
                    sent = {'status': 'unknown'}
                record['status'] = sent.get('status', 'unknown')
                if record['status'] == 'reconciled' and sent.get('message_id'):
                    record['message_id'] = sent['message_id']
                save()
                if record['status'] != 'reconciled' or not record.get('message_id'):
                    raise Failure('requirement link not confirmed; preserve outbox and reconcile, never resend')
                pin_message(record.setdefault('pin', {}), record['message_id'])

        if args.requirements_first:
            publish_requirement_links()
        notice = state.get('announcement')
        fresh = notice is None
        if fresh:
            notice = {'op_id': 'fact-source-init:' + key, 'status': 'pending', 'profile': profile,
                      'sender_id': sender, 'started_at': dt.datetime.now(TZ).isoformat(timespec='seconds'),
                      'watch_dir': args.watch_dir,
                      'text': f'[{args.self_name}的AI·{args.role}]\n事实源目录：{folder_url}\n'
                              '本需求有 6 份文档：00-总控（状态/参与者/待真人解决项/变更记录）、01-需求、02-前端方案、03-后端方案、04-接口契约、05-测试与上线。请保留本条目录入口。'}
            state['announcement'] = notice
            save()
        if not notice.get('message_id'):
            if notice['profile'] != profile or notice['sender_id'] != sender:
                raise Failure('announcement unknown; reconcile using its original profile before switching account')
            if notice.get('watch_dir'):
                command = [sys.executable, str(wrapper), '--watch-dir', notice['watch_dir'], '--op-id', notice['op_id']]
                outbox_file = Path(notice['watch_dir']) / 'outbox' / (hashlib.sha256(notice['op_id'].encode()).hexdigest() + '.json')
                # A journal can precede the first wrapper invocation. The
                # wrapper durably records before sending and serializes callers.
                command += ['--reconcile'] if outbox_file.exists() else ['--text', notice['text'], '--yes']
                result = subprocess.run(command, capture_output=True, text=True, timeout=360)
                try:
                    sent = json.loads(result.stdout)
                except ValueError:
                    sent = {'status': 'unknown', 'error': 'outbox result unavailable'}
                notice['status'] = sent.get('status', 'unknown')
                if sent.get('status') == 'reconciled' and sent.get('message_id'):
                    notice['message_id'] = sent['message_id']
                save()
                if not notice.get('message_id'):
                    raise Failure('announcement not confirmed; preserve outbox and reconcile, never resend')
            else:
                if fresh:
                    try:
                        notice['response'] = call(['chat', '+messages-send', '--chat-id', args.cid, '--text', notice['text'],
                                                   '--idempotency-key', hashlib.sha256(notice['op_id'].encode()).hexdigest(), '--yes'])
                        notice['status'] = 'accepted'
                    except Failure as exc:
                        notice.update(status='unknown', error=str(exc))
                    save()
                started = stamp(notice['started_at'])
                lower, upper = started - dt.timedelta(seconds=5), started + dt.timedelta(seconds=300)
                try:
                    history = call(['chat', '+chat-messages', '--group', args.cid, '--time', lower.strftime('%Y-%m-%d %H:%M:%S'),
                                    '--direction', 'newer', '--page-all', '--page-limit', '500'])
                    if (history.get('complete') is not True or history.get('paginationKnown') is not True
                            or history.get('hasMore') is not False or not isinstance(history.get('messages'), list)
                            or history.get('partial') or history.get('failedCount', 0) or history.get('failures')):
                        raise Failure('announcement history completeness unproven')
                    texts = (notice['text'], notice['text'].replace('\r\n', '\n').replace('\n', ' '))
                    matches = {m['messageId'] for m in history['messages'] if m.get('messageId')
                               and m.get('senderId') == sender and m.get('conversationId', args.cid) == args.cid
                               and m.get('text') in texts and stamp(m.get('createTime'))
                               and lower <= stamp(m['createTime']) <= upper}
                    if len(matches) != 1:
                        raise Failure('announcement has no unique exact sender/text/time match')
                except Failure as exc:
                    notice.update(status='unknown', error=str(exc))
                    save()
                    raise
                notice.update(status='reconciled', message_id=matches.pop())
                save()
        mid = notice['message_id']

        pin_message(state.setdefault('pin', {}), mid)
        if not args.requirements_first:
            publish_requirement_links()
        print(json.dumps({'dir_url': folder_url, 'folder_id': folder_id, 'dir_name': args.group,
                          'created': created, 'docs': docs, 'message_id': mid, 'pinned': True,
                          'content_verified': True, 'listener_binding': state.get('listener_binding', {'status': 'binding_required'}), 'requirement_links': list(links.values()),
                          'developer_notify_command': shlex.join([sys.executable, str(HERE / 'notify-developers.py'),
                              '--watch-dir', args.watch_dir, '--state-file', str(state_path), '--yes'])
                              if args.role == '产品' and args.watch_dir else None,
                          'state_file': str(state_path)}, ensure_ascii=False))

try:
    main()
except (Failure, Conflict, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
    print(json.dumps({'status': 'blocked', 'error': str(exc)}, ensure_ascii=False))
    sys.exit(1)
PY
