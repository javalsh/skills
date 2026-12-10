#!/usr/bin/env python3
"""Durable, per-node JSONML writer. All writers must share one local root."""
from __future__ import annotations

import argparse
import contextlib
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlparse
import uuid


class Conflict(Exception):
    pass


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def children(node):
    return node[2:] if len(node) > 1 and isinstance(node[1], dict) else node[1:]


def words(node):
    if isinstance(node, str):
        return node
    return "".join(words(c) for c in children(node)) if isinstance(node, list) else ""


def section_range(tree, title):
    positions = [i for i, n in enumerate(tree) if isinstance(n, list)
                 and n[0] == "h2" and words(n).strip() == title]
    if len(positions) != 1:
        raise Conflict(f"section must occur exactly once: {title}")
    start = positions[0] + 1
    end = next((i for i in range(start, len(tree)) if isinstance(tree[i], list)
                and tree[i][0] in ("h1", "h2")), len(tree))
    return start, end


def section(tree, title):
    start, end = section_range(tree, title)
    return tree[start:end]


def document_phase(tree):
    values = []
    def walk(node):
        if isinstance(node, list):
            if node and node[0] == "tr":
                cells = children(node)
                if len(cells) >= 2 and words(cells[0]).strip() == "当前阶段":
                    values.append(words(cells[1]).strip())
            for child in children(node):
                walk(child)
    for block in section(tree, "状态"):
        walk(block)
    if len(values) != 1:
        raise Conflict("状态 must have one 当前阶段 table row")
    return values[0]




