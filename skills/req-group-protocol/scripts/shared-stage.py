#!/usr/bin/env python3
"""Apply a stage transaction or resume its durable follow-up from verified watch data."""
import argparse
import fcntl
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import time

from shared_stage import gates, read, ready_event, save
from listener_stage import ListenerStage, watch_scripts


def register(wd, node):
    """Install a self-contained reader outside repository/TCC paths for the daemon."""
    wd = Path(wd).resolve()
    with (wd / '.stage-register.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _register(wd, node)


def _register(wd, node):
    target = read(wd / 'target.json')
    previous = read(wd / 'stage-coordination.json')
    if previous and any(previous[k] != v for k, v in {'node_id': node, 'profile': target['profile'],
                                                    'conversation_id': target['conversation_id']}.items()):
        raise ValueError('watch already bound to a different stage document/account/group')
    source = Path(__file__).parent
    files = sorted(p.name for p in source.glob('*.py'))
    adjacent_watch = source.parent.parent / 'dingtalk-watch/scripts'
    watch = adjacent_watch if (adjacent_watch / 'watch_common.py').is_file() else watch_scripts(wd)
    watch_files = sorted(p for p in watch.iterdir() if p.suffix in ('.py', '.sh'))
    digest = hashlib.sha256(b''.join(name.encode() + (source / name).read_bytes() for name in files)
                            + b''.join(p.name.encode() + p.read_bytes() for p in watch_files)).hexdigest()
    bundle = wd / 'stage-runtime' / digest
    bundle.mkdir(parents=True, exist_ok=True)
    for name in files:
        if (bundle / name).exists():
            if (bundle / name).read_bytes() != (source / name).read_bytes():
                raise ValueError('stage runtime bundle damaged')
        else:
            shutil.copy2(source / name, bundle / name)
    installed_watch = bundle / 'watch-runtime'; installed_watch.mkdir(exist_ok=True)
    for path in watch_files:
        destination = installed_watch / path.name
        if destination.exists() and destination.read_bytes() != path.read_bytes():
            raise ValueError('stage watch dependency bundle damaged')
        if not destination.exists():
            shutil.copy2(path, destination)
    cfg = {k: target[k] for k in ('profile', 'conversation_id')}
    cfg.update(node_id=node, script=str(bundle / 'shared-stage.py'), transport='dingtalk-listener',
               watch_scripts=str(installed_watch))
    if previous and previous.get('coordinator_config'):
        save(wd / 'stage-coordination.legacy.json', previous)
    save(wd / 'stage-coordination.json', cfg)
    return cfg


def poll(wd, stage, cfg):
    """Read verified remote changes and resume only locally persisted original requests."""
    jobs = stage.pump(cfg['node_id']) if hasattr(stage, 'pump') else []
    observed = stage.status(**{k: cfg[k] for k in ('profile', 'conversation_id', 'node_id')})
    if observed.get('write_pending'):
        jobs.append({'key': 'unresolved-control-write:' + observed.get('pending_write_id', str(observed['version'])), 'status': 'needs_review',
                     'reason': 'coordinator has an unresolved remote write; later writes remain fenced'})
    for path in sorted((stage.root / 'requests').glob('*.json')):
        request = read(path)
        if isinstance(stage, ListenerStage):
            if request.get('status') not in ('committed', 'conflict'):
                jobs.append({'key': 'legacy:' + path.stem, 'status': 'needs_review',
                             'reason': 'legacy service request retained; reconcile original receipt, never replay through listener'})
            continue
        if request['scope'] != observed['scope'] or request['profile'] != cfg['profile']:
            continue
        if request['status'] in {'conflict', 'needs_review'}:
            jobs.append({'key': request['operation_id'] + ':' + request['status'],
                         'operation_id': request['operation_id'], 'status': request['status']})
            continue
        if request['status'] not in {'prepared', 'unknown'}:
            continue
        # Definitively refused CAS attempts may resume; unknown writes only read back.
        try:
            outcome = stage.apply(event=request['event'], profile=request['profile'], node_id=cfg['node_id'])
        except Exception:
            current = read(path)
            if current['status'] == 'conflict':
                jobs.append({'key': request['operation_id'] + ':conflict', 'status': 'conflict',
                             'operation_id': request['operation_id']})
                continue
            raise
        if outcome['status'] in {'unknown', 'retryable'}:
            request = read(path)
            request['recovery_checks'] = request.get('recovery_checks', 0) + 1
            if request['recovery_checks'] >= 3:
                request['status'] = 'needs_review'
                outcome['status'] = 'needs_review'
            save(path, request)
            if request['status'] != 'needs_review':
                continue
        jobs.append({'key': request['operation_id'] + ':' + outcome['status'], 'outcome': outcome})
    observed = stage.status(**{k: cfg[k] for k in ('profile', 'conversation_id', 'node_id')})
    for row in observed['operations']:
        if observed.get('is_writer') is False:
            continue
        n = row['notification']
        state = n['status']
        if state == 'done':
            continue
        if state == 'claimed' and n['lease_until'] > time.time():
            continue
        if state == 'sending' and time.time() - n['started_at'] < 120:
            continue
        jobs.append({'key': row['operation_id'] + ':' + state + ':' + n.get('token', ''),
                     'operation_id': row['operation_id'], 'notification': n})
    return {'scope': observed['scope'], 'phase': observed['phase'], 'version': observed['version'], 'jobs': jobs,
            'writer': observed.get('writer'), 'is_writer': observed.get('is_writer')}


def notice(wd, stage, cfg, opid, outbox_script, text_file=None, at_ids=None, outbox_module=None, members=None, role_evidence=None):
    target = read(wd / 'target.json')
    if role_evidence is not None:
        target['roster'] = role_evidence
    args = {k: cfg[k] for k in ('profile', 'conversation_id', 'node_id')}
    args['operation_id'] = opid
    n = stage.notification(**args, action='claim')
    if n['status'] == 'done' or n.get('action') == 'claimed_elsewhere':
        return n
    script = Path(outbox_script).resolve()
    sys.path.insert(0, str(script.parent))
    if outbox_module is None:
        spec = importlib.util.spec_from_file_location('stage_outbox', script)
        outbox = importlib.util.module_from_spec(spec); spec.loader.exec_module(outbox)
    else:
        outbox = outbox_module
    path = Path(outbox.operation_path(str(wd), n['operation_id']))
    if n.get('action') == 'reconcile_only':
        if n.get('profile') != cfg['profile'] or not path.exists():
            return {**n, 'action': 'needs_review', 'reason': 'original sender/outbox must verify uncertain send; never take over sending'}
        receipt = outbox.send_message(str(wd), n['operation_id'], reconcile_only=True)
    else:
        phase = stage.status(**{k: cfg[k] for k in ('profile', 'conversation_id', 'node_id')})['phase']
        label = target.get('role_label') or {'product': '产品', 'frontend': '前端', 'backend': '后端', 'qa': '测试'}[target['role']]
        body = (Path(text_file).read_text() if text_file else
                f"[{target['self_name']}的AI·{label}]\n阶段操作已确认，当前阶段：{phase}。\n"
                f"事实源：https://alidocs.dingtalk.com/i/nodes/{cfg['node_id']}\n操作：{opid}")
        from ai_policy import outgoing
        outgoing(str(wd), target, n['operation_id'], body, at_ids or [], origin_operation=opid)
        # No permission to send is returned until the remote sending state is read back.
        n = stage.notification(**args, action='begin', token=n['token'])
        receipt = outbox.send_message(str(wd), n['operation_id'], body, at_ids or [], members=members, origin_operation=opid, role_evidence=role_evidence)
    if receipt['status'] == 'reconciled':
        return stage.notification(**args, action='finish', token=n['token'], receipt=receipt)
    return {**n, 'action': 'reconcile_only', 'outbox_status': receipt['status']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'apply-from-watch', 'apply-ready-intake', 'observe', 'poll', 'send-notice', 'handover'])
    parser.add_argument('--input', required=True,
                        help='path to a JSON file with arguments (not an inline JSON string); IDs must come from actual dws readbacks')
    args = parser.parse_args()
    try:
        values = read(args.input)
        if not isinstance(values, dict):
            raise ValueError('--input requires a path to a JSON file of arguments; inline JSON strings are not accepted')
        if args.action == 'check':
            result = {'status': 'local_listener_mode', 'requires_service': False,
                      'note': 'login/group/document permission checks remain; binding required before writes'}
            print(json.dumps({'success': True, 'result': result}, ensure_ascii=False))
            return 0
        wd = Path(values['watch_dir']).resolve()
        target = read(wd / 'target.json')
        stage = ListenerStage(wd)
        if args.action == 'apply-ready-intake':
            event, profile, node = ready_event(wd, values['evidence_file'])
            node = stage.api.canonical(node, profile)
            register(wd, node)
            result = stage.apply(event=event, profile=profile, node_id=node)
        elif args.action == 'apply-from-watch':
            event, profile = gates().event_from_watch(wd, values['message_id'], values['canonical_map_file'])
            node = stage.api.canonical(values['node_id'], profile)
            register(wd, node)
            result = stage.apply(event=event, profile=profile, node_id=node)
        elif args.action == 'handover':
            event, profile = gates().event_from_watch(wd, values['message_id'], values['canonical_map_file'])
            node = stage.api.canonical(values['node_id'], profile)
            register(wd, node)
            result = stage.handover(event=event, profile=profile, node_id=node)
        else:
            cfg = read(wd / 'stage-coordination.json')
            if args.action == 'observe':
                node = stage.api.canonical(values.get('node_id') or (cfg or {}).get('node_id'), target['profile'])
                if cfg and node != cfg['node_id']:
                    raise ValueError('watch already bound to another control document')
                stage.status(profile=target['profile'], conversation_id=target['conversation_id'], node_id=node)
                cfg = register(wd, node)
            if not cfg or any(cfg[k] != target[k] for k in ('profile', 'conversation_id')):
                raise ValueError('register the verified control document in this watch first')
            if args.action == 'poll':
                result = poll(wd, stage, cfg)
            elif args.action == 'send-notice':
                result = notice(wd, stage, cfg, values['operation_id'], values['outbox_script'],
                                values.get('text_file'), values.get('at_ids'))
            else:
                result = stage.status(**{k: cfg[k] for k in ('profile', 'conversation_id', 'node_id')})
        print(json.dumps({'success': True, 'result': result}, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({'success': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
