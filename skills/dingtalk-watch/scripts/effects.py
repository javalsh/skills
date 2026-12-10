"""Check durable side-effect receipts before a task may be reported done."""
import hashlib
import json
from pathlib import Path
import sqlite3


def validate(wd, task):
    wd = Path(wd)
    effects = task.get('effects')
    if not isinstance(effects, list):
        raise ValueError('done task requires explicit effects list (or [] with no_effects_reason)')
    if not effects and not str(task.get('no_effects_reason', '')).strip():
        raise ValueError('empty effects requires no_effects_reason')
    target = json.loads((wd / 'target.json').read_text())
    for item in effects:
        op = item.get('operation_id')
        if not isinstance(op, str) or not op:
            raise ValueError('effect requires operation_id')
        if item.get('kind') == 'outbox':
            path = wd / 'outbox' / (hashlib.sha256(op.encode()).hexdigest() + '.json')
            record = json.loads(path.read_text())
            if (record.get('status') != 'reconciled' or not record.get('message_id')
                    or record.get('op_id') != op or record.get('profile') != target['profile']
                    or record.get('conversation_id') != target['conversation_id']
                    or record.get('sender_id') != target['self_open_id']):
                raise ValueError('outbox effect is not verified for this account/group')
        elif item.get('kind') == 'fact-write':
            database = Path(item['writer_root']).expanduser().resolve() / 'queue.sqlite3'
            with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
                row = db.execute('SELECT payload,status,result,node FROM operations WHERE id=?', (op,)).fetchone()
            if not row:
                raise ValueError('fact-write receipt missing')
            payload, status, result, node = row
            payload, result = json.loads(payload), json.loads(result or '{}')
            if (status != 'done' or result.get('ok') is not True or 'revision_after' not in result
                    or payload.get('profile') != target['profile'] or node != item.get('node_id')):
                raise ValueError('fact-write lacks verified readback for expected document/account')
        else:
            raise ValueError('unsupported effect kind; require outbox or fact-write receipts')
