#!/usr/bin/env python3
"""Bootstrap existing groups and explicitly hand off a retired local writer."""
import argparse
import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

from fact_writer import Conflict, Dws, section, section_range, words, document_phase
from shared_stage import read, save, TITLE as LEDGER
from listener_stage import (NAMES, binding, coordinator_module, identity, locked, new_binding,
                            render_binding, watch_scripts)


def ledger_from_tree(tree):
    if not any(isinstance(n, list) and n[0] == 'h2' and words(n).strip() == LEDGER for n in tree):
        return None
    blocks = section(tree, LEDGER)
    if len(blocks) != 1 or blocks[0][0] != 'code':
        raise Conflict('invalid existing stage ledger; preserve and repair before binding')
    from shared_stage import SharedStage
    ledger = json.loads(blocks[0][1]['code'])
    SharedStage.validate(ledger, ledger['scope'], document_phase(tree))
    return ledger


def seal_created(wd, documents, api=None):
    """All seven new documents already contain binding from their creation body."""
    wd = Path(wd); api = api or Dws(); own = identity(wd)
    target = read(wd / 'target.json'); profile = target['profile']
    docs = {name: api.canonical(node, profile) for name, node in documents.items()}
    if set(docs) != set(NAMES) or len(set(docs.values())) != 7:
        raise ValueError('seven distinct document nodes required')
    with locked(wd / '.listener-writer.lock'):
        for name, node in docs.items():
            tree, _ = api.read(node, profile); value = binding(tree)
            if not value or value['instance_id'] != own['instance_id']:
                return {'status': 'binding_required', 'reason': 'existing source requires explicit migration'}
            if value['profile'] != profile or value['conversation_id'] != target['conversation_id']:
                raise Conflict('created document identity mismatch')
            if value['document_name'] != name or (name != NAMES[0] and value['control_node'] != docs[NAMES[0]]):
                raise Conflict('created document manifest mismatch')
        node = docs[NAMES[0]]
        journal = coordinator_module().JournalAPI(wd / 'binding-journal', api)
        if not journal.reconcile(node):
            raise Conflict('binding readback unresolved; do not repeat write')
        tree, rev = api.read(node, profile); value = binding(tree)
        if value.get('documents') != docs:
            value['documents'] = docs
            journal.write(node, profile, render_binding(tree, value), rev)
        return {'status': 'bound', 'documents': docs, 'writer_instance': own['instance_id']}


def command_record(command_evidence, reason):
    """Validated group-command evidence; the caller verifies the human and @ server-side."""
    if not isinstance(command_evidence, dict):
        raise Conflict('handover requires command evidence verified against the group')
    mid = command_evidence.get('message_id')
    sender = command_evidence.get('sender_user_id')
    text = command_evidence.get('text')
    if (not re.fullmatch(r'msg[A-Za-z0-9+/=]{16,}', mid or '')
            or not isinstance(sender, str) or not sender.strip()
            or not isinstance(text, str) or not text.strip()
            or not reason or reason.strip() != reason):
        raise Conflict('invalid handover command evidence or reason')
    record = {'message_id': mid, 'sender_user_id': sender, 'text': text,
              'reason': reason, 'applied_at': time.time()}
    if command_evidence.get('create_time'):
        record['create_time'] = command_evidence['create_time']
    return record


