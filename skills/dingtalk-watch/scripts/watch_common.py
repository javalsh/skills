"""Shared by watch_filter.py (daemon) and start.sh: trigger rules, ndjson io, REST backfill."""
import datetime
import contextlib
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid

IDENTITY_RE = re.compile(r"^\[.+的AI·.+\]")
DONE_EMOJI = "已完成"

# 哨兵租约：会话持有者续租，判定「有人在岗」；心跳过期即视为失联
LEASE_INTERVAL = 15
LEASE_MAX_AGE = 90

# 服务端 at 索引：API 发的 @ 在正文投影里没有 `@名(名)` 指纹，只有索引认得出来
AT_INDEX_LOOKBACK = 900      # 查询窗口回看时长（秒）
AT_INDEX_MIN_INTERVAL = 10   # 两次查询的最小间隔（秒）
AT_INDEX_RECHECK_AFTER = 20  # 未命中时的复查等待（秒）
AT_INDEX_RETRY_MAX = 300

TZ8 = datetime.timezone(datetime.timedelta(hours=8))


def append(path, obj):
    with queue_lock(os.path.dirname(path)):
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())


def load_ndjson(path):
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    return out


def atomic_json(path, value):
    """Publish complete JSON, including when two callers have different temp files."""
    tmp = f"{path}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        # Persist the rename as well as the file contents on supported filesystems.
        directory = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


