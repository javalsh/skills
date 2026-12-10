"""Authenticated client for the single shared coordinator; never falls back locally."""
import json
import os
from pathlib import Path
import stat
from urllib.parse import urlparse
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

from fact_writer import Dws, Conflict
from shared_stage import gates, operation_id, read, save


def configuration(path=None):
    path = Path(path or os.environ.get('REQ_GROUP_COORDINATOR_CONFIG', '~/.config/req-group/coordinator.json')).expanduser()
    if not path.is_file():
        raise ValueError('configure REQ_GROUP_COORDINATOR_CONFIG; no local stage fallback is permitted')
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError('coordinator credentials must be readable only by their owner (chmod 600)')
    cfg = read(path)
    if not isinstance(cfg, dict) or any(not cfg.get(k) for k in ('endpoint', 'coordinator_id', 'tokens')):
        raise ValueError('coordinator config requires endpoint, coordinator_id and tokens')
    if not isinstance(cfg['endpoint'], str) or not isinstance(cfg['coordinator_id'], str) or not isinstance(cfg['tokens'], dict):
        raise ValueError('invalid coordinator config field types')
    if any(not isinstance(k, str) or not isinstance(v, str) or not v for k, v in cfg['tokens'].items()):
        raise ValueError('invalid coordinator account credential')
    url = urlparse(cfg['endpoint'])
    if (not url.hostname or url.query or url.fragment or
            (url.scheme != 'https' and not (url.scheme == 'http' and url.hostname in {'127.0.0.1', '::1', 'localhost'})) or url.username or url.password):
        raise ValueError('use HTTPS; plain HTTP is allowed only for local simulation')
    return cfg, str(path.resolve())


class StageClient:
    def __init__(self, root, config_path=None):
        self.root = Path(root)
        self.config, self.config_path = configuration(config_path)
        self.api = Dws()  # Canonical URL lookup only; all writes go to the service.

    def call(self, action, profile, values):
        token = self.config.get('tokens', {}).get(profile)
        if not token:
            raise ValueError('no coordinator credential for this exact canonical profile')
        request = Request(self.config['endpoint'].rstrip('/') + '/v1/stage',
                          data=json.dumps({'action': action, 'profile': profile, 'values': values,
                                           'coordinator_id': self.config['coordinator_id']}).encode(),
                          headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}, method='POST')
        try:
            loopback = urlparse(self.config['endpoint']).hostname in {'localhost', '127.0.0.1', '::1'}
            opener = build_opener(ProxyHandler({})) if loopback else build_opener()
            with opener.open(request, timeout=120) as response:
                body = json.load(response)
        except HTTPError as exc:
            try:
                error = json.loads(exc.read()).get('error', 'coordinator refused request')
            except ValueError:
                raise RuntimeError('coordinator/proxy returned a non-JSON error response') from exc
            if exc.code >= 500:
                raise RuntimeError(error) from exc
            raise Conflict(error) from exc
        if body.get('coordinator_id') != self.config['coordinator_id']:
            raise Conflict('coordinator identity changed; do not switch to another server automatically')
        if body.get('success') is not True:
            raise Conflict(body.get('error', 'coordinator failed'))
        return body['result']

    def status(self, *, profile, conversation_id, node_id):
        return self.call('observe', profile, {'conversation_id': conversation_id, 'node_id': node_id})

    def apply(self, *, event, profile, node_id):
        scope = {'corp_id': profile.split(':', 1)[0], 'conversation_id': event['conversation_id'], 'node_id': node_id}
        _, fingerprint = gates().validate_event(event, {**scope, 'epoch': 1}, profile)
        opid = operation_id(event, node_id)
        path = self.root / 'requests' / (opid + '.json')
        old = read(path)
        old_hash = (old.get('event_hash') or gates().validate_event(old['event'], {**scope, 'epoch': 1}, profile)[1]) if old else None
        if old and (old_hash != fingerprint or old['profile'] != profile):
            raise Conflict('persisted original stage request changed')
        request = old or {'operation_id': opid, 'scope': scope, 'profile': profile, 'event': event,
                         'event_hash': fingerprint, 'status': 'prepared'}
        request['event_hash'] = fingerprint
        save(path, request)
        try:
            result = self.call('apply', profile, {'event': event, 'node_id': node_id})
        except Conflict as exc:
            request.update(status='conflict', error=str(exc)); save(path, request)
            raise
        except Exception:
            request.update(status='unknown'); save(path, request)
            raise
        request['status'] = ('committed' if result['status'] in {'committed', 'already_committed'}
                             else 'prepared' if result['status'] == 'retryable' else result['status'])
        save(path, request)
        return result

    def notification(self, *, profile, **values):
        return self.call('notification', profile, values)

    def write_document(self, operation):
        return self.call('write-document', operation['profile'], {'operation': operation})

    def document_status(self, operation):
        return self.call('document-status', operation['profile'], {'operation': operation})
