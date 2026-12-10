#!/usr/bin/env python3
"""Maintainer-side repair for fact-source listener bindings written with a
non-canonical profile (bare corpId) or a wrong conversation_id.

Bypasses listener-stage identity gates on purpose: a maintainer with edit
access to the seven documents rewrites each binding block directly, keeping the
original instance_id and generation so the bound instance can resume later
once its local login is fixed. Use only when the bound instance cannot repair
itself (e.g. its machine runs an older skill or a bare-corpId login).

Usage:
  repair-binding-maintainer.py <事实源目录URL> --cid <本群cid> \
      --binding-profile <corpId:userId> [--profile <本机dws profile>] [--dry-run]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fact_writer import Dws, words, section, section_range

NAMES = ("00-总控", "01-需求", "02-前端方案", "03-后端方案", "04-接口契约", "05-测试与上线", "06-缺陷记录")
BINDING_TITLE = "监听写入绑定"


def active_profile(api):
    data = api.call(["profile", "list"], "")
    profiles = data.get("profiles") or []
    current = data.get("currentProfile")
    if current and ":" in current:
        return current
    hits = [p.get("profile") for p in profiles if p.get("profile") and ":" in p.get("profile", "")]
    if len(hits) != 1:
        sys.exit("cannot resolve a single full corpId:userId profile; pass --profile explicitly")
    return hits[0]


def list_documents(api, profile, folder, tolerate_missing=False):
    data = api.call(["doc", "+list", "--folder", folder], profile)
    nodes = {n["name"]: n["nodeId"] for n in data.get("nodes", []) if n.get("name") in NAMES}
    missing = [n for n in NAMES if n not in nodes]
    if missing and not tolerate_missing:
        sys.exit(f"folder lacks documents: {missing}")
    if len(nodes) + (len(missing) if tolerate_missing else 0) != 7:
        sys.exit("folder contains unexpected extra documents; repair must target exactly the seven")
    return nodes, missing


def read_binding_block(tree):
    start, end = section_range(tree, BINDING_TITLE)
    codes = [n for n in tree[start:end] if isinstance(n, list) and n[0] == "code"]
    if len(codes) != 1:
        sys.exit("binding section must contain exactly one code block")
    block = codes[0]
    try:
        value = json.loads(block[1].get("code") or "{}")
    except ValueError:
        sys.exit("binding block is not valid JSON")
    return block, value


def replace_binding_block(tree, value):
    """Replace the binding code block with the canonical attr-only form; docs
    created by the older toolchain carry a rendered span that wins on write."""
    start, end = section_range(tree, BINDING_TITLE)
    indexes = [i for i in range(start, end) if isinstance(tree[i], list) and tree[i][0] == "code"]
    if len(indexes) != 1:
        sys.exit("binding section must contain exactly one code block")
    index = indexes[0]
    old = tree[index]
    uuid_ = old[1].get("uuid") if isinstance(old[1], dict) and old[1].get("uuid") else None
    tree[index] = ["code", {"uuid": uuid_ or hashlib.sha256(
        json.dumps(["binding", value["document_name"]], ensure_ascii=False).encode()).hexdigest()[:32],
        "syntax": "json", "code": json.dumps(value, ensure_ascii=False, sort_keys=True)}]


def new_binding(value, name, cid, profile, documents, control_node):
    updated = dict(value)
    updated.update({"profile": profile, "conversation_id": cid, "document_name": name,
                    "schema": 1, "control_node": control_node})
    if name == NAMES[0]:
        updated["documents"] = documents
    else:
        updated.pop("documents", None)
    return updated


def add_missing_docs(api, profile, args, folder, folder_id):
    """Bring a live folder from six documents to seven: create the missing
    documents from templates, each carrying a binding block identical to the
    current control binding (same instance_id / generation), then extend the
    control document's documents manifest."""
    import tempfile
    from pathlib import Path as _Path
    templates = _Path(__file__).resolve().parent.parent / "assets" / "fact-source"
    nodes, missing = list_documents(api, profile, folder, tolerate_missing=True)
    if not missing:
        print("all seven documents already present")
        return
    control_node = nodes[NAMES[0]]
    control_tree, control_rev = api.read(control_node, profile)
    _, control = read_binding_block(control_tree)
    if not control or not control.get("instance_id") or not control.get("generation"):
        sys.exit("control binding is invalid; repair the binding first")
    info = api.call(["doc", "info", "--node", folder_id], profile)
    group_title = info.get("title") or info.get("name") or ""
    folder_url = "https://alidocs.dingtalk.com/i/nodes/" + folder_id
    all_docs = dict(nodes)
    created = []
    with tempfile.TemporaryDirectory() as tmp:
        for name in missing:
            body = (templates / (name + ".md")).read_text(encoding="utf-8")
            body = body.replace("（需求群名）", group_title).replace("{{事实源目录链接}}", folder_url)
            value = new_binding(control, name, control["conversation_id"], control["profile"],
                                {**all_docs, name: None}, control_node)
            body += "\n\n## " + BINDING_TITLE + "\n\n```json\n" + json.dumps(
                value, ensure_ascii=False, sort_keys=True) + "\n```\n"
            body_file = _Path(tmp) / (name + ".md")
            body_file.write_text(body, encoding="utf-8")
            if args.dry_run:
                print(f"[dry-run] would create {name} bound to instance {control['instance_id'][:12]} "
                      f"generation {control['generation']}")
                created.append(name)
                continue
            result = api.call(["doc", "create", "--folder", folder_id, "--name", name,
                               "--content-file", str(body_file), "--yes"], profile)
            node_id = result.get("nodeId")
            if not node_id:
                sys.exit(f"{name}: create failed: {json.dumps(result, ensure_ascii=False)[:200]}")
            all_docs[name] = node_id
            created.append(name)
            print(f"created {name}: {node_id}")
    if args.dry_run:
        return
    if created:
        documents = {k: v for k, v in all_docs.items() if v}
        if len(documents) != 7:
            sys.exit("document set is not seven after creation; do not touch the manifest")
        tree, rev = api.read(control_node, profile)
        updated = new_binding(control, NAMES[0], control["conversation_id"], control["profile"],
                              documents, control_node)
        replace_binding_block(tree, updated)
        api.write(control_node, profile, tree, rev)
        print(f"control manifest updated to seven documents (rev {rev})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", help="fact-source directory URL or nodeId")
    parser.add_argument("--cid", help="the group's conversation_id (repair mode)")
    parser.add_argument("--binding-profile",
                        help="full corpId:userId to write into the binding (bound instance's human; repair mode)")
    parser.add_argument("--profile", help="this machine's dws profile (default: auto-detect)")
    parser.add_argument("--dry-run", action="store_true", help="print planned changes without writing")
    parser.add_argument("--add-missing-docs", action="store_true",
                        help="create missing NAMES documents from templates, bound to the current writer, "
                             "and extend the control manifest")
    args = parser.parse_args()

    api = Dws()
    profile = args.profile or active_profile(api)
    if args.add_missing_docs:
        info = api.call(["doc", "info", "--node", args.folder], profile)
        if info.get("nodeType") != "folder":
            sys.exit("--add-missing-docs requires the folder URL, not a document URL")
        add_missing_docs(api, profile, args, args.folder, info["nodeId"])
        return

    if not args.cid or not args.binding_profile:
        sys.exit("repair mode requires --cid and --binding-profile")
    if ":" not in args.binding_profile:
        sys.exit("--binding-profile must be the full corpId:userId format")
    if profile.split(":")[0] != args.binding_profile.split(":")[0]:
        sys.exit("session profile and binding profile belong to different corporations")

    documents, missing = list_documents(api, profile, args.folder)
    control_node = documents[NAMES[0]]
    changed = []

    for name, node_id in documents.items():
        tree, rev = api.read(node_id, profile)
        block, current = read_binding_block(tree)
        if not current:
            sys.exit(f"{name}: binding block is empty; nothing to preserve, aborting")
        if not current.get("instance_id"):
            sys.exit(f"{name}: binding lacks instance_id; aborting")
        updated = new_binding(current, name, args.cid, args.binding_profile,
                              documents, None if name == NAMES[0] else control_node)
        if updated == current:
            continue
        replace_binding_block(tree, updated)
        changed.append({"name": name, "node": node_id, "revision": rev, "before": current, "after": updated})

    if not changed:
        print("nothing to repair: all seven bindings already match")
        return

    for c in changed:
        print(f"[{'dry-run' if args.dry_run else 'plan'}] {c['name']} rev={c['revision']}")
        print(f"  before: {json.dumps(c['before'], ensure_ascii=False)}")
        print(f"  after:  {json.dumps(c['after'], ensure_ascii=False)}")
    if args.dry_run:
        print(f"dry-run: {len(changed)} document(s) would be rewritten")
        return

    for name, node_id in documents.items():
        tree, rev = api.read(node_id, profile)
        block, current = read_binding_block(tree)
        updated = new_binding(current, name, args.cid, args.binding_profile,
                              documents, None if name == NAMES[0] else control_node)
        if updated == current:
            print(f"{name}: already correct, skipped")
            continue
        replace_binding_block(tree, updated)
        api.write(node_id, profile, tree, rev)
        tree2, rev2 = api.read(node_id, profile)
        _, verify_value = read_binding_block(tree2)
        if verify_value != updated:
            sys.exit(f"{name}: write did not verify on readback; stopping before touching other documents")
        print(f"{name}: repaired (rev {rev} -> {rev2})")

    print(f"done: {len(documents)} documents verified")


if __name__ == "__main__":
    main()
