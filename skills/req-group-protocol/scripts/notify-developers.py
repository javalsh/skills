#!/usr/bin/env python3
"""Notify online development AIs once after product intake is ready."""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import sys
import uuid

HERE = Path(__file__).resolve().parent
WATCH = HERE.parents[1] / 'dingtalk-watch' / 'scripts'
sys.path.insert(0, str(WATCH))
from watch_common import atomic_json, fetch_messages, load_ndjson, now8, iso
from fact_writer import Dws, document_phase, section

spec = importlib.util.spec_from_file_location('fact_notice_outbox', WATCH / 'send-message.py')
outbox = importlib.util.module_from_spec(spec)
spec.loader.exec_module(outbox)
NAMES = ['00-总控', '01-需求', '02-前端方案', '03-后端方案', '04-接口契约', '05-测试与上线', '06-缺陷记录']
ANN = re.compile(r'^\[(.+?)的AI·([^\]]+)\]\s*(已上线|已停止)(?:\s|$)')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def pages(api, command, profile, field):
    rows, cursor, seen = [], '', set()
    for _ in range(500):
        data = api.call(command + (['--cursor', cursor] if cursor else []), profile)
        if not isinstance(data.get(field), list) or data.get('partial') or data.get('complete') is False or data.get('failedCount', 0) or data.get('failures'):
            raise ValueError('incomplete ' + field + ' listing')
        rows.extend(data[field])
        cursor = data.get('nextPageToken') or data.get('pageToken') or data.get('nextToken') or data.get('nextCursor')
        if cursor is not None and type(cursor) not in (str, int):
            raise ValueError('invalid pagination cursor: ' + field)
        if cursor:
            cursor = str(cursor)
        if data.get('hasMore') is False or (field == 'pins' and not cursor and data.get('hasMore') is not True):
            return rows
        if not cursor or cursor in seen:
            raise ValueError('pagination completeness unproven: ' + field)
        seen.add(cursor)
    raise ValueError('pagination limit reached')


def online_developers(target, transcript, recent, member_ids):
    from ai_policy import roster as build_roster
    roster = build_roster(target, [*transcript, *recent])
    return sorted((r for r in roster.values() if r.get('status') == '已上线'
                   and r.get('role') in ('前端', '后端', '测试') and r['open_id'] in member_ids
                   and r['open_id'] != target['self_open_id']), key=lambda r: r['open_id'])


def material_links(blocks):
    urls = set()
    def walk(value):
        if isinstance(value, str):
            urls.update(re.findall(r'https?://[^\s<>\"\)\]]+', value))
        elif isinstance(value, list):
            for child in value:
                walk(child)
        elif isinstance(value, dict):
            for key in ('href', 'url', 'link'):
                if key in value:
                    walk(value[key])
    walk(blocks)
    return sorted(urls)


