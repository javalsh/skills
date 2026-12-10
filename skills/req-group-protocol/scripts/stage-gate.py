#!/usr/bin/env python3
"""Validate original watch evidence. Execute shared-stage.py for remote coordination."""
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlparse


TRANSITIONS = {
    "/确认方案": {"② 拆解": "③ 实现"},
    "/已发pre": {"③ 实现": "④ 联调", "④ 联调": "④ 联调"},
    "/已提测": {"④ 联调": "⑤ 上线准备"},
    "/确认上线": {"⑤ 上线准备": "已完成"},
}


PUBLIC_COMMANDS = tuple(TRANSITIONS)


HANDOVER = "/更换写者"


INTAKE = "__intake__"


TRANSITIONS[INTAKE] = {"① 需求接入": "② 拆解"}


AI_LINE = re.compile(r"^\[.+的AI·.+\]")


PHASES = {"① 需求接入", "② 拆解", "③ 实现", "④ 联调", "⑤ 上线准备", "已完成"}


class GateError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def reject(code, message):
    raise GateError(code, message)


def required(value, name):
    if not isinstance(value, str) or not value.strip():
        reject("invalid_input", f"{name} must be a nonempty string")
    return value


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def self_addressed(text, name):
    """Exact leading self address; never interpret an arbitrary name in prose."""
    return (isinstance(name, str) and bool(name.strip())
            and bool(re.match(r"^@" + re.escape(name) + r"(?:\(" + re.escape(name) + r"\))?(?=\s|$)",
                              text.lstrip())))


def executable_command(text):
    """A command is the entire message, optionally preceded by mention tokens."""
    match = re.fullmatch(r"(?:@[^\s@/]+[ \t]+)*(" + "|".join(re.escape(c) for c in PUBLIC_COMMANDS) + r")", text.strip())
    return match.group(1) if match else None


def handover_command(text):
    """Handover is the whole message plus a mandatory nonempty reason."""
    match = re.fullmatch(r"(?:@[^\s@/]+[ \t]+)*" + re.escape(HANDOVER) + r"[ \t]+(.+)", text.strip())
    if not match:
        return None
    reason = match.group(1).strip()
    if not reason or any(c in reason for c in PUBLIC_COMMANDS):
        return None
    return reason


def material_evidence(verified, refs):
    """Validate trusted adapter evidence shape, not the authority of the caller."""
    if verified is not True or not isinstance(refs, list) or not refs:
        reject("materials_missing", "intake requires verified and registered material URLs")
    for ref in refs:
        if not isinstance(ref, str) or not ref.strip():
            reject("materials_missing", "every material reference must be a nonempty HTTP(S) URL")
        parsed = urlparse(ref)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            reject("materials_missing", "every material reference must be an HTTP(S) URL")
    return sorted(set(refs))


def event_from_watch(watch_dir, message_id, canonical_map_file, *, intake=False,
                     materials_verified=False, material_refs=None):
    """Read a watch event and an account-scoped map produced by contact resolution.

    canonical_map_file: {source:'dws',profile,conversation_id,complete:true,
      members:[{corp_id,user_id,open_id}, ...]}. Never fill this mapping by name
    guessing, or reuse another profile's open IDs. Retain the underlying dws
    contact/member responses with the map for operator review.
    """
    directory = Path(watch_dir)
    target = json.loads((directory / "target.json").read_text(encoding="utf-8"))
    profile, cid = target.get("profile"), target.get("conversation_id")
    if not isinstance(profile, str) or ":" not in profile:
        reject("identity_mismatch", "watch target has no full profile")
    corp_id, actor_uid = profile.split(":", 1)
    if target.get("self_user_id") != actor_uid:
        reject("identity_mismatch", "watch self_user_id does not match its full profile")
    mapping = json.loads(Path(canonical_map_file).read_text(encoding="utf-8"))
    if (mapping.get("source") != "dws" or mapping.get("profile") != profile
            or mapping.get("conversation_id") != cid or mapping.get("complete") is not True):
        reject("unverified_mapping", "require complete same-profile canonical member resolution")
    matches = []
    for line in (directory / "events.ndjson").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("type") == "message" and row.get("message_id") == message_id:
            matches.append(row)
    if not matches or any(row != matches[0] for row in matches):
        reject("unverified_event", "message missing or conflicting in stored watch events")
    row = matches[0]
    sender_ids = {m.get("user_id") for m in mapping.get("members", [])
                  if isinstance(m, dict) and m.get("corp_id") == corp_id
                  and m.get("open_id") == row.get("sender_open_dingtalk_id")}
    if len(sender_ids) != 1 or not next(iter(sender_ids)):
        reject("unverified_mapping", "sender open ID has no unique canonical user ID in this profile")
    text = required(row.get("content"), "original event content")
    sender_uid = next(iter(sender_ids))
    is_self = bool(target.get("self_open_id")) and row.get("sender_open_dingtalk_id") == target["self_open_id"]
    claims_path = directory / "outbox-message-claims.json"
    own_claims = json.loads(claims_path.read_text(encoding="utf-8")) if claims_path.exists() else {}
    if AI_LINE.match(text.lstrip()) or (is_self and (message_id in own_claims or row.get("outbox"))):
        reject("not_human", "AI identity lines and local outbox replies cannot authorize a stage gate")
    evidence_kind = "dws-at-index"
    if row.get("at_index") is not True:
        if not (is_self and sender_uid == actor_uid and self_addressed(text, target.get("self_name"))):
            reject("actor_not_mentioned", "require an at-index hit or a same-account exact leading self address")
        evidence_kind = "dws-self-prefix"
    commands = [executable_command(text)] if executable_command(text) else []
    if intake:
        if any(c in text for c in (*PUBLIC_COMMANDS, HANDOVER, "/停止监听")):
            reject("invalid_command", "slash commands cannot authorize initial material intake")
        refs = material_evidence(materials_verified, material_refs)
        command = INTAKE
    elif handover_command(text):
        command = HANDOVER
    elif len(commands) != 1:
        reject("invalid_command", "stored original message must contain exactly one gate command")
    else:
        command = commands[0]
    event = {"source": "dws", "direct": True, "corp_id": corp_id, "conversation_id": cid,
             "message_id": message_id, "sender_user_id": sender_uid,
             "sender_kind": "human",
             "text": text, "command": command, "mentions": [
                 {"corp_id": corp_id, "user_id": actor_uid, "evidence": {
                     "kind": evidence_kind, "profile": profile,
                     "message_id": message_id, "conversation_id": cid}}]}
    if evidence_kind == "dws-self-prefix":
        event["mentions"][0]["evidence"]["self_name"] = target["self_name"]
    if row.get("create_time"):
        event["create_time"] = row["create_time"]  # Locator only; writer re-reads server evidence.
    if intake:
        event.update(materials_verified=True, material_refs=refs)
    return event, profile


