#!/usr/bin/env python3
"""One durable coordinator for all stage and control-document writes.

DingTalk revision checks have exhibited a check/write race. A server-wide file
lock therefore serializes agent writes; independent local/remote coordinators
are NOT supported. Keep this root on one host's local persistent filesystem.
"""
import argparse
from contextlib import contextmanager
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import signal
import ssl
import stat
import sys
import uuid

from fact_writer import Dws, Writer, Conflict, canonical_text, contains_expected
from shared_stage import SharedStage, hashed, read, save


class JournalAPI:
    """Fence delayed/unknown writes across requests and coordinator restarts."""
    def __init__(self, root, api):
        self.root, self.api = Path(root), api
        self.profile = getattr(api, 'profile', None)

    def canonical(self, target, profile):
        return self.api.canonical(target, profile)

    def read(self, target, profile):
        return self.api.read(target, profile)

    def reconcile(self, node):
        path = self.root / (hashed(node) + '.json')
        entry = read(path)
        if not entry or entry['status'] != 'unknown':
            return True
        tree, revision = self.api.read(node, entry['profile'])
        if revision > entry['revision'] and contains_expected(canonical_text(tree), canonical_text(entry['tree'])):
            entry.update(status='verified', revision_after=revision); save(path, entry)
            return True
        return False

    def write(self, target, profile, tree, revision):
        node = self.canonical(target, profile)
        if not self.reconcile(node):
            raise Conflict('prior remote write is unresolved; no later document write is permitted')
        path = self.root / (hashed(node) + '.json')
        entry = {'node': node, 'profile': profile, 'tree': tree, 'revision': revision, 'status': 'unknown',
                 'attempt_id': uuid.uuid4().hex}
        save(path, entry)
        try:
            self.api.write(target, profile, tree, revision)
        except Exception as exc:
            text = str(exc)
            if ('revision mismatch' in text or 'unable to write to document concurrently' in text
                    or 'forbidden' in text.lower() or 'accessdenied' in text.lower()):
                entry['status'] = 'rejected'; save(path, entry)
            raise
        if not self.reconcile(node):
            raise RuntimeError('remote response accepted but complete document readback is unverified')


