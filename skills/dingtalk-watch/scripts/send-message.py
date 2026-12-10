#!/usr/bin/env python3
"""Durable outbox for one authorized group reply; unknown sends are never resent."""
import argparse
import datetime
import fcntl
import hashlib
import json
import os
import re
import subprocess

from watch_common import (HistoryFetchError, atomic_json, fetch_messages, ingest,
                          iso, now8, parse_stamp)

MATCH_WINDOW_SECONDS = 300
CLOCK_SKEW_SECONDS = 5


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def projected_text(text):
    # dws im.message-list.v1 projects text paragraph breaks to one space. Keep
    # internal characters/spaces exact; only discard service-trimmed tails.
    # DingTalk renders newline runs as markdown hard breaks (trailing spaces +
    # newline), collapses consecutive newlines, and drops breaks before list
    # items; the readback no longer preserves original whitespace structure.
    # Fold any whitespace/newline run to one space so readbacks compare equal;
    # all non-whitespace characters stay exact.
    return re.sub(r'[ \t\r\n]+', ' ', text).rstrip(' \t')


def operation_path(wd, op_id):
    return os.path.join(wd, "outbox", digest(op_id) + ".json")


def mention_text(text, at_ids):
    """Bind each declared user mention to its required body placeholder."""
    ids = list(dict.fromkeys(v.strip() for v in at_ids if v.strip()))
    if any(re.search(r'[\s<>,]', value) or value == 'all' for value in ids):
        raise ValueError('invalid member openDingTalkId')
    undeclared = set(re.findall(r'<@([^<>]+)>', text)) - set(ids)
    if undeclared:
        raise ValueError('body contains undeclared mention placeholders')
    missing = ['<@' + value + '>' for value in ids if '<@' + value + '>' not in text]
    if missing:
        # Keep identity and the second-line fact-source marker in place.
        text = text.rstrip('\n') + '\n' + ' '.join(missing)
    return text, ids


def body_pattern(text, names):
    """Allow only mention rendering and labels added around originally bare URLs."""
    tokens = re.compile(r'<@([^<>]+)>|https?://[^\s<>\"\]\)]+')
    parts, cursor = [], 0
    for match in tokens.finditer(text):
        parts.append(re.escape(text[cursor:match.start()]))
        literal = match.group(0)
        if match.group(1):
            member = names.get(match.group(1), {})
            if isinstance(member, str):
                member = {'name': member}
            name, nick = member.get('name'), member.get('nick')
            choices = [literal]
            if name:
                choices += ['@' + name, '@' + name + '(' + name + ')']
                if nick:
                    choices += ['@' + name + '(' + nick + ')']
            parts.append('(?:' + '|'.join(re.escape(v) for v in choices) + ')')
        elif match.start() and text[match.start()-1] == '(':
            parts.append(re.escape(literal))  # Existing Markdown labels remain exact.
        else:
            escaped = re.escape(literal)
            parts.append('(?:' + escaped + r'|\[[^\]\r\n]*\]\(' + escaped + r'\))')
        cursor = match.end()
    parts.append(re.escape(text[cursor:]))
    return ''.join(parts)


def request_record(target, op_id, text, at_ids):
    source_text, source_ids = text, list(at_ids)
    text, at_ids = mention_text(text, at_ids)
    names = {m['open_id']: {'name': m['name'], 'nick': m.get('nick')} for m in target.get('members', [])
             if m.get('open_id') in at_ids and m.get('name')}
    params = {"profile": target["profile"], "conversation_id": target["conversation_id"],
              "text": text, "at_open_dingtalk_ids": at_ids}
    return {"op_id": op_id, **params, "sender_id": target["self_open_id"],
            "body_hash": digest(text), "hash": digest(json.dumps(params, sort_keys=True, ensure_ascii=False)),
            "idempotency_key": digest(target["profile"] + "\0" + target["conversation_id"] + "\0" + op_id),
            "projection_text": projected_text(text), "source_text": source_text,
            "source_at_ids": source_ids, "mention_names": names,
            "readback_patterns": [body_pattern(text, names), body_pattern(projected_text(text), names)],
            "status": "prepared", "created_at": iso(now8())}