def bind_existing(wd, documents, evidence, api=None, source_instance=None, command_evidence=None):
    """Explicit operator-confirmed exclusive cutover; no election/CAS illusion.

    command_evidence marks the group-command handover (/更换写者): a verified human
    message authorizes the cutover without the previous writer's cooperation. The
    binding section generation still fences a returning writer server-side.
    """
    wd = Path(wd); api = api or Dws(); own = identity(wd)
    if (evidence.get('all_previous_writers_stopped') is not True
            or evidence.get('unknown_operations_reconciled') is not True or not evidence.get('reason')):
        raise Conflict(
            'binding requires complete retirement evidence (see listener-coordination.md 首次绑定): '
            'all_previous_writers_stopped=true means every other writer stopped writing the seven documents, '
            'including legacy toolchains that never read the binding section; '
            'unknown_operations_reconciled=true means unresolved sends/writes (sending, needs_review, unknown) '
            'were checked with their original runtime; reason must cite the actual human-confirmed stop '
            'evidence, an expired heartbeat or unreachable service is not evidence. '
            'If the creating chain cannot coordinate, upgrade its instance to a binding-aware version first '
            'or have a human confirm its real retirement')
    handover = command_record(command_evidence, evidence['reason']) if command_evidence is not None else None
    target = read(wd / 'target.json'); profile = target['profile']
    docs = {name: api.canonical(node, profile) for name, node in documents.items()}
    if set(docs) != set(NAMES) or len(set(docs.values())) != 7:
        raise ValueError('seven distinct verified document nodes required')
    if handover:
        tree, _ = api.read(docs[NAMES[0]], profile); current = binding(tree)
        if current and current['instance_id'] == own['instance_id'] \
                and current.get('last_handover', {}).get('message_id') == handover['message_id']:
            complete = True
            for name, node in docs.items():
                child, _ = api.read(node, profile); value = binding(child)
                if (not value or value['instance_id'] != own['instance_id']
                        or value.get('generation') != current['generation']
                        or value.get('last_handover', {}).get('message_id') != handover['message_id']):
                    complete = False
                    break
            if complete:
                return {'status': 'bound', 'writer_instance': own['instance_id'],
                        'generation': current['generation'], 'already_handed_over': True}
            # Partial transaction: fall through and resume the binding plan.
    setup = wd / 'writer-binding-setup.json'
    with locked(wd / '.listener-writer.lock'):
        plan = read(setup)
        if plan and (plan['documents'] != docs or plan['instance_id'] != own['instance_id']):
            raise Conflict('resume the original binding transaction')
        if not plan:
            before = {}
            generations = []
            for name, node in docs.items():
                tree, rev = api.read(node, profile); old = binding(tree)
                if handover and (old is None or old['instance_id'] == own['instance_id']):
                    raise Conflict('handover requires an existing binding held by another instance')
                if old and old['instance_id'] != own['instance_id']:
                    if source_instance != old['instance_id']:
                        raise Conflict('bound writer requires export-handoff from its original device')
                    generations.append(old['generation'])
                if name == NAMES[0]:
                    ledger = ledger_from_tree(tree)
                    if ledger and ledger['scope'] != {'corp_id': profile.split(':')[0],
                            'conversation_id': target['conversation_id'], 'node_id': node}:
                        raise Conflict('existing ledger belongs to another group/document')
                    if ledger and any(r['notification']['status'] in ('sending', 'needs_review') for r in ledger['operations']):
                        if not handover:
                            raise Conflict('resolve original notification sends before migration')
                        handover['carried_notifications'] = [r['operation_id'] for r in ledger['operations']
                                                             if r['notification']['status'] in ('sending', 'needs_review')]
                before[name] = {'tree': tree, 'revision': rev}
            plan = {'status': 'applying', 'documents': docs, 'instance_id': own['instance_id'],
                    'generation': max(generations, default=0) + 1, 'before': before,
                    'evidence': evidence, 'handover': handover}
            save(setup, plan)
        journal = coordinator_module().JournalAPI(wd / 'binding-journal', api)
        allowed = {own['instance_id']}
        if source_instance:
            allowed.add(source_instance)
        for name in docs:
            before_bound = binding(plan['before'][name]['tree'])
            if before_bound:
                allowed.add(before_bound['instance_id'])
        for name, node in docs.items():
            if not journal.reconcile(node):
                raise Conflict('binding change outcome unknown; retain transaction')
            tree, rev = api.read(node, profile)
            current = binding(tree)
            if current and current['instance_id'] not in allowed:
                raise Conflict('binding changed during migration; do not overwrite')
            value = new_binding(wd, name, None if name == NAMES[0] else docs[NAMES[0]])
            value['generation'] = plan['generation']
            if plan.get('handover'):
                value['last_handover'] = plan['handover']
            if name == NAMES[0]:
                value['documents'] = docs
            updated = render_binding(tree, value)
            if name == NAMES[0]:
                ledger = ledger_from_tree(updated)
                if ledger:
                    blocks = section(updated, LEDGER)
                    ledger['coordinator_id'] = 'listener:' + own['instance_id']
                    blocks[0][1]['code'] = json.dumps(ledger, ensure_ascii=False, sort_keys=True)
                    start, end = section_range(updated, LEDGER); updated[start:end] = blocks
            if updated != tree:
                journal.write(node, profile, updated, rev)
        plan.update(status='complete', completed_at=time.time()); save(setup, plan)
        return {'status': 'bound', 'writer_instance': own['instance_id'], 'generation': plan['generation']}