class Coordinator:
    def __init__(self, root, config, api=None, config_path=None):
        self.root = Path(root).resolve(); self.root.mkdir(parents=True, exist_ok=True)
        self.config = config
        self.config_path = Path(config_path) if config_path else None
        self.api = JournalAPI(self.root / 'write-journal', api or Dws())
        self.instance_lock = (self.root / '.server.lock').open('a')
        try:
            fcntl.flock(self.instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            self.instance_lock.close()
            raise
        identity = self.root / 'identity.json'
        if not identity.exists():
            save(identity, {'coordinator_id': str(uuid.uuid4())})
        self.identity = read(identity)['coordinator_id']

    def close(self):
        self.instance_lock.close()

    @contextmanager
    def locked(self):
        with (self.root / '.operations.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def execute(self, token, action, profile, values):
        config = self.config
        if self.config_path:
            if stat.S_IMODE(self.config_path.stat().st_mode) & 0o077:
                raise PermissionError('server credential config must have mode 600')
            config = read(self.config_path)  # Atomic admin grants take effect without restarting.
        client = next((v for k, v in config['clients'].items() if secrets.compare_digest(k, token)), None)
        if not client or client['profile'] != profile:
            raise PermissionError('credential is not authorized for this profile')
        cid = values.get('conversation_id') or values.get('event', {}).get('conversation_id')
        if action in {'write-document', 'document-status'}:
            op = values['operation']
            if op.get('profile') != profile:
                raise PermissionError('document operation profile mismatch')
        elif action != 'preflight':
            if cid not in client['conversation_ids']:
                raise PermissionError('group is outside this credential scope')
        with self.locked():
            if action in {'preflight', 'check'}:
                try:
                    profiles = self.api.api.call(['profile', 'list'], profile).get('profiles', [])
                except Exception as exc:
                    raise PermissionError('coordinator host needs active DWS login for this profile') from exc
                if not any(p.get('profile') == profile and p.get('status') == 'active' for p in profiles):
                    raise PermissionError('coordinator host needs active DWS login for this profile')
                return {'status': 'ready', 'profile': profile, 'conversation_id': cid,
                        'checks': ['service_identity', 'account_credential', 'server_dws_login'] +
                                  (['group_scope'] if action == 'check' else []), 'onboarding_version': 1}
            stage = SharedStage(self.root / 'actors' / hashed(profile), self.api, coordinator_id=self.identity)
            registry = read(self.root / 'documents.json', {})
            if action in {'observe', 'apply', 'notification'}:
                node = self.api.canonical(values['node_id'], profile)
                if not self.api.reconcile(node) and action != 'observe':
                    raise Conflict('prior remote write unresolved; reconcile original journal before another mutation')
                binding = registry.get(node)
                requested = {'corp_id': profile.split(':', 1)[0], 'conversation_id': cid}
                if binding and binding != requested:
                    raise Conflict('control document already bound to another group')
                # Registration is durable before a remote mutation can begin.
                if not binding:
                    stage.status(profile=profile, conversation_id=cid, node_id=node)
                    registry[node] = requested; save(self.root / 'documents.json', registry)
                if action == 'observe':
                    result = stage.status(profile=profile, **values)
                    result['write_pending'] = not self.api.reconcile(node)
                    if result['write_pending']:
                        result['pending_write_id'] = read(self.api.root / (hashed(node) + '.json'))['attempt_id']
                    return result
                if action == 'apply':
                    return stage.apply(profile=profile, **values)
                return stage.notification(profile=profile, **values)
            if action in {'write-document', 'document-status'}:
                node = self.api.canonical(op['target'], profile)
                if not self.api.reconcile(node):
                    raise Conflict('prior remote write unresolved; document queue is fenced')
                binding = registry.get(node)
                if not binding or binding['conversation_id'] not in client['conversation_ids'] or binding['corp_id'] != profile.split(':')[0]:
                    raise PermissionError('register the verified control document before writing its other sections')
                writer = Writer(self.root / 'document-writes', self.api, coordinated=True)
                try:
                    if action == 'document-status':
                        row = writer.db.execute('SELECT payload FROM operations WHERE id=?', (op['operation_id'],)).fetchone()
                        if not row or json.loads(row['payload']) != op:
                            raise Conflict('no matching original document operation; do not create one during reconciliation')
                        return writer.reconcile(op['operation_id'])
                    writer.enqueue(op); writer.drain(node)
                    return writer.status(op['operation_id'])
                finally:
                    writer.db.close()
            raise ValueError('unsupported coordinator action')


def serve(coordinator, host, port, cert=None, key=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never log authentication headers or message bodies.
        def do_POST(self):
            code = 200
            try:
                if self.path != '/v1/stage':
                    raise ValueError('unknown endpoint')
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 2_000_000:
                    raise ValueError('invalid request size')
                data = json.loads(self.rfile.read(size))
                if data.get('coordinator_id') != coordinator.identity:
                    raise Conflict('coordinator identity mismatch; no operation was executed')
                token = self.headers.get('Authorization', '').removeprefix('Bearer ')
                result = coordinator.execute(token, data['action'], data['profile'], data['values'])
                body = {'success': True, 'result': result}
            except PermissionError as exc:
                code, body = 403, {'success': False, 'error': str(exc)}
            except (Conflict, ValueError) as exc:
                code, body = 409, {'success': False, 'error': str(exc)}
            except Exception as exc:
                code, body = 503, {'success': False, 'error': str(exc)}
            body['coordinator_id'] = coordinator.identity
            raw = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw))); self.end_headers()
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass  # Committed remote state and requests remain recoverable.
    server = ThreadingHTTPServer((host, port), Handler)
    if cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key); server.socket = context.wrap_socket(server.socket, server_side=True)
    elif host not in {'127.0.0.1', '::1', 'localhost'}:
        server.server_close()
        raise ValueError('TLS certificate required for a non-loopback bind')
    return server


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', required=True); p.add_argument('--config', required=True)
    p.add_argument('--host', default='127.0.0.1'); p.add_argument('--port', type=int, default=8766)
    p.add_argument('--cert'); p.add_argument('--key')
    args = p.parse_args()
    path = Path(args.config)
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        p.error('server credential config must have mode 600')
    coordinator = Coordinator(args.root, read(path), config_path=path)
    server = serve(coordinator, args.host, args.port, args.cert, args.key)
    print(json.dumps({'coordinator_id': coordinator.identity, 'address': server.server_address}), flush=True)
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close(); coordinator.close()


if __name__ == '__main__':
    main()
