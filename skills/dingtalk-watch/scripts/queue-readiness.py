#!/usr/bin/env python3
"""Queue one local materials check per successful listening start epoch."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from watch_common import queue_lock, load_ndjson, iso, now8


def queue(watch_dir, control_node=None):
    wd = Path(watch_dir)
    target = json.loads((wd / 'target.json').read_text())
    if target.get('role') not in ('product', 'frontend', 'backend', 'qa'):
        raise ValueError('unknown role')
    mid = ('local-phase2:' + hashlib.sha256(control_node.encode()).hexdigest() if control_node
           else 'local-readiness:' + target['announcement_epoch'])
    with queue_lock(str(wd)):
        events = load_ndjson(str(wd / 'events.ndjson'))
        if any(e.get('type') == 'stopped' for e in events):
            raise ValueError('listener stopped')
        if any(e.get('message_id') == mid for e in events):
            return mid
        # Initialize acknowledgement migration before adding the local event.
        from watch_common import _acknowledged
        _acknowledged(str(wd), events)
        event = {'type': 'message', 'system_event': 'readiness_check', 'message_id': mid,
                 'seq': 0, 'create_time': iso(now8()), 'sender': '本地启动检查',
                 'content': '上线完成：核实需求材料和七份事实源文档。材料齐全时自动接入①→②；已经为②时继续本角色未完成的拆解。',
                 'source': 'local-startup', 'at_index': False}
        with (wd / 'events.ndjson').open('a') as f:
            f.write(json.dumps(event, ensure_ascii=False) + '\n')
            f.flush()
            os.fsync(f.fileno())
    return mid


def peers(watch_dir, control_node):
    wd = Path(watch_dir).resolve()
    target = json.loads((wd / 'target.json').read_text())
    emitted = []
    for path in sorted(wd.parent.glob('*/target.json')):
        other = json.loads(path.read_text())
        if (path.parent == wd or other.get('conversation_id') != target['conversation_id']
                or other.get('profile', '').split(':')[0] != target['profile'].split(':')[0]
                or other.get('role') not in ('product', 'frontend', 'backend', 'qa')
                or not (path.parent / 'ready').exists()
                or any(e.get('type') == 'stopped' for e in load_ndjson(str(path.parent / 'events.ndjson')))):
            continue
        emitted.append(queue(path.parent, control_node))
    return emitted


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('watch_dir')
    parser.add_argument('--peers', action='store_true')
    parser.add_argument('--control-node')
    args = parser.parse_args()
    if args.peers and not args.control_node:
        parser.error('--peers requires the verified 00-总控 node ID')
    print(json.dumps({'readiness_events': peers(args.watch_dir, args.control_node) if args.peers
                     else [queue(args.watch_dir)]}))