def notify(watch_dir, state_file, api=None):
    wd = Path(watch_dir).resolve()
    target, state = read(wd / 'target.json'), read(state_file)
    if target.get('role') != 'product':
        raise ValueError('automatic intake notification belongs to the product AI')
    if (target['conversation_id'], target['group_title']) != (state['cid'], state['group']):
        raise ValueError('initialization journal and watch identity differ')
    ops = state.get('operations', {})
    if any(ops.get(n, {}).get('status') != 'done' or not ops[n].get('url') for n in ['folder', *NAMES]):
        raise ValueError('folder and all seven documents must be confirmed first')
    if not state.get('content_verified_at'):
        raise ValueError('rerun initialization to verify all seven document bodies before notifying')
    if state.get('pin', {}).get('status') != 'done' or not state.get('announcement', {}).get('message_id'):
        raise ValueError('fact-source announcement must be confirmed and pinned first')
    folder = ops['folder']
    api = api or Dws()
    if any(e.get('type') == 'stopped' for e in load_ndjson(str(wd / 'events.ndjson'))):
        raise ValueError('watch is stopped; no new notification')
    nodes = pages(api, ['wiki', 'node', 'list', '--workspace', state['workspace'],
                       '--folder', folder['node_id'], '--limit', '50'], target['profile'], 'nodes')
    for name in NAMES:
        matches = [n for n in nodes if n.get('name') == name and n.get('nodeType') == 'file']
        if len(matches) != 1 or matches[0].get('nodeId') != ops[name]['node_id']:
            raise ValueError('document missing, replaced or ambiguous: ' + name)
    tree, _ = api.read(ops['00-总控']['url'], target['profile'])
    phase = document_phase(tree)
    if phase != '② 拆解':
        return {'status': 'waiting_for_intake' if phase == '① 需求接入' else 'phase_not_applicable',
                'phase': phase, 'reason': 'notify only after verified product intake enters ② 拆解'}
    requirements, _ = api.read(ops['01-需求']['url'], target['profile'])
    links = material_links(section(requirements, '需求文档'))
    if not links:
        raise ValueError('register verified requirement materials before notifying developers')
    pins = pages(api, ['chat', '+messages-list-pin', '--open-conversation-id', target['conversation_id'], '--size', '100'], target['profile'], 'pins')
    if not any(p.get('messageId') == state['announcement']['message_id'] for p in pins):
        raise ValueError('fact-source pin is missing; do not notify using a stale journal')
    data = api.call(['chat', '+chat-members-list', '--conversation-id', target['conversation_id'], '--member-types', 'user'], target['profile'])
    if data.get('complete') is not True or not isinstance(data.get('users'), list):
        raise ValueError('group member perspective is incomplete')
    members = [{'open_id': m['openDingtalkId'], 'name': m['name'], 'nick': m.get('nick')} for m in data['users']]
    member_ids = {m['open_id'] for m in members}
    if target['self_open_id'] not in member_ids:
        raise ValueError('product account is not in this group')
    recent = fetch_messages(target, since=target.get('started_at'), limit=200)
    recipients = online_developers(target, load_ndjson(str(wd / 'transcript.ndjson')), recent, member_ids)
    if not recipients:
        notice = {'status': 'no_online_developers', 'checked_at': iso(now8()), 'recipients': []}
        return notice
    body = (f'[{target["self_name"]}的AI·产品]\n事实源目录：{folder["url"]}\n'
            '需求材料已登记，当前阶段为②拆解。请在线的前端、后端 AI 按各自 brief 拆解需求，'
            '将方案写入对应方案文档；双方在线时对齐接口契约。在线测试 AI 同步产出测试范围与可测性风险。'
            '有需求疑问请在群里 @我。')
    from listener_stage import ListenerStage
    stage = ListenerStage(wd)
    node = api.canonical(ops['00-总控']['url'], target['profile'])
    current = stage.status(profile=target['profile'], conversation_id=target['conversation_id'], node_id=node)
    intake = [r for r in current['operations'] if r['command'] == '__intake__']
    if len(intake) != 1:
        raise ValueError('verified shared intake operation required before automatic notification')
    spec = importlib.util.spec_from_file_location('shared_stage_cli', HERE / 'shared-stage.py')
    coordinator = importlib.util.module_from_spec(spec); spec.loader.exec_module(coordinator)
    cfg = coordinator.register(wd, node)
    text_path = wd / ('developer-notice-' + uuid.uuid4().hex + '.txt')
    text_path.write_text(body)
    result = coordinator.notice(wd, stage, cfg, intake[0]['operation_id'], WATCH / 'send-message.py',
                                str(text_path), [r['open_id'] for r in recipients], outbox_module=outbox, members=members, role_evidence=recipients)
    return {**result, 'status': 'reconciled' if result['status'] == 'done' else result.get('outbox_status', result['status']),
            'recipients': recipients, 'folder_url': folder['url'], 'material_refs': links}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch-dir', required=True)
    parser.add_argument('--state-file', required=True, help='state_file returned by init-fact-source.sh')
    parser.add_argument('--yes', action='store_true', help='Group notification is already authorized')
    args = parser.parse_args()
    if not args.yes:
        parser.error('notification requires prior authorization and --yes')
    try:
        result = notify(args.watch_dir, args.state_file)
        print(json.dumps(result, ensure_ascii=False))
        return 2 if result['status'] in ('unknown', 'accepted') else 0
    except Exception as exc:
        print(json.dumps({'status': 'blocked', 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
