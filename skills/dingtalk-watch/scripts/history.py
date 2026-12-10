#!/usr/bin/env python3
"""Reconcile complete REST history independently of the live transcript tail."""
import argparse
import datetime
import fcntl
import json
import os
import threading
import time

from watch_common import (HistoryFetchError, at_index_ids, atomic_json, fetch_messages,
                          ingest, iso, load_ndjson, mention_decision, now8, own_message_ids, parse_stamp, queue_lock)

OVERLAP_SECONDS = 60
SETTLE_SECONDS = 5
HISTORY_INTERVAL = 60
HISTORY_RETRY_BASE = 5
HISTORY_RETRY_MAX = 300


def reconcile_index(target, messages, own_ids, start_iso, wd=None):
    """at 索引证据；窗口无文本级候选时也核对一次，检测自读回推漏行。

    完整查询只在有文本级候选时使用，失败不推进水位。宽松核对发现索引里有
    窗口内消息而本地 transcript 缺失时重取一次窗口补行（ingest 幂等去重）；
    补拉失败不阻塞本次同步，下一轮重试。
    """
    if not messages:
        return set()
    end = iso(now8())
    candidates = [m for m in messages if mention_decision(
        m.get('text') or '', m.get('senderId') == target['self_open_id'], target['self_name'],
        own_outbox=m.get('messageId') in own_ids)['reason'] not in
        ('self_ai_identity', 'self_outbox', 'self_stop')]
    if candidates:
        return at_index_ids(target, start_iso, end, max_pages=100, require_complete=True)
    ids = at_index_ids(target, start_iso, end, max_pages=100, require_complete=False)
    if not ids or wd is None:
        return ids
    with queue_lock(wd):
        seen = {r["message_id"] for r in load_ndjson(os.path.join(wd, "transcript.ndjson")) if r.get("message_id")}
    missing = ids - seen
    if not missing:
        return ids
    try:
        extra = fetch_messages(target, since=start_iso)
    except (HistoryFetchError, OSError, ValueError):
        return ids
    messages.extend(m for m in extra if m.get("messageId") in missing)
    return ids