def validate_actor( group, actor_profile, epoch=None):
    required(actor_profile, "actor_profile")
    corp_id, sep, user_id = actor_profile.partition(":")
    if not sep or not user_id or corp_id != group["corp_id"]:
        reject("identity_mismatch", "actor must use a canonical profile in this corporation")
    # Retain old generations for durable in-flight claims, not role ownership.
    if epoch is not None and (type(epoch) is not int or epoch != group["epoch"]):
        reject("fenced", "claim generation is stale; read current document/ledger state")
    return user_id


def validate_event( event, group, actor_profile):
    actor_user_id = validate_actor(group, actor_profile)
    if event.get("source") == "verified-materials":
        if (event.get("command") != INTAKE or event.get("corp_id") != group["corp_id"]
                or event.get("conversation_id") != group["conversation_id"]
                or event.get("node_id") != group["node_id"]):
            reject("event_scope", "readiness evidence only authorizes initial intake for this control document")
        material_evidence(event.get("materials_verified"), event.get("material_refs"))
        if event.get("documents_verified") is not True or event.get("materials_registered") is not True:
            reject("materials_missing", "read and register materials and verify all seven fact-source documents first")
        # One operation per group/control document, independent of the discovering role.
        key = [group["corp_id"], group["conversation_id"], group["node_id"], INTAKE]
        expected_id = "ready-intake-" + hashlib.sha256(encoded(key).encode()).hexdigest()
        if event.get("message_id") != expected_id:
            reject("unverified_event", "use shared-stage.py apply-ready-intake to construct the readiness operation")
        return INTAKE, hashlib.sha256(encoded(key).encode()).hexdigest()
    if event.get("source") != "dws" or event.get("direct") is not True:
        reject("unverified_event", "require trusted dws adapter output for the original direct message")
    if event.get("corp_id") != group["corp_id"] or event.get("conversation_id") != group["conversation_id"]:
        reject("event_scope", "event belongs to a different corporation or group")
    mid = required(event.get("message_id"), "message_id")
    required(event.get("sender_user_id"), "canonical sender_user_id")
    text = required(event.get("text"), "original text")
    if event.get("sender_kind") != "human" or AI_LINE.match(text.lstrip()):
        reject("not_human", "AI messages and AI forwarding cannot authorize a stage gate")
    command = event.get("command")
    found = [executable_command(text)] if executable_command(text) else []
    refs = None
    if command == INTAKE:
        if any(c in text for c in (*PUBLIC_COMMANDS, HANDOVER, "/停止监听")):
            reject("invalid_command", "slash commands cannot authorize initial material intake")
        refs = material_evidence(event.get("materials_verified"), event.get("material_refs"))
    elif command == HANDOVER:
        if not handover_command(text):
            reject("invalid_command", "handover requires the literal /更换写者 command plus a nonempty reason")
    elif command not in PUBLIC_COMMANDS or found != [command]:
        reject("invalid_command", "require exactly one supported literal gate command in original text")
    verified = False
    for mention in event.get("mentions", []):
        if not isinstance(mention, dict):
            continue
        evidence = mention.get("evidence", {})
        if not isinstance(evidence, dict):
            continue
        addressed = evidence.get("kind") in {"dws-at-index", "dws-structured-at"}
        if evidence.get("kind") == "dws-self-prefix":
            addressed = (event["sender_user_id"] == actor_user_id
                         and self_addressed(text, evidence.get("self_name")))
        if (mention.get("corp_id") == group["corp_id"]
                and mention.get("user_id") == actor_user_id
                and addressed
                and evidence.get("profile") == actor_profile
                and evidence.get("message_id") == mid
                and evidence.get("conversation_id") == group["conversation_id"]):
            verified = True
    if not verified:
        reject("actor_not_mentioned", "require a verified true @ or the sender's exact leading self address")
    # Mention ordering is deliberately absent from the idempotency fingerprint.
    content = {k: event[k] for k in ("corp_id", "conversation_id", "message_id",
                                    "sender_user_id", "sender_kind", "text", "command")}
    if refs is not None:
        content.update(materials_verified=True, material_refs=refs)
    return command, hashlib.sha256(encoded(content).encode()).hexdigest()


if __name__ == '__main__':
    print(encoded({'success': False, 'error': {'code': 'local_gate_retired',
        'message': 'Use shared-stage.py apply-from-watch/apply-ready-intake/observe. Local claims cannot coordinate hosts.'}}))
    sys.exit(1)