def export_handoff(wd, destination, successor, api=None):
    wd = Path(wd); api = api or Dws(); own = identity(wd)
    watch_scripts(wd)
    from state_lifecycle import busy
    if busy(wd):
        raise Conflict('stop original listener before exporting handoff')
    if successor.get('conversation_id') != own['conversation_id'] or successor.get('profile', '').split(':')[0] != own['profile'].split(':')[0]:
        raise Conflict('successor group/corporation mismatch')
    cfg = read(wd / 'stage-coordination.json')
    node = cfg['node_id']
    with locked(wd / '.listener-writer.lock'):
        if any(read(wd / name, {}).get('status') == 'applying'
               for name in ('writer-binding-setup.json', 'writer-adoption.json')):
            raise Conflict('finish the binding/adoption transaction before exporting')
        tree, _ = api.read(node, own['profile']); bound = binding(tree)
        if not bound or bound['instance_id'] != own['instance_id']:
            raise Conflict('only original bound writer can export')
        documents = bound.get('documents', {})
        if set(documents) != set(NAMES):
            raise Conflict('complete document manifest required')
        root = wd / 'writer-coordinator'
        # Conservative export: unresolved requests/effects must be reconciled
        # by their original runtime, never inferred from elapsed time.
        for path in root.rglob('*.json'):
            value = read(path)
            if isinstance(value, dict) and value.get('status') in ('unknown', 'applying', 'remote_done'):
                raise Conflict('reconcile original journal before handoff: ' + str(path.relative_to(root)))
        ledger = ledger_from_tree(tree)
        if ledger and any(r['notification']['status'] in ('sending', 'needs_review') for r in ledger['operations']):
            raise Conflict('original account must reconcile pending notification')
        import sqlite3
        database = root / 'document-writes/queue.sqlite3'
        if database.exists():
            with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
                if db.execute("SELECT 1 FROM operations WHERE status IN ('applying','unknown','remote_done')").fetchone():
                    raise Conflict('original document receipt unresolved')
        retire = {'source': own, 'successor': successor, 'documents': documents, 'retired_at': time.time()}
        old = read(wd / 'writer-retired.json')
        if old and old['successor'] != successor:
            raise Conflict('already retired to another successor')
        save(wd / 'writer-retired.json', old or retire)  # Fence before exporting.
        files = {}
        for path in root.rglob('*'):
            if path.is_symlink():
                raise Conflict('do not export symlinked execution state')
            if path.is_file() and not path.name.endswith('.lock'):
                files[str(path.relative_to(root))] = base64.b64encode(path.read_bytes()).decode()
        bundle = {'schema': 1, 'retirement': old or retire, 'files': files}
        save(destination, bundle); Path(destination).chmod(0o600)
        return {'status': 'retired', 'bundle': str(destination), 'successor': successor['instance_id']}


def adopt_handoff(wd, bundle_file, api=None):
    wd = Path(wd); api = api or Dws(); own = identity(wd); bundle = read(bundle_file)
    retire = bundle['retirement']
    if bundle.get('schema') != 1 or retire['successor'] != own:
        raise Conflict('handoff package is not for this exact listener/device')
    root = wd / 'writer-coordinator'; marker = wd / 'writer-adoption.json'
    checksum = hashlib.sha256(Path(bundle_file).read_bytes()).hexdigest()
    with locked(wd / '.listener-writer.lock'):
        existing = read(marker)
        if existing and existing['checksum'] != checksum:
            raise Conflict('resume original handoff package')
        if existing and existing.get('status') == 'complete':
            return {'status': 'bound', 'writer_instance': own['instance_id'], 'already_adopted': True}
        if not existing and root.exists() and any(root.iterdir()):
            raise Conflict('successor already has execution state; do not overwrite')
        save(marker, {'status': 'applying', 'checksum': checksum})
        for name, value in bundle['files'].items():
            relative = Path(name)
            if relative.is_absolute() or '..' in relative.parts or relative.name.endswith('.lock'):
                raise ValueError('invalid handoff path')
            path = root / relative; path.parent.mkdir(parents=True, exist_ok=True)
            data = base64.b64decode(value, validate=True)
            if name == 'identity.json':
                continue
            if path.exists() and path.read_bytes() != data:
                raise Conflict('handoff destination changed; do not overwrite')
            temporary = path.with_name(path.name + '.adopting')
            with temporary.open('wb') as stream:
                os.chmod(temporary, 0o600)
                stream.write(data); stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, path)
        save(root / 'identity.json', {'coordinator_id': 'listener:' + own['instance_id']})
    result = bind_existing(wd, retire['documents'], {
        'all_previous_writers_stopped': True, 'unknown_operations_reconciled': True,
        'reason': 'explicit retired writer export ' + checksum}, api, retire['source']['instance_id'])
    save(marker, {'status': 'complete', 'checksum': checksum})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['identity', 'bind-existing', 'export-handoff', 'adopt-handoff'])
    parser.add_argument('--input', required=True)
    args = parser.parse_args(); values = read(args.input); wd = Path(values['watch_dir']).resolve()
    try:
        if args.action == 'identity': result = identity(wd)
        elif args.action == 'bind-existing': result = bind_existing(wd, values['documents'], values['retirement_evidence'],
                                                                    source_instance=values.get('source_instance'),
                                                                    command_evidence=values.get('command_evidence'))
        elif args.action == 'export-handoff': result = export_handoff(wd, values['output_file'], values['successor'])
        else: result = adopt_handoff(wd, values['bundle_file'])
        print(json.dumps({'success': True, 'result': result}, ensure_ascii=False)); return 0
    except Exception as exc:
        print(json.dumps({'success': False, 'error': str(exc)}, ensure_ascii=False)); return 1


if __name__ == '__main__':
    sys.exit(main())