def sync_recent(wd, target):
    """Discover the latest page independently; never assert complete history coverage.

    An old broken cursor or a 300s full-history request must not block new messages.
    More than one page between polls can still leave gaps, repaired by sync_history.
    """
    path = os.path.join(wd, 'recent-history.json')
    with open(os.path.join(wd, '.recent-history.lock'), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = {'checked_at': iso(now8()), 'coverage': 'latest_page_only'}
        try:
            messages = fetch_messages(target, limit=100)
            own_ids = own_message_ids(wd)
            lower = min((parse_stamp(m['createTime']) for m in messages), default=now8())
            at_ids = reconcile_index(target, messages, own_ids,
                                     iso(lower - datetime.timedelta(seconds=OVERLAP_SECONDS)), wd)
            seq, count, events, stop_seen = ingest(wd, target, messages, tag='recent', at_ids=at_ids)
        except (HistoryFetchError, OSError, ValueError) as exc:
            state['last_error'] = str(exc)
            atomic_json(path, state)
            raise
        state.update(last_error=None, count=len(messages),
                     oldest_seen=min((m['createTime'] for m in messages), default=None),
                     newest_seen=max((m['createTime'] for m in messages), default=None))
        atomic_json(path, state)
        return {'seq': seq, 'new': count, 'events': events, 'stop_seen': stop_seen,
                'coverage': 'latest_page_only'}


def sync_history(wd, target, since=None, until=None):
    """Advance only a proven complete history window, never a live message time.

    The remote API has a lower bound but no upper bound. Capture a conservative
    upper watermark before the request. Overlap covers equal timestamps and short
    indexing delays; arbitrary service-side visibility delays need an explicit
    --since repair. The initial earliest locally witnessed time is not an assertion
    that earlier group history has been imported.
    """
    path = os.path.join(wd, "history-sync.json")
    with open(os.path.join(wd, ".history.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as source:
                state = json.load(source)
        else:
            state = {}
        end = until or (now8() - datetime.timedelta(seconds=SETTLE_SECONDS))
        override = since or target.get("history_since")
        if since and not parse_stamp(since):
            raise ValueError("--since must be YYYY-MM-DD HH:MM:SS (Asia/Shanghai)")
        confirmed = parse_stamp(state.get("history_synced_until"))
        requested = parse_stamp(since)
        base = min(confirmed, requested) if confirmed and requested else confirmed or requested
        if base is None:
            with queue_lock(wd):
                stamps = [parse_stamp(r.get("create_time")) for r in
                          load_ndjson(os.path.join(wd, "transcript.ndjson"))]
            stamps = [s for s in stamps if s is not None]
            base = parse_stamp(override) or (min(stamps) if stamps else end - datetime.timedelta(days=1))
        lower = base - datetime.timedelta(seconds=OVERLAP_SECONDS)
        lower_text = lower.strftime("%Y-%m-%d %H:%M:%S")
        state.setdefault("initial_since", lower_text)
        try:
            messages = fetch_messages(target, since=lower_text)
            own_ids = own_message_ids(wd)
            at_ids = reconcile_index(target, messages, own_ids, iso(lower), wd)
            seq, count, events, stop_seen = ingest(wd, target, messages, tag="backfill", at_ids=at_ids)
        except (HistoryFetchError, OSError, ValueError) as exc:
            # Keep the prior high watermark; useful diagnostics survive failure.
            state.update(last_attempt_at=iso(now8()), last_error=str(exc), last_query_since=lower_text)
            atomic_json(path, state)
            raise
        previous = parse_stamp(state.get("history_synced_until"))
        # A repair with an older --since never rolls an existing watermark back.
        watermark = max(previous, end) if previous else end
        state.update(history_synced_until=watermark.strftime("%Y-%m-%d %H:%M:%S"),
                     last_attempt_at=iso(now8()), last_error=None, last_query_since=lower_text)
        atomic_json(path, state)
        return {"history_synced_until": state["history_synced_until"], "since": lower_text,
                "seq": seq, "new": count, "events": events, "stop_seen": stop_seen}


class HistoryPoller:
    """One bounded background retry schedule, independent of AI wake/IM traffic."""

    def __init__(self, wd, target, sync=None, clock=None, state_name='history-poll.json'):
        self.wd, self.target = wd, target
        self.sync = sync or sync_history
        self.clock = clock or time.monotonic
        self.next_due = 0
        self.failures = 0
        self.state_name = state_name
        self.lock = threading.Lock()

    def tick(self, force=False):
        if not self.lock.acquire(blocking=False):
            return None
        try:
            if not force and self.clock() < self.next_due:
                return None
            path = os.path.join(self.wd, self.state_name)
            state = {'status': 'syncing', 'updated_at': time.time(), 'failures': self.failures,
                     'last_error': None, 'next_attempt_at': None}
            atomic_json(path, state)
            try:
                result = self.sync(self.wd, self.target)
            except Exception as exc:
                self.failures += 1
                delay = min(HISTORY_RETRY_MAX, HISTORY_RETRY_BASE * 2 ** min(self.failures - 1, 10))
                state.update(status='retrying', last_error=str(exc))
                result = None
            else:
                self.failures = 0
                delay = HISTORY_INTERVAL
                state.update(status='idle')
            self.next_due = self.clock() + delay
            state.update(failures=self.failures, next_attempt_at=time.time() + delay, updated_at=time.time())
            atomic_json(path, state)
            return result
        finally:
            self.lock.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("watch_dir")
    parser.add_argument("--since", help="Explicit repair lower bound, Asia/Shanghai YYYY-MM-DD HH:MM:SS")
    args = parser.parse_args()
    try:
        with open(os.path.join(args.watch_dir, "target.json"), encoding="utf-8") as source:
            target = json.load(source)
        print(json.dumps(sync_history(args.watch_dir, target, args.since), ensure_ascii=False))
    except (HistoryFetchError, OSError, ValueError) as exc:
        print(json.dumps({"status": "blocked", "error": str(exc)}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