class Builder:
    def __init__(self, seed):
        self.seed, self.counter = seed, 0

    def ident(self):
        self.counter += 1
        return uuid.uuid5(uuid.NAMESPACE_URL, f"{self.seed}:{self.counter}").hex

    def inline(self, text):
        # Restricted compatibility parser: preserve literal entities; never decode a whole document.
        if re.search(r"!\[|<[/A-Za-z]", text):
            raise ValueError("images/HTML require explicit JSONML")
        result = []
        for part in re.split(r"(\[[^\]]+\]\([^\s)]+\)|\*\*[^*]+\*\*|`[^`]+`)", text):
            if not part:
                continue
            link = re.fullmatch(r"\[([^\]]+)\]\(([^\s)]+)\)", part)
            if link:
                result.append(["a", {"href": link[2]},
                               ["span", {"data-type": "text"}, ["span", {"data-type": "leaf"}, link[1]]]])
            elif part.startswith("`") and part.endswith("`"):
                result.append(["inlineCode", {"uuid": self.ident()},
                               ["span", {"data-type": "text"}, ["span", {"data-type": "leaf"}, part[1:-1]]]])
            else:
                bold = part.startswith("**") and part.endswith("**")
                result.append(["span", {"data-type": "text"},
                               ["span", {"data-type": "leaf", **({"bold": True} if bold else {})},
                                part[2:-2] if bold else part]])
        return result or [["span", {"data-type": "text"}, ["span", {"data-type": "leaf"}, ""]]]

    def paragraph(self, text, tag="p", **attrs):
        return [tag, {"uuid": self.ident(), **attrs}, *self.inline(text)]

    def row(self, values):
        return ["tr", {"uuid": self.ident()},
                *[["tc", {"uuid": self.ident()}, self.paragraph(v)] for v in values]]

    def markdown(self, text):
        lines, result, i = text.splitlines(), [], 0
        while i < len(lines):
            line = lines[i]; i += 1
            if not line.strip():
                continue
            if line.startswith("```"):
                block = []
                while i < len(lines) and not lines[i].startswith("```"):
                    block.append(lines[i]); i += 1
                if i == len(lines):
                    raise ValueError("unclosed code fence")
                i += 1
                result.append(["code", {"uuid": self.ident(), "syntax": line[3:].strip() or "plaintext",
                                        "code": "\n".join(block)}]); continue
            if line.startswith("|"):
                rows = [line]
                while i < len(lines) and lines[i].startswith("|"):
                    rows.append(lines[i]); i += 1
                split = lambda s: [x.strip().replace(r"\|", "|") for x in re.split(r"(?<!\\)\|", s.strip().strip("|"))]
                if len(rows) < 2 or not all(re.fullmatch(r":?-{3,}:?", v) for v in split(rows[1])):
                    raise ValueError("standalone table rows require upsert-row with a stable row key")
                values = [split(rows[0]), *[split(s) for s in rows[2:]]]
                width = len(values[0])
                if any(len(v) != width for v in values):
                    raise ValueError("unequal table row widths")
                result.append(["table", {"uuid": self.ident(), "colsWidth": [600 / width] * width},
                               *[self.row(v) for v in values]]); continue
            heading = re.match(r"^(#{1,6})\s+(.*)", line)
            if heading:
                if len(heading[1]) <= 2:
                    raise ValueError("section content cannot introduce h1/h2")
                result.append(self.paragraph(heading[2], f"h{len(heading[1])}")); continue
            bullet = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", line)
            if bullet:
                result.append(self.paragraph(bullet[3], list={"listId": digest(self.seed)[:12],
                    "isOrdered": bullet[2][-1] == ".", "level": len(bullet[1]) // 2})); continue
            if line.startswith("> "):
                result.append(self.paragraph(line[2:], quote=True)); continue
            result.append(self.paragraph(line))
        return result


def find_table(tree, change):
    tables = [n for n in section(tree, change["section"]) if isinstance(n, list)
              and n[0] == "table" and n[1].get("uuid") == change["table_uuid"]]
    if len(tables) != 1:
        raise Conflict("table uuid missing or ambiguous")
    return tables[0]


def find_row(table, change):
    found = []
    for i, row in enumerate(table[2:], 2):
        cells = children(row)
        col = change.get("key_column", 0)
        if type(col) is not int or col < 0:
            raise ValueError("key_column must be a nonnegative integer")
        if col < len(cells) and words(cells[col]) == change["key"]:
            found.append(i)
    if len(found) > 1:
        raise Conflict("row key is not unique")
    return found[0] if found else None


def block_ids(tree):
    ids = []
    if isinstance(tree, list):
        if len(tree) > 1 and isinstance(tree[1], dict) and tree[1].get("uuid"):
            ids.append(tree[1]["uuid"])
        for child in children(tree):
            ids.extend(block_ids(child))
    return ids


def apply_changes(tree, operation):
    changes = operation["changes"]
    for change in changes:
        if change.get("kind") == "replace-section" and sum(c.get("section") == change.get("section") for c in changes) > 1:
            raise Conflict("combine overlapping changes into one replace-section")
    row_keys = [(c.get("section"), c.get("table_uuid"), c.get("key_column", 0), c.get("key"))
                for c in changes if c.get("kind") == "upsert-row"]
    if len(row_keys) != len(set(row_keys)):
        raise Conflict("combine repeated mutations of the same row into one upsert-row")
    tree = copy.deepcopy(tree)
    proofs = []
    for ordinal, change in enumerate(operation["changes"]):
        kind = change["kind"]
        builder = Builder(f'{operation["operation_id"]}:{ordinal}')
        if kind in ("replace-section", "append-section"):
            start, end = section_range(tree, change["section"])
            if kind == "replace-section" and change.get("expected_hash") != digest(tree[start:end]):
                raise Conflict("section changed; obtain a new snapshot and merge explicitly")
            blocks = copy.deepcopy(change.get("blocks"))
            if blocks is None:
                blocks = builder.markdown(change["markdown"])
            if not isinstance(blocks, list) or any(not isinstance(n, list) or n[0] in ("root", "h1", "h2") for n in blocks):
                raise ValueError("blocks must be section children without h1/h2")
            if kind == "replace-section":
                tree[start:end] = blocks
                proofs.append({"kind": "section", "section": change["section"], "value": blocks})
            else:
                if not blocks:
                    raise ValueError("append requires nonempty blocks")
                existing = set(block_ids(tree))
                for block in blocks:
                    if len(block) < 2 or not isinstance(block[1], dict) or not block[1].get("uuid"):
                        raise ValueError("appended blocks require stable operation-specific UUIDs")
                    if existing.intersection(block_ids(block)):
                        raise Conflict("append UUID already exists; use a distinct operation-specific block")
                tree[end:end] = blocks
                proofs.append({"kind": "blocks", "section": change["section"], "value": blocks})
        elif kind == "upsert-row":
            table = find_table(tree, change)
            idx = find_row(table, change)
            old = None if idx is None else table[idx]
            if "expected_hash" not in change or change["expected_hash"] != (None if old is None else digest(old)):
                reason = ('expected_hash is required' if 'expected_hash' not in change else
                          'row already exists; expected a new row' if old is not None and change['expected_hash'] is None else
                          'row changed; merge against current row')
                raise Conflict(reason + '; run snapshot <doc> <section> --profile <corp:user> '
                               '--table-uuid <uuid> --key <key> [--key-column N]; '
                               'merge against returned row and use row_hash as expected_hash (including blank rows)')
            row = copy.deepcopy(change.get("row")) or builder.row(change["cells"])
            if row[0] != "tr" or words(children(row)[change.get("key_column", 0)]) != change["key"]:
                raise ValueError("new row must retain its stable key")
            widths = table[1].get("colsWidth")
            if widths and len(children(row)) != len(widths):
                raise Conflict("row width differs from the table; merged cells require a reviewed section replacement")
            if idx is None:
                table.append(row)
            else:
                row[1]["uuid"] = old[1]["uuid"]
                table[idx] = row
            proofs.append({"kind": "row", "section": change["section"], "table_uuid": change["table_uuid"],
                           "key_column": change.get("key_column", 0), "key": change["key"], "value": row})
        else:
            raise ValueError(f"unknown change kind: {kind}")
    ids = block_ids(tree)
    if len(ids) != len(set(ids)):
        raise Conflict("duplicate JSONML UUIDs after mutation")
    return tree, proofs


def canonical_text(node):
    """Normalize only equivalent text runs which the service coalesces."""
    if not isinstance(node, list):
        return node
    if not node or not isinstance(node[0], str):
        return [canonical_text(c) for c in node]
    prefix = node[:2] if len(node) > 1 and isinstance(node[1], dict) else node[:1]
    result = list(prefix)
    for child in children(node):
        child = canonical_text(child)
        if isinstance(child, list) and len(child) > 1 and child[0] == "span":
            dtype = child[1].get("data-type")
            if dtype == "leaf" and words(child) == "":
                continue
            if dtype == "text" and len(child) == 2:
                continue
            if len(result) > len(prefix) and isinstance(result[-1], list) and result[-1][:2] == child[:2]:
                if dtype == "text":
                    result[-1] = canonical_text([*result[-1], *child[2:]])
                    continue
                if dtype == "leaf":
                    result[-1][2] += child[2]
                    continue
        result.append(child)
    return result


def contains_expected(actual, expected):
    # The service may add default attributes; preserve and compare every supplied value.
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and contains_expected(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(contains_expected(a, e) for a, e in zip(actual, expected))
    return actual == expected


def verify(tree, proofs):
    tree = canonical_text(tree)
    proofs = [{**p, "value": canonical_text(p["value"])} for p in proofs]
    try:
        for proof in proofs:
            if proof["kind"] == "row":
                table = find_table(tree, proof); idx = find_row(table, proof)
                if idx is None or not contains_expected(table[idx], proof["value"]):
                    return False
            elif proof["kind"] == "section":
                if not contains_expected(section(tree, proof["section"]), proof["value"]):
                    return False
            else:
                body = section(tree, proof["section"])
                if not all(any(contains_expected(n, e) for n in body) for e in proof["value"]):
                    return False
        return True
    except (Conflict, KeyError, IndexError):
        return False


class Dws:
    def call(self, args, profile):
        command = ["dws", *args, "--profile", profile, "--format", "json"]
        if any(type(arg) not in (str, int) for arg in command):
            raise ValueError('dws arguments must be strings or integers')
        result = subprocess.run([str(arg) for arg in command],
                                capture_output=True, text=True, timeout=90)
        try:
            data = json.loads(result.stdout)
        except ValueError:
            data = {}
        if result.returncode or data.get("error") or data.get("success") is False:
            raise RuntimeError(result.stderr or result.stdout or "dws failed without JSON")
        return data

    def canonical(self, target, profile):
        parsed = urlparse(target)
        if not parsed.scheme:
            return target
        match = re.fullmatch(r"/i/nodes/([^/]+)/?", parsed.path)
        if match:
            return match[1]
        data = self.call(["doc", "info", "--node", target], profile)
        if not data.get("nodeId"):
            raise ValueError("cannot resolve canonical nodeId; use the verified /i/nodes/ URL")
        return data["nodeId"]

    def read(self, target, profile):
        data = None
        for attempt in range(5):
            try:
                data = self.call(["doc", "read", "--node", target, "--content-format", "jsonml"], profile)
                break
            except RuntimeError as exc:
                # DingTalk JSONML reads fail server-side at 3000ms (HSF-0002). The call is read-only.
                if attempt == 4 or ("HSF-0002" not in str(exc) and "HSFTimeOutException" not in str(exc)):
                    raise
                time.sleep(1 + attempt)
        rev, tree = data.get("revision"), data.get("jsonml")
        if isinstance(rev, str) and rev.isascii() and rev.isdigit():
            rev = int(rev)
        if type(rev) is not int or rev < 0 or not isinstance(tree, list) or tree[0] != "root":
            raise ValueError("invalid JSONML/revision; no write attempted")
        return tree, rev

    def write(self, target, profile, tree, revision):
        with tempfile.TemporaryDirectory(prefix="fact-write-") as tmp:
            path = Path(tmp) / "body.json"
            path.write_text(encoded({"jsonml": tree}))
            data = self.call(["doc", "update", "--node", target, "--content-file", str(path),
                              "--content-format", "jsonml", "--revision", str(revision),
                              "--mode", "overwrite", "--yes"], profile)
            if data.get("success") is not True:
                raise RuntimeError("write response did not confirm success")


class Writer:
    def __init__(self, root, api=None, coordinated=False):
        self.root = Path(root).expanduser().resolve(); self.root.mkdir(parents=True, exist_ok=True)
        self.api = api or Dws()
        self.coordinated = coordinated
        self.db = sqlite3.connect(self.root / "queue.sqlite3", timeout=90)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS operations (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
                        "id TEXT UNIQUE, node TEXT, payload TEXT, status TEXT, attempt TEXT, result TEXT)")
        self.db.commit()

    @contextlib.contextmanager
    def locked(self, node):
        with (self.root / (digest(node) + ".lock")).open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def enqueue(self, operation):
        for key in ("operation_id", "target", "profile", "changes"):
            if not operation.get(key):
                raise ValueError(f"missing {key}")
        if ":" not in operation["profile"]:
            raise ValueError("profile must be the full corpId:userId")
        operation = copy.deepcopy(operation)
        node = self.api.canonical(operation["target"], operation["profile"])
        payload = encoded(operation)
        with self.db:
            existing = self.db.execute("SELECT * FROM operations WHERE id=?", (operation["operation_id"],)).fetchone()
            if existing and existing["payload"] != payload:
                raise Conflict("operation_id already used with a different payload")
            if not existing:
                self.db.execute("INSERT INTO operations(id,node,payload,status) VALUES(?,?,?, 'pending')",
                                (operation["operation_id"], node, payload))
        return node

    def status(self, opid):
        row = self.db.execute("SELECT * FROM operations WHERE id=?", (opid,)).fetchone()
        if row is None:
            raise ValueError("unknown operation_id")
        return {"operation_id": opid, "node_id": row["node"], "status": row["status"],
                **(json.loads(row["result"]) if row["result"] else {})}

    def save(self, opid, status, result=None, attempt=None):
        with self.db:
            self.db.execute("UPDATE operations SET status=?,result=?,attempt=COALESCE(?,attempt) WHERE id=?",
                            (status, encoded(result) if result else None, encoded(attempt) if attempt else None, opid))

    def process(self, row):
        op = json.loads(row["payload"]); opid = op["operation_id"]
        if row['attempt'] and json.loads(row['attempt']).get('coordinator'):
            # A legacy service request must stay with its original receipt.
            # drain already holds the node lock; don't acquire it recursively.
            self.save(opid, 'unknown', {'ok': False, 'error': 'legacy coordinator receipt: use reconcile; no listener replay'})
            return
        if op.get('gate') or any(c.get("section") in {"状态", "阶段协调记录", "监听写入绑定"} for c in op["changes"]):
            self.save(opid, "conflict", {"ok": False, "error": "stage writes require shared-stage.py; local gate claims cannot coordinate hosts"})
            return
        if not self.coordinated:
            try:
                tree, _ = self.api.read(op['target'], op['profile'])
                headings = {words(n).strip() for n in tree if isinstance(n, list) and n[0] in ('h1', 'h2')}
                if ('监听写入绑定' in headings or '状态' in headings
                        or any(any(h.startswith(name) for h in headings)
                               for name in ('00-总控', '01-需求', '02-前端方案', '03-后端方案', '04-接口契约', '05-测试与上线'))):
                    from listener_stage import client_for_operation
                    self.save(opid, 'applying', attempt={'listener': True})
                    result = client_for_operation(op, self.api).write_document(op)
                    if result['status'] == 'waiting_writer':
                        result = {**result, 'status': 'unknown', 'delivery_status': 'waiting_writer'}
                    self.save(opid, result['status'], result)
                    return
            except Exception as exc:
                # A failure before attempt is stored happened on the read, before any document mutation.
                saved = self.db.execute("SELECT attempt FROM operations WHERE id=?", (opid,)).fetchone()
                self.save(opid, "unknown" if saved and saved["attempt"] else "pending",
                          {"ok": False, "error": str(exc)})
                return
        return self._process(row)

    def _process(self, row):
        op = json.loads(row["payload"]); opid = op["operation_id"]
        success = "done"
        try:
            tree, rev = self.api.read(op["target"], op["profile"])
            if row["status"] in ("applying", "unknown", "remote_done"):
                attempt = json.loads(row["attempt"])
                if rev > attempt["revision_before"] and verify(tree, attempt["proofs"]):
                    self.save(opid, success, {"ok": True, "recovered": True, "revision_after": rev})
                else:
                    self.save(opid, "unknown", {"ok": False, "error": "prior write outcome unresolved; reconcile manually before later writes"})
                return
            for retry in range(3):
                if "expected_revision" in op and op["expected_revision"] != rev:
                    raise Conflict("expected document revision changed")
                try:
                    updated, proofs = apply_changes(tree, op)
                except ValueError as exc:
                    # Deterministic content rejection happens before any write; settle it so the
                    # queue is never blocked head-of-line by a malformed operation.
                    self.save(opid, "conflict", {"ok": False, "error": str(exc)})
                    return
                self.save(opid, "applying", attempt={"revision_before": rev, "proofs": proofs})
                attempted_revision = rev
                try:
                    self.api.write(op["target"], op["profile"], updated, rev)
                except Exception as exc:
                    # Only these explicit server refusals prove no mutation. Other errors are ambiguous.
                    if re.search(r"revision mismatch|unable to write to document concurrently", str(exc)):
                        self.save(opid, "pending", {"ok": False, "error": str(exc)})
                        tree, rev = self.api.read(op["target"], op["profile"])
                        continue
                    self.save(opid, "unknown", {"ok": False, "error": str(exc)})
                    tree, rev = self.api.read(op["target"], op["profile"])
                    if rev > attempted_revision and verify(tree, proofs):
                        self.save(opid, success, {"ok": True, "recovered": True, "revision_after": rev})
                    return
                before = rev
                self.save(opid, "unknown", {"ok": False, "error": "write sent; readback pending"})
                tree, rev = self.api.read(op["target"], op["profile"])
                if not verify(tree, proofs):
                    return
                self.save(opid, success, {"ok": True, "revision_before": before, "revision_after": rev})
                return
            self.save(opid, "conflict", {"ok": False, "error": "concurrent write refused three times"})
        except Conflict as exc:
            self.save(opid, "conflict", {"ok": False, "error": str(exc)})
        except Exception as exc:
            current = self.status(opid)["status"]
            self.save(opid, "unknown" if current in ("applying", "unknown", "remote_done") else "pending",
                      {"ok": False, "error": str(exc)})

    def reconcile(self, opid):
        """Read back one recorded attempt. Never write or drain pending work."""
        row = self.db.execute("SELECT * FROM operations WHERE id=?", (opid,)).fetchone()
        if row is None:
            raise ValueError("unknown operation_id")
        with self.locked(row['node']):
            row = self.db.execute("SELECT * FROM operations WHERE id=?", (opid,)).fetchone()
            if row['status'] in ('applying', 'unknown', 'remote_done') and row['attempt']:
                op = json.loads(row['payload']); attempt = json.loads(row['attempt'])
                if attempt.get('coordinator'):
                    from stage_client import StageClient
                    result = StageClient(self.root / 'coordinator-client').document_status(op)
                    self.save(opid, result['status'], result)
                    return self.status(opid)
                if attempt.get('listener'):
                    from listener_stage import client_for_operation
                    result = client_for_operation(op, self.api).document_status(op)
                    if result['status'] == 'waiting_writer':
                        result = {**result, 'status': 'unknown', 'delivery_status': 'waiting_writer'}
                    self.save(opid, result['status'], result)
                    return self.status(opid)
                tree, rev = self.api.read(op['target'], op['profile'])
                if rev > attempt['revision_before'] and verify(tree, attempt['proofs']):
                    self.save(opid, 'done', {'ok': True, 'recovered': True, 'revision_after': rev})
            return self.status(opid)

    def drain(self, node):
        with self.locked(node):
            rows = self.db.execute("SELECT * FROM operations WHERE node=? AND status IN ('pending','applying','unknown','remote_done') ORDER BY seq", (node,)).fetchall()
            for row in rows:
                self.process(row)
                if self.status(row["id"])["status"] not in ("done", "conflict"):
                    break  # Preserve ordering across an uncertain outcome or read failure.

    def resolve_not_applied(self, opid, reason):
        """Explicit operator resolution, only after establishing a settled refusal."""
        if not reason.strip():
            raise ValueError("record evidence that the request settled without mutation")
        result = self.status(opid)
        with self.locked(result["node_id"]):
            if self.status(opid)["status"] not in ("unknown", "pending", "applying"):
                raise Conflict("only unresolved operations can be resolved")
            row = self.db.execute("SELECT * FROM operations WHERE id=?", (opid,)).fetchone()
            op = json.loads(row["payload"])
            if op.get("gate"):
                raise Conflict("retired local stage operation: verify remote stage history with shared-stage.py")
            self.save(opid, "conflict", {"ok": False, "error": "operator confirmed not applied", "resolution": reason})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.environ.get("DINGTALK_FACT_SOURCE_ROOT", "~/.dingtalk-fact-source"))
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot"); snap.add_argument("target"); snap.add_argument("section"); snap.add_argument("--profile", required=True)
    snap.add_argument("--table-uuid"); snap.add_argument("--key"); snap.add_argument("--key-column", type=int, default=0)
    for cmd in ("submit", "enqueue"):
        p = sub.add_parser(cmd); p.add_argument("--operation-file", required=True)
    p = sub.add_parser("drain"); p.add_argument("node_id")
    p = sub.add_parser("reconcile"); p.add_argument("operation_id")
    p = sub.add_parser("status"); p.add_argument("operation_id")
    p = sub.add_parser("resolve-not-applied"); p.add_argument("operation_id"); p.add_argument("--reason", required=True)
    args = parser.parse_args(); writer = Writer(args.root)
    if args.command == "snapshot":
        tree, rev = writer.api.read(args.target, args.profile)
        blocks = section(tree, args.section)
        result = {"target": args.target, "node_id": writer.api.canonical(args.target, args.profile),
                  "section": args.section, "revision": rev, "section_hash": digest(blocks), "blocks": blocks}
        if args.table_uuid:
            if args.key is None:
                raise ValueError("--table-uuid requires --key")
            change = {"section": args.section, "table_uuid": args.table_uuid, "key": args.key, "key_column": args.key_column}
            table = find_table(tree, change); idx = find_row(table, change)
            result.update(row=None if idx is None else table[idx], row_hash=None if idx is None else digest(table[idx]))
    elif args.command in ("submit", "enqueue"):
        operation = json.loads(Path(args.operation_file).read_text())
        node = writer.enqueue(operation)
        if args.command == "submit":
            writer.drain(node)
        result = writer.status(operation["operation_id"])
    elif args.command == "drain":
        writer.drain(args.node_id); result = {"node_id": args.node_id, "drained": True}
    elif args.command == "reconcile":
        result = writer.reconcile(args.operation_id)
    elif args.command == "resolve-not-applied":
        writer.resolve_not_applied(args.operation_id, args.reason)
        result = writer.status(args.operation_id)
    else:
        result = writer.status(args.operation_id)
    print(encoded(result))
    if args.command == "submit" and result["status"] != "done":
        return 4
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(encoded({"ok": False, "error": str(exc)}), file=sys.stderr)
        sys.exit(1)
