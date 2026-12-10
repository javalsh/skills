#!/usr/bin/env python3
"""Finish new-group startup after transport/probe readiness; reuse existing outboxes."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

from watch_common import atomic_json


def publish(wd):
    plan_path = wd / 'product-publication.json'
    if not plan_path.exists():
        return
    plan = json.loads(plan_path.read_text())
    target = json.loads((wd / 'target.json').read_text())
    if target['role'] != 'product' or not (wd / 'ready').exists():
        raise ValueError('product listener must be ready before publication')
    bridge = wd / 'codex-bridge/config.json'
    if bridge.exists() and json.loads(bridge.read_text()).get('enabled'):
        state = json.loads((wd / 'codex-bridge/state.json').read_text())
        if not state.get('probe_verified'):
            raise ValueError('Codex probe must be verified before publication')
    if any(json.loads(line).get('type') == 'stopped' for line in (wd / 'events.ndjson').read_text().splitlines() if line):
        raise ValueError('instance is stopped')
    spec = importlib.util.spec_from_file_location('send_message', Path(__file__).with_name('send-message.py'))
    sender = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sender)
    epoch = target.get('announcement_epoch') or target['started_at']
    online = sender.send_message(str(wd), 'system:已上线:' + epoch,
                                 '[' + target['self_name'] + '的AI·产品] 已上线')
    atomic_json(str(wd / 'announce-last.json'), online)
    if online['status'] != 'reconciled':
        raise ValueError('online notice unconfirmed; reconcile the same outbox before publishing links')
    cmd = ['bash', plan['init_script'], target['group_title'], target['conversation_id'],
           target['self_name'], '产品', '--profile', target['profile'], '--watch-dir', str(wd), '--requirements-first']
    for url in plan['requirement_urls']:
        cmd += ['--requirement-url', url]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if result.returncode:
        raise ValueError(result.stdout + result.stderr)
    source = json.loads(result.stdout)
    atomic_json(str(wd / 'fact-source.json'), source)
    plan['status'] = 'published'
    atomic_json(str(plan_path), plan)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch-dir', type=Path, required=True)
    args = parser.parse_args()
    try:
        publish(args.watch_dir)
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