def body_matches(record, text):
    text = text or ''
    return (text == record['text'] or projected_text(text) == projected_text(record['text'])
            or any(re.fullmatch(p, candidate) for p in record.get('readback_patterns', [])
                   for candidate in (text, projected_text(text))))


def mismatch_diagnostics(record, messages, lower, upper):
    """Bounded, redacted evidence: never persist candidate bodies or identities."""
    rows = []
    for message in messages[:50]:
        stamp = parse_stamp(message.get('createTime'))
        text = message.get('text') or ''
        rows.append({'message_hash': digest(message.get('messageId') or ''),
                     'sender_matches': message.get('senderId') == record['sender_id'],
                     'group_matches': message.get('conversationId', record['conversation_id']) == record['conversation_id'],
                     'time_matches': bool(stamp and lower <= stamp <= upper),
                     'body_matches': body_matches(record, text),
                     'body_length': len(text), 'body_hash': digest(text)})
    return {'candidate_count': len(messages), 'sample_limit': 50, 'candidates': rows,
            'expected_body_length': len(record['text']), 'checked_at': iso(now8())}


def query_delivery(record):
    """Read-only task diagnostics; bind via server messageRef when available.

    Newer CLI (+messages-query-send-status) returns messageRef tying our
    openTaskId to a real openMessageId; verify conversation before trusting it.
    Older CLI path is kept as fallback without binding proof.
    """
    if not record.get('open_task_id'):
        return {'status': 'unavailable', 'reason': 'no_open_task_id'}
    for cli_path in (['chat', '+messages-query-send-status'], ['chat', 'message', 'query-send-status']):
        try:
            response = subprocess.run(['dws', *cli_path,
                '--open-task-id', record['open_task_id'], '--profile', record['profile'],
                '--format', 'json'], capture_output=True, text=True, timeout=30, check=False)
            payload = json.loads(response.stdout or '{}')
            if not isinstance(payload, dict):
                raise ValueError('unexpected response shape')
            ok = response.returncode == 0 and not payload.get('error') and payload.get('success') is not False and payload.get('ok') is not False
            if not ok:
                continue
            ref = payload.get('messageRef') or {}
            bound = ref.get('openMessageId') if ref.get('openConversationId') == record['conversation_id'] else None
            return {'status': 'queried', 'exit_code': response.returncode,
                    'response_keys': sorted(payload),
                    'result_type': type(payload.get('result')).__name__,
                    'binding_verified': bool(bound), 'bound_message_id': bound}
        except (OSError, subprocess.TimeoutExpired, ValueError):
            continue
    return {'status': 'query_failed', 'binding_verified': False}


def _task_id(response):
    node = response
    for _ in range(5):
        if not isinstance(node, dict) or node.get("success") is False or node.get("ok") is False or node.get("error"):
            return None
        if node.get("openTaskId"):
            return node["openTaskId"]
        node = node.get("result")
    return None


