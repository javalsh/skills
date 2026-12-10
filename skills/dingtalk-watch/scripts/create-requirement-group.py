#!/usr/bin/env python3
"""Create an explicitly requested product group once; retain uncertain outcomes."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from watch_common import atomic_json

sys.path.insert(0, str(Path.home() / '.zhaopin'))
from team_config import cfg


def call(profile, *args):
    result = subprocess.run(['dws', *args, '--profile', profile, '--format', 'json'],
                            capture_output=True, text=True, timeout=120)
    data = json.loads(result.stdout)
    if (result.returncode or not isinstance(data, dict) or data.get('error')
            or data.get('errorCode') or data.get('success') is False or data.get('ok') is False):
        raise ValueError('dws failed: ' + result.stdout + result.stderr)
    return data


def conversation_ids(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == 'openConversationId' and isinstance(child, str) and child:
                yield child
            else:
                yield from conversation_ids(child)
    elif isinstance(value, list):
        for child in value:
            yield from conversation_ids(child)


def create(args):
    if not args.name.strip() or not args.requirement_url or any(
            not re.fullmatch(r'https?://[^\s<>]+', url) for url in args.requirement_url):
        raise ValueError('creation requires a requirement name and complete requirement URL(s)')
    corp_id = cfg('corp.corp_id')
    corp_name = cfg('corp.corp_name')
    members = cfg('requirement_group.default_members')
    corp, sep, self_uid = args.profile.partition(':')
    if not sep or not self_uid or corp != corp_id:
        raise ValueError('default member userIds belong to ' + corp_name + '; resolve members for the selected organization first')
    users = [m['user_id'] for m in members if m['user_id'] != self_uid]
    root = Path(os.environ.get('DINGTALK_WATCH_ROOT', '~/.dingtalk-watch')).expanduser() / 'group-creation'
    root.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(json.dumps([args.profile, args.name], ensure_ascii=False).encode()).hexdigest()
    ledger = root / (key + '.json')
    with (root / (key + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if ledger.exists():
            record = json.loads(ledger.read_text())
            if record.get('status') == 'created' and record.get('conversation_id'):
                return record['conversation_id']
            raise ValueError('previous create outcome unresolved; inspect ' + str(ledger) + '; do not recreate')
        # A same-name group is not proof that this operation created it.
        cursor, seen = '0', set()
        for _ in range(100):
            result = call(args.profile, 'chat', '+chat-search', '--query', args.name,
                          '--limit', '50', '--cursor', cursor)
            page = result.get('result', {})
            if not isinstance(page.get('groups'), list) and isinstance(result.get('chats'), list):
                page = {'groups': result['chats'], 'hasMore': result.get('hasMore'),
                        'nextCursor': result.get('nextCursor')}
            if (not isinstance(page.get('groups'), list) or page.get('hasMore') not in (True, False)
                    or result.get('partial') or page.get('friendlyHint')):
                raise ValueError('group search incomplete; no create decision made')
            if any(g.get('title') == args.name for g in page['groups']):
                raise ValueError('same-name group exists; select the existing group explicitly instead of creating a duplicate')
            if page['hasMore'] is False:
                break
            cursor = page.get('nextCursor')
            if not cursor or str(cursor) in seen:
                raise ValueError('group search pagination incomplete')
            cursor = str(cursor)
            seen.add(cursor)
        else:
            raise ValueError('group search page limit reached')
        record = dict(status='creating', profile=args.profile, name=args.name, users=users)
        atomic_json(str(ledger), record)
        try:
            response = call(args.profile, 'chat', 'group', 'create', '--name', args.name,
                            '--users', ','.join(users), '--type', 'INTERNAL')
            record['response'] = response
            ids = set(conversation_ids(response))
            if len(ids) != 1:
                raise ValueError('create response did not contain one openConversationId')
            record.update(status='created', conversation_id=ids.pop())
            atomic_json(str(ledger), record)
            return record['conversation_id']
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            record.update(status='unknown', error=str(exc))
            atomic_json(str(ledger), record)
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', required=True)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--requirement-url', action='append', default=[])
    args = parser.parse_args()
    try:
        print(create(args))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
