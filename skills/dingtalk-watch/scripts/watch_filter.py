#!/usr/bin/env python3
"""Read `dws event +listen-im` ndjson from stdin, append to transcript, emit triggers.

Usage: watch_filter.py <watch-dir>
Exit code 0 on `/停止监听`, 1 when upstream closes (launchd restarts us).
On `[event] ready` it backfills history, then continues polling it independently.
Triggers that arrive while the sentinel lease is not `online` are marked as backlog and
consumer health is supervised separately, with durable recovery feedback.
"""
import json
import queue
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from watch_common import (AtIndex, append, atomic_json, ingest, lease_release,  # noqa: E402
                          mention_decision, own_message_ids, message_record, rest_message, transcript_state)
from history import HistoryPoller, sync_history, sync_recent  # noqa: E402

FLUSH_INTERVAL = 5  # 复查挂起候选的间隔（秒）


def health_changes(wd, running=True):
    # Diagnostics must never prevent stop cleanup, including missing/broken imports.
    try:
        from health import monitor
        return monitor(wd, running=running)
    except Exception as exc:
        sys.stderr.write('[history-health] local check failed: ' + type(exc).__name__ + '\n')
        return []


def main():
    wd = sys.argv[1]
    # A detached cleanup process must wait for this process, not only its shell.
    with open(os.path.join(wd, 'filter.pid'), 'w') as pid_file:
        pid_file.write(str(os.getpid()))
    with open(os.path.join(wd, "target.json"), encoding="utf-8") as source:
        target = json.load(source)
    name = target["self_name"]
    self_id = target["self_open_id"]
    label = target["launchd_label"]
    transcript = os.path.join(wd, "transcript.ndjson")
    events = os.path.join(wd, "events.ndjson")
    ready = os.path.join(wd, "ready")

    _, seq, _ = transcript_state(wd)
    at_index = AtIndex(target)
    pending_recs = {}
    candidates = queue.Queue()
    stopping = threading.Event()
    history_ready = threading.Event()
    stop_lock = threading.Lock()
    poller = HistoryPoller(wd, target, sync=sync_history)
    recent_poller = HistoryPoller(wd, target, sync=sync_recent, state_name='recent-poll.json')

    def index_status():
        if not stopping.is_set():
            atomic_json(os.path.join(wd, 'at-index-state.json'), at_index.status())

    def emit(rec, via_at=False):
        """Late at-index hits use the same durable event dedup gate as history."""
        if stopping.is_set():
            return
        _, _, count, _ = ingest(wd, target, [rest_message(rec)], tag="live",
                                 at_ids={rec["message_id"]} if via_at else set())

    def flush_pending():
        """到期复查候选；失败保留并退避，完整查询成功后才结束本次复查。"""
        hits = at_index.resolve_due()
        ready_hits = [(mid, pending_recs.pop(mid, None)) for mid in hits]
        for mid in set(pending_recs) - set(at_index.pending):
            pending_recs.pop(mid, None)
        index_status()
        for _, rec in ready_hits:
            if rec:
                emit(rec, via_at=True)

    def flusher():
        # This worker exclusively owns AtIndex. Network IO never holds the
        # live ingest path's lock; transcript/history retain crash recovery.
        while not stopping.is_set():
            try:
                try:
                    rec = candidates.get(timeout=FLUSH_INTERVAL)
                except queue.Empty:
                    rec = None
                if rec:
                    mid = rec['message_id']
                    if at_index.check(mid):
                        emit(rec, via_at=True)
                    else:
                        pending_recs[mid] = rec
                flush_pending()
            except Exception as e:
                sys.stderr.write(f"[at-index] flush failed: {e}\n")

    index_thread = threading.Thread(target=flusher, daemon=True)
    index_thread.start()

    def health_worker():
        while not stopping.wait(FLUSH_INTERVAL):
            for event in health_changes(wd):
                sys.stderr.write('[history-health] ' + json.dumps(event) + '\n')

    threading.Thread(target=health_worker, daemon=True).start()

    def stop_and_exit(seq, reason):
        with stop_lock:
            if not stopping.is_set():
                stopping.set()
                from consumer_supervisor import stop_intent, recovery_barrier
                stop_intent(wd)
                recovery_barrier(wd)
                health_changes(wd, running=False)
                append(events, {"type": "stopped", "seq": seq, "reason": reason, "time": time.strftime("%Y-%m-%d %H:%M:%S")})
                try:
                    os.remove(ready)
                except OSError:
                    pass
                epoch = target.get("announcement_epoch") or target.get("started_at", "")
                atomic_json(os.path.join(wd, 'stop-notice.json'), {
                    'op_id': f"system:已停止:{epoch}", 'text': f"[{name}的AI·{target.get('role_label', target['role'])}] 已停止",
                    'status': 'pending'})
                lease_release(wd)
                for command in ([sys.executable, os.path.join(os.path.dirname(__file__), 'maintenance.py'),
                                 '--watch-dir', wd, 'stop-notice'],
                                [sys.executable, os.path.join(os.path.dirname(__file__), 'state_lifecycle.py'),
                                 'cleanup', '--watch-dir', wd, '--wait', '55'],
                                ["launchctl", "bootout", f"gui/{os.getuid()}/{label}"]):
                    try:
                        subprocess.Popen(command, start_new_session=True,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    except OSError as exc:
                        sys.stderr.write(f"[stop] cleanup child failed; intent retained: {exc}\n")

        if threading.current_thread() is not threading.main_thread():
            # sys.exit only exits a worker thread. The durable stop above must
            # also end this filter while its main thread is blocked on stdin.
            os._exit(0)
        sys.exit(0)

    def backfill(seq, force=False, source=None):
        result = (source or poller).tick(force=force)
        if result is None or stopping.is_set():
            return seq
        sys.stderr.write(f"[backfill] {json.dumps(result, ensure_ascii=False)}\n")
        if result["stop_seen"]:
            stop_and_exit(result["seq"], "group_command")
        return result["seq"]

    def history_worker():
        history_ready.wait()
        while not stopping.is_set():
            try:
                backfill(0)
            except Exception as exc:
                sys.stderr.write(f"[backfill] background attempt failed: {exc}\n")
            stopping.wait(FLUSH_INTERVAL)

    threading.Thread(target=history_worker, daemon=True).start()

    def recent_worker():
        history_ready.wait()
        while not stopping.is_set():
            try:
                backfill(0, source=recent_poller)
            except Exception as exc:
                sys.stderr.write(f"[recent] background attempt failed: {exc}\n")
            stopping.wait(FLUSH_INTERVAL)

    threading.Thread(target=recent_worker, daemon=True).start()

    def maintenance_worker():
        history_ready.wait()
        while not stopping.is_set():
            try:
                from maintenance import tick
                tick(wd)
            except Exception as exc:
                sys.stderr.write(f"[maintenance] failed: {exc}\n")
            stopping.wait(10)

    threading.Thread(target=maintenance_worker, daemon=True).start()

    def consumer_worker(deliver=False):
        history_ready.wait()
        while not stopping.is_set():
            try:
                from consumer_supervisor import Supervisor, deliver_notices
                if deliver:
                    deliver_notices(wd)
                else:
                    Supervisor(wd).tick()
            except Exception as exc:
                sys.stderr.write(f"[consumer-supervisor] failed: {exc}\n")
            stopping.wait(FLUSH_INTERVAL)

    for deliver in (False, True):
        threading.Thread(target=consumer_worker, args=(deliver,), daemon=True).start()

    def stage_worker():
        history_ready.wait()
        while not stopping.is_set():
            try:
                from stage_watch import tick
                tick(wd)
            except Exception as exc:
                sys.stderr.write(f"[stage] background check failed: {exc}\n")
            stopping.wait(30)

    threading.Thread(target=stage_worker, daemon=True).start()

    for raw in sys.stdin:
        if stopping.is_set():
            with stop_lock:
                pass  # Let a background stop finish its durable cleanup.
            sys.exit(0)
        raw = raw.rstrip("\n")
        if not raw:
            continue
        if raw.startswith("[event]"):
            if " ready " in raw + " ":
                with open(ready, "w") as marker:
                    marker.write(str(int(time.time())))
                history_ready.set()
            sys.stderr.write(raw + "\n")
            continue
        try:
            ev = json.loads(raw)
        except json.JSONDecodeError:
            sys.stderr.write(raw + "\n")
            continue
        if not isinstance(ev, dict):
            # dws 把多行 JSON 错误打到 stdout 时，数组里的字符串行也能被 json.loads 解析
            continue
        mid = ev.get("message_id")
        if not mid:
            continue
        content = ev.get("content") or ""
        sender_id = ev.get("sender_open_dingtalk_id") or ""
        is_self = sender_id == self_id
        decision = mention_decision(content, is_self, name, own_outbox=mid in own_message_ids(wd))
        index_candidate = decision["reason"] not in ("self_ai_identity", "self_outbox", "self_stop")
        seq, _, n_events, stop_seen = ingest(wd, target, [rest_message(ev)], tag="live")
        if index_candidate:
            candidates.put(message_record(wd, mid))
        if stop_seen:
            stop_and_exit(seq, "group_command")

    with stop_lock:
        stopped = stopping.is_set()
        stopping.set()
    if index_thread.ident is not None:
        index_thread.join(timeout=.2)  # Finish local publication without waiting for network.
    sys.exit(0 if stopped else 1)


if __name__ == "__main__":
    main()