def reconcile(wd, target, record, path):
    if record["status"] in ("reconciled", "prepared"):
        return record
    started = datetime.datetime.fromisoformat(record.get("send_started_at") or record["created_at"])
    lower = started - datetime.timedelta(seconds=CLOCK_SKEW_SECONDS)
    upper = started + datetime.timedelta(seconds=MATCH_WINDOW_SECONDS)
    record['delivery_query'] = query_delivery(record)
    try:
        messages = fetch_messages(target, since=lower.strftime("%Y-%m-%d %H:%M:%S"))
    except (HistoryFetchError, OSError) as exc:
        record.update(status="unknown", reconcile_error=str(exc), updated_at=iso(now8()))
        atomic_json(path, record)
        return record
    matches = {m["messageId"]: m for m in messages
               if m.get("senderId") == record["sender_id"]
               and m.get("conversationId", record["conversation_id"]) == record["conversation_id"]
               and body_matches(record, m.get('text'))
               and parse_stamp(m.get('createTime')) is not None
               and lower <= parse_stamp(m['createTime']) <= upper}
    record['reconcile_diagnostics'] = mismatch_diagnostics(record, messages, lower, upper)
    if len(matches) != 1 and record['delivery_query'].get('bound_message_id'):
        bound = record['delivery_query']['bound_message_id']
        bound_matches = {m['messageId']: m for m in messages
                         if m.get('messageId') == bound
                         and m.get('senderId') == record['sender_id']
                         and m.get('conversationId', record['conversation_id']) == record['conversation_id']}
        if len(bound_matches) == 1:
            matches = bound_matches
    if len(matches) != 1:
        record.update(status="unknown", reconcile_error="no_unique_exact_match", candidate_ids=sorted(matches),
                      updated_at=iso(now8()))
        atomic_json(path, record)
        return record
    message = next(iter(matches.values()))
    # Correlation is conservative: another local operation must not claim the
    # same identical message. Separate op locks alone would allow that race.
    with open(os.path.join(wd, ".outbox-reconcile.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        claims_path = os.path.join(wd, "outbox-message-claims.json")
        if os.path.exists(claims_path):
            with open(claims_path, encoding="utf-8") as source:
                claims = json.load(source)
        else:
            claims = {}
        owner = claims.get(message["messageId"])
        if owner is not None and owner != record["op_id"]:
            record.update(status="unknown", reconcile_error="message_claimed_by_other_operation", updated_at=iso(now8()))
            atomic_json(path, record)
            return record
        claims[message["messageId"]] = record["op_id"]
        atomic_json(claims_path, claims)
        ingest(wd, target, [message], tag="outbox")
        record.update(status="reconciled", message_id=message["messageId"],
                      reconcile_error=None, updated_at=iso(now8()))
        atomic_json(path, record)
    return record


def send_message(wd, op_id, text=None, at_ids=None, reconcile_only=False, after_send=None, defer_reconcile=False,
                 members=None, message_kind="reply", trigger_message_id=None, origin_operation=None, role_evidence=None):
    """A repeat op_id reconciles, including after death between send and receipt.

    after_send is a local test injection point. No timeout/error path retries a
    remote write. The CLI's idempotency key is defense in depth, not permission
    to resend an operation whose outcome is unknown.
    """
    if not op_id or len(op_id) > 200:
        raise ValueError("op-id must contain 1..200 characters")
    with open(os.path.join(wd, "target.json"), encoding="utf-8") as source:
        target = json.load(source)
    if members is not None:
        target['members'] = members
    if role_evidence is not None:
        target['roster'] = role_evidence
    directory = os.path.join(wd, "outbox")
    os.makedirs(directory, exist_ok=True)
    path = operation_path(wd, op_id)
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        record = None
        if os.path.exists(path):
            with open(path, encoding="utf-8") as source:
                record = json.load(source)
            if (record["profile"] != target["profile"] or record["conversation_id"] != target["conversation_id"]
                    or record["sender_id"] != target["self_open_id"]):
                raise ValueError("outbox account/group/sender perspective differs from the active instance")
            if text is not None:
                legacy = {"profile": target['profile'], "conversation_id": target['conversation_id'],
                          "text": text, "at_open_dingtalk_ids": at_ids or []}
                legacy_hash = digest(json.dumps(legacy, sort_keys=True, ensure_ascii=False))
                same_source = (text == record.get("source_text") and list(at_ids or []) == record.get("source_at_ids")
                               and trigger_message_id == record.get("trigger_message_id") and origin_operation == record.get("origin_operation"))
                if not same_source and legacy_hash != record['hash'] and request_record(target, op_id, text, at_ids or [])["hash"] != record["hash"]:
                    raise ValueError("op-id already exists with different content or recipients")
            if record['status'] != 'prepared' or reconcile_only or text is None:
                return record if defer_reconcile and not reconcile_only else reconcile(wd, target, record, path)
            # prepared is durably before the sending marker, hence before API
            # invocation. Explicit same-body continuation is safe; read-only
            # reconciliation still cannot initiate a send.
        if reconcile_only:
            raise ValueError("unknown op-id; reconcile cannot create/send an operation")
        if record is None:
            role_label = target.get('role_label') or {'product': '产品', 'frontend': '前端', 'backend': '后端', 'qa': '测试'}.get(target.get('role'))
            identity = '[' + target['self_name'] + '的AI·' + str(role_label) + ']'
            if message_kind == 'requirement-link':
                if target.get('role') != 'product' or at_ids or not re.fullmatch(r'https?://[^\s<>]+', text or ''):
                    raise ValueError('requirement-link requires a product instance, one HTTP(S) URL and no recipients')
            elif message_kind != 'reply' or not role_label or not text or not text.startswith(identity):
                raise ValueError("text must start with the instance AI identity line")
            original_text = text
            from ai_policy import outgoing
            text = outgoing(wd, target, op_id, text, at_ids or [], trigger_message_id, origin_operation)
            record = request_record(target, op_id, text, at_ids or [])
            record.update(source_text=original_text, trigger_message_id=trigger_message_id, origin_operation=origin_operation)
            record["message_kind"] = message_kind
            atomic_json(path, record)
        # The uncertain interval starts before executing the command. A crash
        # here may mean no send occurred; recovery must still never guess/retry.
        record.update(status="sending", send_started_at=iso(now8()))
        atomic_json(path, record)
        cmd = ["dws", "chat", "+messages-send", "--chat-id", record["conversation_id"],
               "--profile", record["profile"], "--markdown", record['text'],
               "--idempotency-key", record["idempotency_key"], "--yes", "--format", "json"]
        if record["at_open_dingtalk_ids"]:
            cmd.extend(["--at-open-dingtalk-ids", ",".join(record["at_open_dingtalk_ids"])])
        try:
            response = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
            if after_send:
                after_send()
            payload = json.loads(response.stdout or "{}")
            if not isinstance(payload, dict):
                raise ValueError("send response must be an object")
            record["send_response"] = payload
            task_id = _task_id(payload) if response.returncode == 0 else None
            record.update(status="accepted" if task_id else "unknown", open_task_id=task_id,
                          send_exit_code=response.returncode, updated_at=iso(now8()))
            if not task_id:
                record["send_error"] = payload.get("error") or response.stderr or "send returned no openTaskId"
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            record.update(status="unknown", send_error=str(exc), updated_at=iso(now8()))
        atomic_json(path, record)
        return record if defer_reconcile else reconcile(wd, target, record, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch-dir", required=True)
    parser.add_argument("--op-id", required=True, help="Stable task/action ID; reuse to reconcile, never invent a retry ID")
    body = parser.add_mutually_exclusive_group()
    body.add_argument("--text")
    body.add_argument("--text-file")
    parser.add_argument("--at-open-dingtalk-ids", default="")
    parser.add_argument("--trigger-message-id", help="Original transcript message for AI-directed replies")
    parser.add_argument("--message-kind", choices=("reply", "requirement-link"), default="reply")
    parser.add_argument("--reconcile", action="store_true", help="Only query history; never send")
    parser.add_argument("--defer-reconcile", action="store_true", help="Persist acceptance for system announcements; reconcile later")
    parser.add_argument("--yes", action="store_true", help="The group send is already authorized")
    args = parser.parse_args()
    if not args.reconcile and not args.yes:
        parser.error("send requires prior authorization and --yes; --reconcile is read-only remotely")
    try:
        if args.text_file:
            with open(args.text_file, encoding="utf-8") as source:
                text = source.read()
        else:
            text = args.text
        result = send_message(args.watch_dir, args.op_id, text,
                              [v for v in args.at_open_dingtalk_ids.split(",") if v], args.reconcile,
                              defer_reconcile=args.defer_reconcile, message_kind=args.message_kind, trigger_message_id=args.trigger_message_id)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["status"] == "reconciled" or (args.defer_reconcile and result["status"] == "accepted") else 2
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "blocked", "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
