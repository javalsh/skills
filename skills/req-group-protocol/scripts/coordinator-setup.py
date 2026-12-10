#!/usr/bin/env python3
"""Provision one shared service, explicitly grant accounts/groups, and verify startup."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import sys
import tempfile
import uuid

from stage_client import StageClient, configuration


def read(path, default=None):
    return json.loads(Path(path).read_text()) if Path(path).exists() else default


def private_write(path, data):
    path = Path(path).expanduser(); path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as output:
            json.dump(data, output, ensure_ascii=False, indent=2); output.write('\n')
            output.flush(); os.fsync(output.fileno())
        os.replace(temporary, path)  # mkstemp is mode 600 even with a permissive umask.
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


@contextmanager
def admin_lock(root):
    root = Path(root).expanduser().resolve(); root.mkdir(parents=True, exist_ok=True)
    with (root / '.setup.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield root


def init_server(root):
    with admin_lock(root) as root:
        identity = root / 'identity.json'; config = root / 'server.json'
        if not identity.exists():
            if any((root / n).exists() for n in ('actors', 'documents.json', 'write-journal')):
                raise ValueError('existing service state has lost identity; restore backup, do not reinitialize')
            private_write(identity, {'coordinator_id': str(uuid.uuid4())})
        if not config.exists(): private_write(config, {'clients': {}})
        files = sorted(Path(__file__).parent.glob('*.py'))
        digest = hashlib.sha256(b''.join(p.name.encode()+p.read_bytes() for p in files)).hexdigest()[:20]
        bundle = root / 'runtime' / digest; bundle.mkdir(parents=True, exist_ok=True)
        for source in files:
            destination = bundle / source.name
            if destination.exists() and destination.read_bytes() != source.read_bytes():
                raise ValueError('damaged service runtime; restore it before continuing')
            if not destination.exists(): shutil.copy2(source, destination)
        launcher = root / 'run-server.sh'
        command = shlex.join([sys.executable, str(bundle / 'stage-coordinator.py'), '--root', str(root), '--config', str(config)])
        launcher.write_text('#!/bin/sh\nexec ' + command + ' "$@"\n'); launcher.chmod(0o700)
        return {'status': 'prepared', 'coordinator_id': read(identity)['coordinator_id'],
                'launcher': str(launcher), 'running': False}


def grant(root, profile, groups, endpoint, export):
    if ':' not in profile or not profile.split(':',1)[1]: raise ValueError('canonical corp:user profile required')
    if any(not g or g == '*' for g in groups): raise ValueError('explicit conversation IDs required; wildcard grants forbidden')
    with admin_lock(root) as root:
        cfg = read(root / 'server.json'); identity = read(root / 'identity.json')
        if cfg is None or identity is None: raise ValueError('run init-server first')
        matches = [(token, client) for token, client in cfg['clients'].items() if client['profile'] == profile]
        if len(matches) > 1: raise ValueError('multiple credentials for profile; resolve explicitly before granting')
        token, client = matches[0] if matches else (secrets.token_urlsafe(32), {'profile': profile, 'conversation_ids': []})
        client['conversation_ids'] = sorted(set(client['conversation_ids']) | set(groups))
        bundle = {'endpoint': endpoint, 'coordinator_id': identity['coordinator_id'], 'tokens': {profile: token}}
        export = Path(export).expanduser().resolve()
        if export in {root/'server.json', root/'identity.json', root/'run-server.sh'}:
            raise ValueError('client bundle must not overwrite service files')
        # Validate destination and URL before granting. No token is printed.
        old = read(export)
        if old and old != bundle: raise ValueError('export exists with different credentials; choose a new file')
        with tempfile.TemporaryDirectory() as tmp:
            check = Path(tmp)/'client.json'; private_write(check,bundle); configuration(check)
        cfg['clients'][token] = client
        private_write(root/'server.json', cfg); private_write(export, bundle)
        return {'status': 'granted', 'profile': profile, 'conversation_ids': client['conversation_ids'],
                'bundle': str(export), 'restart_required': False}


def verify(profile, conversation_id=None, config=None):
    with tempfile.TemporaryDirectory(prefix='coordinator-check-') as tmp:
        client = StageClient(tmp, config)
        result = client.call('check' if conversation_id else 'preflight', profile,
                             {'conversation_id': conversation_id} if conversation_id else {})
        if result.get('status') != 'ready' or result.get('onboarding_version') != 1:
            raise ValueError('coordinator onboarding version unsupported; update shared server runtime')
        return {**result, 'config_path': client.config_path}


def install_client(bundle, destination):
    cfg, _ = configuration(bundle)
    destination = Path(destination).expanduser().resolve()
    with admin_lock(destination.parent):
        old = read(destination)
        if old and any(old.get(k) != cfg[k] for k in ('endpoint','coordinator_id')):
            raise ValueError('destination is bound to another coordinator; migrate explicitly')
        tokens = dict((old or {}).get('tokens', {}))
        for profile, token in cfg['tokens'].items():
            if profile in tokens and tokens[profile] != token:
                raise ValueError('existing account credential differs; rotate explicitly')
            verify(profile, config=bundle)
            tokens[profile] = token
        private_write(destination, {**cfg, 'tokens': tokens})
    return {'status': 'configured', 'profiles': sorted(tokens), 'config_path': str(destination)}


def diagnostic(exc):
    message = str(exc)
    for text, code, remedy in [
        ('configure REQ_GROUP', 'config_missing', 'Install the account client bundle; do not create a separate local coordinator.'),
        ('requires endpoint', 'config_incomplete', 'Install a complete client bundle with endpoint, coordinator_id and tokens.'),
        ('chmod 600', 'config_permissions', 'Run chmod 600 on the client config.'),
        ('no coordinator credential', 'account_missing', 'Ask the service operator to grant this exact profile and install its bundle.'),
        ('credential is not authorized', 'account_denied', 'Verify the profile and account bundle with the service operator.'),
        ('group is outside', 'group_denied', 'Ask the service operator to grant this conversation_id, then rerun the original start command.'),
        ('active DWS login', 'server_login_missing', 'Authorize this profile in DWS on the service host, then retry.'),
        ('identity', 'identity_mismatch', 'Verify the service identity; do not replace it or clear existing records.'),
        ('onboarding version', 'server_upgrade_required', 'Update the shared service runtime, preserving its root and identity.'),
    ]:
        if text in message: return code, remedy
    # Avoid printing raw server replies, URLs or credentials in failure output.
    return 'service_check_failed', 'Check config format, HTTPS connectivity and server logs; preserve the existing group and state.'


def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='action',required=True)
    init=sub.add_parser('init-server'); init.add_argument('--root',required=True)
    auth=sub.add_parser('grant'); auth.add_argument('--root',required=True);auth.add_argument('--profile',required=True)
    auth.add_argument('--conversation-id',action='append',default=[]);auth.add_argument('--endpoint',required=True);auth.add_argument('--export',required=True)
    install=sub.add_parser('install-client');install.add_argument('--bundle',required=True)
    install.add_argument('--destination',default=os.environ.get('REQ_GROUP_COORDINATOR_CONFIG','~/.config/req-group/coordinator.json'))
    doctor=sub.add_parser('doctor');doctor.add_argument('--profile',required=True);doctor.add_argument('--conversation-id')
    doctor.add_argument('--config');doctor.add_argument('--state-file')
    args=p.parse_args()
    try:
        if args.action=='init-server': result=init_server(args.root)
        elif args.action=='grant': result=grant(args.root,args.profile,args.conversation_id,args.endpoint,args.export)
        elif args.action=='install-client': result=install_client(args.bundle,args.destination)
        else: result=verify(args.profile,args.conversation_id,args.config)
        code=0
    except Exception as exc:
        if args.action=='doctor':
            reason,remedy=diagnostic(exc)
            result={'status':'blocked','reason':reason,'remedy':remedy,'profile':args.profile,'conversation_id':args.conversation_id}
        else: result={'status':'blocked','error':str(exc)}
        code=1
    if args.action=='doctor' and args.state_file: private_write(args.state_file,result)
    print(json.dumps(result,ensure_ascii=False));return code


if __name__=='__main__':raise SystemExit(main())
