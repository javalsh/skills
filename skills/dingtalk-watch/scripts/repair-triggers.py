#!/usr/bin/env python3
"""Preview or enqueue missed mentions in an explicit, bounded history window."""
import argparse
import datetime
import json
from pathlib import Path
import shutil
import tempfile

from watch_common import (HistoryFetchError, at_index_ids, fetch_messages, ingest,
                          iso, load_ndjson, parse_stamp)


def repair(wd, since, until, apply=False):
    wd = Path(wd)
    lower, upper = parse_stamp(since), parse_stamp(until)
    if lower is None or upper is None or lower > upper:
        raise ValueError('provide an ordered --since / --until window (Asia/Shanghai)')
    with (wd / 'target.json').open(encoding='utf-8') as source:
        target = json.load(source)
    # Include the exact lower boundary even when the remote API is exclusive.
    query_lower = lower - datetime.timedelta(seconds=1)
    messages = fetch_messages(target, since=query_lower.strftime('%Y-%m-%d %H:%M:%S'))
    if any(parse_stamp(m.get('createTime')) is None for m in messages):
        raise HistoryFetchError('history contains messages without a usable timestamp')
    messages = [m for m in messages if lower <= parse_stamp(m['createTime']) <= upper]
    at_ids = at_index_ids(target, iso(query_lower), iso(upper + datetime.timedelta(seconds=1)),
                          max_pages=100, require_complete=True) if messages else set()

    def run(destination):
        before = {e.get('message_id') for e in load_ndjson(str(destination / 'events.ndjson'))}
        _, _, count, _ = ingest(str(destination), target, messages, tag='repair', at_ids=at_ids)
        ids = {m['messageId'] for m in messages}
        rows = [dict(message_id=r['message_id'], create_time=r.get('create_time'),
                     **r['trigger_decision']) for r in load_ndjson(str(destination / 'transcript.ndjson'))
                if r.get('message_id') in ids]
        for row in rows:
            if row['action'] == 'trigger' and row['message_id'] in before:
                row.update(action='ignore', reason='already_enqueued')
        return {'mode': 'applied' if apply else 'preview', 'since': since, 'until': until,
                'new_events': count, 'messages': rows}

    if apply:
        # ingest rechecks durable dedup/ack/task/outbox state under its queue lock.
        return run(wd)
    with tempfile.TemporaryDirectory(prefix='dingtalk-trigger-preview-') as temporary:
        destination = Path(temporary)
        for name in ('transcript.ndjson', 'events.ndjson', 'cursor', 'acknowledged.json',
                     'tasks.json', 'outbox-message-claims.json'):
            source = wd / name
            if source.exists():
                shutil.copyfile(source, destination / name)
        return run(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('watch_dir')
    parser.add_argument('--since', required=True, help='Asia/Shanghai YYYY-MM-DD HH:MM:SS')
    parser.add_argument('--until', required=True, help='Inclusive upper bound in the same format')
    parser.add_argument('--apply', action='store_true', help='Enqueue missed triggers; may wake an active listener')
    args = parser.parse_args()
    try:
        print(json.dumps(repair(args.watch_dir, args.since, args.until, args.apply), ensure_ascii=False, indent=2))
    except (HistoryFetchError, OSError, ValueError) as exc:
        print(json.dumps({'status': 'blocked', 'error': str(exc)}, ensure_ascii=False))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
