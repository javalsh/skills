"""Read completed worker results without waking a model for periodic ticks."""
import json
import argparse
import fcntl
import hashlib
import os
from pathlib import Path
import shlex
import time
import uuid


def save(path, data):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex)
    with temporary.open("w") as handle:
        json.dump(data, handle)
        handle.flush(); os.fsync(handle.fileno())
    os.replace(temporary, path)


def pending_result(watch_dir, now=None, ttl=300):
    """Claim the first ready result; unacknowledged delivery expires for recovery."""
    root = Path(watch_dir); now = time.time() if now is None else now
    with (root / ".result-delivery.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / "result-delivery.json"
        state = json.loads(path.read_text()) if path.exists() else {}
        # Iterate all running tasks so a claimed first task does not hide later results.
        try:
            tasks = json.loads((root / "tasks.json").read_text()).get("tasks", [])
        except (OSError, ValueError, AttributeError):
            return None
        for task in tasks:
            if task.get("status") != "running":
                continue
            task_id = task.get("task_id")
            if not isinstance(task_id, str) or not task_id or "/" in task_id or task_id in (".", ".."):
                continue
            raw = task.get("result_file") or f"results/{task_id}.json"
            result_path = Path(raw); result_path = result_path if result_path.is_absolute() else root / result_path
            try:
                data = result_path.read_bytes(); result = json.loads(data)
            except (OSError, ValueError):
                continue
            if not isinstance(result, dict) or result.get("task_id") != task_id or result.get("status") not in ("done", "blocked", "failed") or not isinstance(result.get("summary"), str):
                continue
            checksum = hashlib.sha256(data).hexdigest(); key = str(task_id) + ":" + checksum
            previous = state.get(key, {})
            if previous.get("acked") or previous.get("expires_at", 0) > now:
                continue
            token = uuid.uuid4().hex
            state[key] = {"token": token, "expires_at": now + ttl, "acked": False}
            save(path, state)
            prefix = ["python3", str(Path(__file__).resolve()), "--watch-dir", str(root.resolve())]
            return {"type": "worker-result", "task_id": task_id, "status": result["status"],
                    "result_file": str(result_path.resolve()), "result_sha256": checksum, "result_token": token,
                    "ack_command": shlex.join([*prefix, "ack", token]),
                    "release_command": shlex.join([*prefix, "release", token])}
    return None


def acknowledge(watch_dir, token, release=False):
    root = Path(watch_dir)
    with (root / ".result-delivery.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / "result-delivery.json"
        state = json.loads(path.read_text()) if path.exists() else {}
        matches = [entry for entry in state.values() if entry.get("token") == token]
        if len(matches) != 1:
            raise ValueError("unknown or replaced result token")
        matches[0].update(acked=not release, expires_at=0)
        save(path, state)
    from consumer_state import finish as consumer_finish
    consumer_finish(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch-dir", required=True)
    parser.add_argument("action", choices=["ack", "release"])
    parser.add_argument("token")
    args = parser.parse_args()
    acknowledge(args.watch_dir, args.token, release=args.action == "release")
    print(json.dumps({"ok": True, "action": args.action}))