@contextlib.contextmanager
def queue_lock(wd):
    with open(os.path.join(wd, ".queue.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _acknowledged(wd, events):
    """Migrate the old transcript cursor once; late at-index events remain visible."""
    path = os.path.join(wd, "acknowledged.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return set(json.load(f))
    try:
        with open(os.path.join(wd, "cursor")) as f:
            cursor = int(f.read().strip() or 0)
    except FileNotFoundError:
        cursor = 0
    ids = {e["message_id"] for e in events if e.get("type") == "message"
           and e.get("message_id") and e.get("seq", 0) <= cursor}
    atomic_json(path, sorted(ids))
    return ids


def _claims(wd):
    path = os.path.join(wd, "dispatch-claims.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return {mid: claim for mid, claim in json.load(f).items()
                if claim["expires_at"] > time.time()}


def pending_events(wd, include_claimed=True):
    with queue_lock(wd):
        events = load_ndjson(os.path.join(wd, "events.ndjson"))
        acked = _acknowledged(wd, events)
        claimed = {} if include_claimed else _claims(wd)
        return [e for e in events if e.get("type") == "message" and e.get("message_id")
                and e["message_id"] not in acked and e["message_id"] not in claimed]


def prepare_restart(wd):
    """Remove stop markers and reclaim pending work only when no sentinel is online."""
    with queue_lock(wd):
        try:
            os.unlink(os.path.join(wd, 'stop-requested.json'))
        except FileNotFoundError:
            pass
        path = os.path.join(wd, "events.ndjson")
        events = load_ndjson(path)
        acked = _acknowledged(wd, events)
        takeover = lease_state(wd)[0] != "online"
        bridge_path = os.path.join(wd, 'codex-bridge', 'state.json')
        with open(bridge_path) if os.path.exists(bridge_path) else contextlib.nullcontext(None) as source:
            active_wake = json.load(source).get('active_token') if source else None
        if takeover and not active_wake:
            atomic_json(os.path.join(wd, "dispatch-claims.json"), {})
        kept = []
        for event in events:
            if event.get("type") == "stopped":
                continue
            if takeover and event.get("type") == "message" and event.get("message_id") not in acked:
                event["backlog"] = True
            kept.append(event)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for event in kept:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
        os.replace(tmp, path)


def create_snapshot(wd, claim=False, ttl=120):
    if not 1 <= ttl <= 3600:
        raise ValueError("claim ttl must be between 1 and 3600 seconds")
    with queue_lock(wd):
        transcript = load_ndjson(os.path.join(wd, "transcript.ndjson"))
        events = load_ndjson(os.path.join(wd, "events.ndjson"))
        acked = _acknowledged(wd, events)
        claims = _claims(wd)
        pending = [e for e in events if e.get("type") == "message" and e.get("message_id")
                   and e["message_id"] not in acked
                   and (not claim or e["message_id"] not in claims)]
        token = uuid.uuid4().hex
        expires_at = time.time() + ttl if claim else None
        snapshot = {"token": token, "seq": max((m.get("seq", 0) for m in transcript), default=0),
                    "message_ids": sorted({e["message_id"] for e in pending}),
                    "created_at": time.time(), "expires_at": expires_at}
        directory = os.path.join(wd, "snapshots")
        os.makedirs(directory, exist_ok=True)
        atomic_json(os.path.join(directory, token + ".json"), snapshot)
        if claim:
            for mid in snapshot["message_ids"]:
                claims[mid] = {"token": token, "expires_at": expires_at}
            atomic_json(os.path.join(wd, "dispatch-claims.json"), claims)
        return transcript, pending, snapshot


def finish_snapshot(wd, token, acknowledge):
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("a snapshot token printed by context.sh is required")
    with queue_lock(wd):
        with open(os.path.join(wd, "snapshots", token + ".json"), encoding="utf-8") as f:
            snapshot = json.load(f)
        claims = _claims(wd)
        for mid in snapshot["message_ids"]:
            if claims.get(mid, {}).get("token") == token:
                claims.pop(mid)
        atomic_json(os.path.join(wd, "dispatch-claims.json"), claims)
        if acknowledge:
            events = load_ndjson(os.path.join(wd, "events.ndjson"))
            acked = _acknowledged(wd, events)
            acked.update(snapshot["message_ids"])
            atomic_json(os.path.join(wd, "acknowledged.json"), sorted(acked))
            path = os.path.join(wd, "cursor")
            with open(path) as f:
                cursor = max(int(f.read().strip() or 0), snapshot["seq"])
            # Atomic integer replacement also keeps existing cursor readers safe.
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                f.write(str(cursor))
            os.replace(tmp, path)
            return cursor
        return None


QUEUE_COMMANDS = ('/插话', '/取消任务', '/查询任务进度')


def queue_command(content):
    """整行队列口令（可前置 @ 名单），返回口令名；正文中间出现不算。"""
    first_line = (content or '').strip().split('\n', 1)[0]
    match = re.match(r'(?:@[^\s@/]+[ \t]+)*(' + '|'.join(re.escape(c) for c in QUEUE_COMMANDS) + r')(?=\s|$)', first_line)
    return match.group(1) if match else None


def mention_decision(content, is_self, self_name, via_at=False, own_outbox=False):
    """Share mention precedence between live ingestion, history and repair."""
    first_line = content.strip().split("\n", 1)[0]
    if is_self and (own_outbox or IDENTITY_RE.match(first_line)):
        action, reason = "ignore", "self_outbox" if own_outbox else "self_ai_identity"
    elif is_self and content.strip() == "/停止监听":
        action, reason = "stop", "self_stop"
    elif via_at:
        action, reason = "trigger", "at_index"
    elif is_self and re.match(rf"^@{re.escape(self_name)}(?:\({re.escape(self_name)}\))?(\s|$)", first_line):
        action, reason = "trigger", "legacy_self_prefix"
    else:
        action, reason = "ignore", "no_mention_evidence"
    if (action == 'trigger' and not IDENTITY_RE.match(first_line)
            and re.fullmatch(r'(?:@[^\s@/]+[ \t]+)*/唤醒AI', content.strip())):
        action, reason = 'wake', 'human_recovery_command'
    return {"action": action, "reason": reason, "version": 4}


def classify(content, is_self, self_name):
    """Compatibility entry point for callers without index/outbox evidence."""
    action = mention_decision(content, is_self, self_name)["action"]
    return None if action == "ignore" else action


def own_message_ids(wd):
    path = os.path.join(wd, "outbox-message-claims.json")
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as source:
        return set(json.load(source))


def completed_message_ids(wd):
    path = os.path.join(wd, "tasks.json")
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as source:
        tasks = json.load(source).get("tasks", [])
    return {task.get("trigger_message_id") or task.get("message_id") for task in tasks
            if task.get("status") == "done"} - {None}


def self_marked_done(msg, self_name):
    for d in (msg.get("reactions") or {}).get("details", []):
        if d.get("emoji") == DONE_EMOJI and self_name in (d.get("replyUsers") or []):
            return True
    return False


class HistoryFetchError(RuntimeError):
    pass


def fetch_messages(target, since=None, limit=None):
    """REST read of group messages; since -> everything newer than that time, else the latest `limit`."""
    cmd = ["dws", "chat", "+chat-messages", "--group", target["conversation_id"],
           "--profile", target["profile"], "-f", "json"]
    if since:
        cmd += ["--time", since, "--direction", "newer", "--page-all", "--page-limit", "500"]
    else:
        cmd += ["--limit", str(limit or 20)]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
        d = json.loads(result.stdout or "{}")
    except Exception as e:
        raise HistoryFetchError(f"history fetch failed: {e}") from e
    if not isinstance(d, dict):
        raise HistoryFetchError("history response must be an object")
    if result.returncode or d.get("error") or d.get("ok") is False or d.get("success") is False:
        raise HistoryFetchError(f"history command failed (exit={result.returncode}): {d.get('error') or result.stderr}")
    if not isinstance(d.get("messages"), list):
        raise HistoryFetchError("history response has no messages array")
    if d.get("partial") or d.get("failedCount", 0) or d.get("failures"):
        raise HistoryFetchError(f"history response partial: {d.get('stopReason')}")
    if since and (d.get("complete") is not True or d.get("paginationKnown") is not True
                  or d.get("hasMore") is not False):
        raise HistoryFetchError(f"page-all completeness unproven: {d.get('stopReason')}")
    msgs = d["messages"]
    if any(not isinstance(m, dict) or not m.get("messageId") or not parse_stamp(m.get("createTime")) for m in msgs):
        raise HistoryFetchError("history contains a message without a valid id/time")
    msgs.sort(key=lambda m: (m.get("createTime", ""), m.get("messageId", "")))
    return msgs


def now8():
    return datetime.datetime.now(TZ8)


def iso(dt):
    return dt.isoformat(timespec="seconds")


def parse_stamp(s):
    """'2026-11-04 14:55:06' -> datetime(TZ8)，解析不了返回 None。"""
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ8)
    except (TypeError, ValueError):
        return None


def at_index_ids(target, start, end, limit=100, max_pages=5, require_complete=False):
    """服务端 at 索引里、@ 了我们的消息 id 集合（start/end 为 ISO-8601 字符串）。

    客户端点选器选出的 @ 和 API 用 --at-open-dingtalk-ids 发的 @ 都会进索引，
    所以索引命中即代表「这条消息真的 @ 了我们」，与正文有没有 `@名(名)` 指纹无关。
    """
    ids = set()
    cursor = "0"
    cursors = set()
    for _ in range(max_pages):
        if cursor in cursors:
            if require_complete:
                raise HistoryFetchError("at-index cursor repeated")
            break
        cursors.add(cursor)
        cmd = ["dws", "chat", "message", "search-advanced",
               "--at-ids", target["self_open_id"],
               "--conversation-ids", target["conversation_id"],
               "--profile", target["profile"],
               "--start", start, "--end", end,
               "--limit", str(limit), "--cursor", cursor, "-f", "json"]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
            d = json.loads(result.stdout or "{}")
            if not isinstance(d, dict):
                raise HistoryFetchError("at-index response must be an object")
            if result.returncode or d.get("error") or d.get("success") is False:
                raise HistoryFetchError("at-index command failed")
        except Exception as e:
            if require_complete:
                raise HistoryFetchError(f"at-index failed: {e}") from e
            sys.stderr.write(f"[at-index] query failed: {e}\n")
            break
        res = d.get("result") or {}
        if not isinstance(res, dict):
            raise HistoryFetchError("at-index result must be an object")
        if require_complete and not isinstance(res.get("hasMore"), bool):
            raise HistoryFetchError("at-index pagination completeness unproven")
        for c in res.get("conversationMessagesList") or []:
            for m in c.get("messages") or []:
                mid = m.get("openMessageId")
                if mid:
                    ids.add(mid)
        if not res.get("hasMore"):
            return ids
        cursor = res.get("nextCursor")
        if cursor is not None and type(cursor) not in (str, int):
            raise HistoryFetchError("at-index invalid cursor")
        if not cursor:
            if require_complete:
                raise HistoryFetchError("at-index hasMore without nextCursor")
            break
        cursor = str(cursor)
    if require_complete:
        raise HistoryFetchError("at-index page limit reached")
    return ids


class AtIndex:
    """at 索引缓存：识别正文里没有 `@名(名)` 指纹的 API @。

    查询结果按时间窗口缓存；候选在完整复查成功后结束，查询失败保留并退避重试。
    """

    def __init__(self, target, lookback=AT_INDEX_LOOKBACK, min_interval=AT_INDEX_MIN_INTERVAL):
        self.target = target
        self.lookback = lookback
        self.min_interval = min_interval
        self.ids = set()
        self.last_query = 0.0
        self.pending = {}
        self.next_query_at = 0.0
        self.last_error = None
        self.failures = 0

    def refresh(self, until=None):
        now = time.time()
        if now < self.next_query_at:
            return False
        end = until or now8()
        start = end - datetime.timedelta(seconds=self.lookback)
        if self.pending:
            # Failed candidates may outlive the usual fifteen-minute window.
            oldest = datetime.datetime.fromtimestamp(min(self.pending.values()), TZ8)
            start = min(start, oldest - datetime.timedelta(seconds=self.lookback))
        self.last_query = now
        try:
            ids = at_index_ids(self.target, iso(start), iso(end), require_complete=True)
        except (HistoryFetchError, OSError, ValueError) as exc:
            self.failures += 1
            self.last_error = str(exc)
            self.next_query_at = time.time() + min(AT_INDEX_RETRY_MAX, max(1, self.min_interval) * 2 ** min(self.failures - 1, 10))
            sys.stderr.write(f"[at-index] retry scheduled, candidates retained: {exc}\n")
            return False
        self.ids |= ids
        self.failures = 0
        self.last_error = None
        self.next_query_at = time.time() + self.min_interval
        return True

    def check(self, message_id):
        """这条消息是不是 @ 了我们。查不到先挂起，等复查。"""
        if not message_id:
            return False
        if message_id in self.ids:
            return True
        self.pending.setdefault(message_id, time.time())
        if self.refresh() and message_id in self.ids:
            self.pending.pop(message_id, None)
            return True
        return False

    def resolve_due(self):
        """完整复查后返回命中 ID；限流或失败不删除任何候选。"""
        now = time.time()
        due = [mid for mid, seen in self.pending.items() if now - seen >= AT_INDEX_RECHECK_AFTER]
        if not due:
            return set()
        if not self.refresh():
            return set()
        hits = {mid for mid in due if mid in self.ids}
        for mid in due:
            self.pending.pop(mid, None)
        return hits

    def status(self):
        return {"pending_count": len(self.pending), "last_error": self.last_error,
                "failures": self.failures, "next_query_at": self.next_query_at,
                "oldest_pending_at": min(self.pending.values(), default=None), "updated_at": time.time()}


def _atomic_ndjson(path, records):
    tmp = f"{path}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        directory = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def ingest(wd, target, msgs, seen=None, seq=0, tag="history", at_ids=None):
    """One durable, cross-process messageId gate for live/history/outbox records.

    The caller's seen/seq cache is never authoritative. Replaying an existing
    transcript row can repair an event lost between the two atomic replacements.
    A delayed at-index hit can similarly add the event without duplicating the row.
    """
    transcript = os.path.join(wd, "transcript.ndjson")
    events_path = os.path.join(wd, "events.ndjson")
    at_ids = at_ids or set()
    n_new = n_ev = 0
    transcript_changed = events_changed = False
    stop_seen = False
    with queue_lock(wd):
        records = load_ndjson(transcript)
        events = load_ndjson(events_path)
        by_id = {r["message_id"]: r for r in records if r.get("message_id")}
        event_ids = {e["message_id"] for e in events if e.get("message_id")}
        event_by_id = {e["message_id"]: e for e in events if e.get("type") == "message" and e.get("message_id")}
        # Migrate legacy cursors before adding late events below that cursor.
        handled_ids = _acknowledged(wd, events) | completed_message_ids(wd)
        own_ids = own_message_ids(wd)
        seq = max((r.get("seq", 0) for r in records), default=0)
        for m in msgs:
            mid = m.get("messageId")
            if not mid:
                continue
            rec = by_id.get(mid)
            if rec is None:
                seq += 1
                n_new += 1
                rec = {"seq": seq, "message_id": mid, "create_time": m.get("createTime"),
                       "sender": m.get("sender"), "sender_open_dingtalk_id": m.get("senderId"),
                       "content": m.get("text") or "", "self": m.get("senderId") == target["self_open_id"],
                       tag: True}
                quoted = normalize_quoted(m)
                if quoted:
                    rec["quoted"] = quoted
                records.append(rec)
                by_id[mid] = rec
                transcript_changed = True
            else:
                for local, remote in (("create_time", "createTime"), ("sender", "sender"),
                                      ("sender_open_dingtalk_id", "senderId"), ("content", "text")):
                    if not rec.get(local) and m.get(remote):
                        rec[local] = m[remote]
                        transcript_changed = True
                if not rec.get("quoted"):
                    quoted = normalize_quoted(m)
                    if quoted:
                        rec["quoted"] = quoted
                        transcript_changed = True
            is_self = rec.get("sender_open_dingtalk_id") == target["self_open_id"]
            if rec.get("self") != is_self:
                rec["self"] = is_self
                transcript_changed = True
            if mid in at_ids and not rec.get("at_index"):
                rec["at_index"] = True
                transcript_changed = True
            if tag == "outbox" and is_self and not rec.get("outbox"):
                rec["outbox"] = True
                transcript_changed = True
            via_at = bool(rec.get("at_index"))
            decision = mention_decision(rec.get("content") or "", is_self, target["self_name"],
                                        via_at, mid in own_ids or rec.get("outbox", False))
            if self_marked_done(m, target["self_name"]) and not rec.get("self_marked_done"):
                rec["self_marked_done"] = True
                transcript_changed = True
            if decision["action"] == "trigger" and (mid in handled_ids or rec.get("self_marked_done")):
                decision = {**decision, "action": "ignore", "reason": "already_handled"}
            if rec.get("trigger_decision") != decision:
                rec["trigger_decision"] = decision
                transcript_changed = True
            kind = decision["action"]
            existing = event_by_id.get(mid)
            if existing:
                for key in ("create_time", "sender", "sender_open_dingtalk_id", "content"):
                    if not existing.get(key) and rec.get(key):
                        existing[key] = rec[key]
                        events_changed = True
                if not existing.get("quoted") and rec.get("quoted"):
                    existing["quoted"] = rec["quoted"]
                    events_changed = True
                if via_at and not existing.get("at_index"):
                    existing["at_index"] = True
                    events_changed = True
                command = queue_command(rec.get("content") or "")
                if command and not existing.get("queue_command"):
                    existing["queue_command"] = command
                    events_changed = True
            if kind == "stop":
                if tag == "live" or (m.get("createTime") or "") > (target.get("started_at") or ""):
                    stop_seen = True
            elif kind == 'wake' and mid not in event_ids:
                # Old history must not resurrect a prior listener generation.
                stamp = rec.get('create_time')
                if ((stamp and stamp >= (target.get('started_at') or '')) or (not stamp and tag == 'live')):
                    events.append({**rec, 'type': 'control', 'command': '/唤醒AI',
                                   'epoch': target.get('announcement_epoch') or target.get('started_at'),
                                   'received_at': time.time()})
                    event_ids.add(mid)
                    events_changed = True
            elif kind == "trigger" and mid not in event_ids and not self_marked_done(m, target["self_name"]):
                ev = {k: v for k, v in rec.items() if k not in ("self", "live", "history", "backfill", "prefill", "outbox")}
                ev["type"] = "message"
                if via_at:
                    ev["at_index"] = True
                command = queue_command(rec.get("content") or "")
                if command:
                    ev["queue_command"] = command
                if lease_state(wd)[0] != "online":
                    ev["backlog"] = True
                events.append(ev)
                event_ids.add(mid)
                event_by_id[mid] = ev
                n_ev += 1
                events_changed = True
        if transcript_changed:
            _atomic_ndjson(transcript, records)
        if events_changed:
            _atomic_ndjson(events_path, events)
        if seen is not None:
            seen.update(by_id)
    return seq, n_new, n_ev, stop_seen


def message_record(wd, message_id):
    with queue_lock(wd):
        return next((r for r in load_ndjson(os.path.join(wd, "transcript.ndjson"))
                     if r.get("message_id") == message_id), None)


def normalize_quoted(m):
    """被引用消息的快照（quotedMessage）：只留上下文所需字段，防嵌套膨胀。"""
    q = m.get("quotedMessage") if isinstance(m, dict) else None
    if not isinstance(q, dict) or not q.get("messageId"):
        return None
    return {"message_id": q.get("messageId"), "create_time": q.get("createTime"),
            "sender": q.get("sender"), "text": q.get("text") or "",
            "has_resource": bool(q.get("resourceRefs"))}


def rest_message(rec):
    """Map the event projection into the shared ingestion contract."""
    quoted = rec.get("quotedMessage") or rec.get("quoted")
    return {"messageId": rec.get("message_id"), "createTime": rec.get("create_time"),
            "sender": rec.get("sender"), "senderId": rec.get("sender_open_dingtalk_id"),
            "text": rec.get("content") or "",
            **({"quotedMessage": quoted} if isinstance(quoted, dict) else {})}


def transcript_state(wd):
    """(seen ids, last seq, last create_time) from the transcript on disk."""
    seen, seq, last_time = set(), 0, None
    for rec in load_ndjson(os.path.join(wd, "transcript.ndjson")):
        if rec.get("message_id"):
            seen.add(rec["message_id"])
        seq = max(seq, rec.get("seq", 0))
        if rec.get("create_time"):
            last_time = max(last_time or "", rec["create_time"])
    return seen, seq, last_time


def lease_path(wd):
    return os.path.join(wd, "sentinel.json")


def lease_read(wd):
    try:
        with open(lease_path(wd), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def lease_write(wd, pid, started_at=None):
    now = time.time()
    cur = lease_read(wd)
    if started_at is None:
        same = int(cur.get("pid") or 0) == int(pid)
        started_at = cur.get("started_at") if same and cur.get("started_at") \
            else time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    rec = {"pid": int(pid), "watch_dir": wd, "started_at": started_at, "heartbeat_at": now}
    atomic_json(lease_path(wd), rec)
    return rec


def lease_clear(wd, pid=None):
    """Drop the lease; with pid given, only when that pid still owns it."""
    try:
        if pid is not None and int(lease_read(wd).get("pid") or 0) != int(pid):
            return
        os.remove(lease_path(wd))
    except OSError:
        pass


def lease_release(wd):
    """Stop the holder process and drop the lease."""
    pid = int(lease_read(wd).get("pid") or 0)
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except PermissionError:
            # Do not erase a live holder's record when a sandbox denies signals.
            raise
        except OSError:
            pass
    lease_clear(wd, pid)


def lease_state(wd):
    """('online'|'stale'|'offline', info) — does a live session hold this group?

    offline: no lease, or the holder process is gone.
    stale:   holder alive but its heartbeat expired (the holder wedged).
    online:  holder alive and heartbeat fresh.
    """
    info = {"pid": 0, "started_at": "", "heartbeat_at": 0, "age_sec": None}
    d = lease_read(wd)
    pid = int(d.get("pid") or 0)
    info["pid"] = pid
    info["started_at"] = d.get("started_at") or ""
    hb = float(d.get("heartbeat_at") or 0)
    info["heartbeat_at"] = hb
    if not pid:
        return "offline", info
    try:
        os.kill(pid, 0)
    except PermissionError:
        # macOS sandbox denies kill(0) even for our other exec sessions. The
        # lifetime flock is released by the OS when the holder exits, so it
        # can prove liveness without granting signal permission.
        with open(os.path.join(wd, ".lease.lock"), "a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                info["process_probe"] = "lease_lock"
            else:
                fcntl.flock(lock, fcntl.LOCK_UN)
                return "offline", info
    except OSError:
        return "offline", info
    if hb:
        age = max(0.0, time.time() - hb)
        info["age_sec"] = round(age, 1)
        if age > LEASE_MAX_AGE:
            return "stale", info
    return "online", info


def lease_hold(wd, interval=LEASE_INTERVAL):
    """Block renewing the lease; returns when the holding session dies."""
    pid = os.getpid()
    parent = os.getppid()
    with open(os.path.join(wd, ".lease.lock"), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("another sentinel holds this lease; release it explicitly before takeover")
        # Only a successful acquisition starts a new alert episode.
        try:
            os.remove(os.path.join(wd, "sentinel_alert.json"))
        except FileNotFoundError:
            pass
        old_handler = signal.getsignal(signal.SIGTERM)
        def terminate(_signum, _frame):
            raise SystemExit(0)
        signal.signal(signal.SIGTERM, terminate)
        try:
            lease_write(wd, pid)
            while True:
                time.sleep(interval)
                if os.getppid() != parent or os.getppid() == 1:
                    break
                lease_write(wd, pid)
        finally:
            lease_clear(wd, pid)
            signal.signal(signal.SIGTERM, old_handler)
