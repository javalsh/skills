#!/usr/bin/env python3
"""把项目目录追加进 Qoder 工作区（需求拆解/开发中发现工作区缺仓时使用）。

工作区配置存在 Qoder 应用数据库的 workspaces 表 root_paths_json（JSON 路径数组），
运行时动态生效。脚本只追加不删除、幂等可重跑；写入前把旧值备份到 DB 同目录。

用法：
  add-workspace-project.py --workspace <工作区名> --project <项目绝对路径> [--project ...] [--dry-run]
  add-workspace-project.py --watch-dir <监听实例目录> --project <项目绝对路径> [--dry-run]
    # --watch-dir 从 target.json 读 workspace 名，监听 AI 直接用本方式
  add-workspace-project.py --list   # 列出全部工作区与路径

工作区名支持精确匹配或唯一前缀/子串匹配；多个候选时列出让调用者选。
执行成功后记得：新仓补建同名需求分支、把新项目写进 brief「工程范围」。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sqlite3
import sys

DEFAULT_DBS = [
    os.path.expanduser("~/Library/Application Support/com.qoder.app.stable/main.sqlite"),
    os.path.expanduser("~/Library/Application Support/Qoder/main.sqlite"),
]


def fail(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(2)


def resolve_db(db):
    if db:
        path = os.path.expanduser(db)
        if os.path.exists(path) and os.path.getsize(path) > 0:
            return path
        fail(f"db not found or empty: {path}")
    for path in DEFAULT_DBS:
        if os.path.exists(path) and os.path.getsize(path) > 0:
            return path
    fail("cannot locate Qoder main.sqlite; pass --db explicitly")


def load_workspaces(conn):
    rows = conn.execute(
        "SELECT workspace_id, name, workspace_source, root_paths_json, updated_at, archived "
        "FROM workspaces WHERE deleted_at IS NULL ORDER BY updated_at DESC").fetchall()
    return rows


def find_workspace(rows, name):
    exact = [r for r in rows if r["name"] == name and not r["archived"]]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        fail("multiple workspaces share this exact name; pass a more specific name")
    hits = [r for r in rows if name in r["name"] and not r["archived"]]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        print("no matching workspace; candidates:", file=sys.stderr)
    else:
        print("ambiguous workspace name; candidates:", file=sys.stderr)
    for r in rows:
        if not r["archived"]:
            print(f"  - {r['name']}（{json.dumps(json.loads(r['root_paths_json']), ensure_ascii=False)}）", file=sys.stderr)
    sys.exit(2)


def normalize_projects(paths):
    out = []
    for p in paths:
        p = os.path.expanduser(p)
        if not os.path.isabs(p):
            fail(f"project path must be absolute: {p}")
        if not os.path.isdir(p):
            fail(f"project path is not an existing directory: {p}")
        out.append(os.path.realpath(p))
    return out


def main():
    parser = argparse.ArgumentParser(description="add project directories to a Qoder workspace")
    parser.add_argument("--workspace", help="workspace name (exact or unique prefix/substring)")
    parser.add_argument("--watch-dir", help="dingtalk-watch instance dir; workspace name read from target.json")
    parser.add_argument("--project", action="append", default=[], help="absolute project directory (repeatable)")
    parser.add_argument("--db", help="override Qoder main.sqlite path")
    parser.add_argument("--list", action="store_true", help="list all workspaces and their root paths")
    parser.add_argument("--dry-run", action="store_true", help="print the planned update without writing")
    args = parser.parse_args()

    db_path = resolve_db(args.db)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    rows = load_workspaces(conn)

    if args.list:
        for r in rows:
            mark = "（已归档）" if r["archived"] else ""
            print(f"{r['name']}{mark}  [{r['workspace_source']}]")
            for p in json.loads(r["root_paths_json"]):
                print(f"    {p}")
        conn.close()
        return

    if args.watch_dir:
        target_path = os.path.join(args.watch_dir, "target.json")
        if not os.path.exists(target_path):
            fail(f"watch-dir has no target.json: {args.watch_dir}")
        with open(target_path, encoding="utf-8") as f:
            target = json.load(f)
        workspace = target.get("workspace") or target.get("group_title")
        if not workspace:
            fail("target.json has neither workspace nor group_title")
        print(f"[watch-dir] workspace = {workspace}")
    else:
        workspace = args.workspace
    if not workspace:
        fail("pass --workspace or --watch-dir")
    if not args.project:
        fail("pass at least one --project <absolute path>")

    row = find_workspace(rows, workspace)
    if row["workspace_source"] != "local":
        fail(f"workspace_source is {row['workspace_source']!r}; only local workspaces are supported")
    current = json.loads(row["root_paths_json"])
    projects = normalize_projects(args.project)
    added = [p for p in projects if p not in current]
    already = [p for p in projects if p in current]

    for p in already:
        print(f"already present: {p}")
    if not added:
        print("nothing to add")
        conn.close()
        return

    new_value = json.dumps(current + added, ensure_ascii=False)
    print(f"workspace: {row['name']}")
    print(f"adding {len(added)} project(s):")
    for p in added:
        print(f"  + {p}")

    if args.dry_run:
        print("dry-run: no write")
        conn.close()
        return

    backup = db_path + f".root_paths.bak-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    with open(backup, "w", encoding="utf-8") as f:
        json.dump({"workspace_id": row["workspace_id"], "name": row["name"],
                   "root_paths_json": row["root_paths_json"]}, f, ensure_ascii=False, indent=2)
    print(f"backup: {backup}")

    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "UPDATE workspaces SET root_paths_json = ?, updated_at = ? WHERE workspace_id = ?",
        (new_value, int(datetime.datetime.now().timestamp() * 1000), row["workspace_id"]))
    conn.commit()
    check = conn.execute("SELECT root_paths_json FROM workspaces WHERE workspace_id = ?",
                         (row["workspace_id"],)).fetchone()
    conn.close()
    verified = json.loads(check["root_paths_json"])
    if set(added) - set(verified):
        fail("write verification failed: added paths missing after update; restore from backup")
    print(f"done: workspace now has {len(verified)} root paths")
    print("提醒：新仓补建同名需求分支；把新项目写进 brief「工程范围」后继续拆解/开发。")


if __name__ == "__main__":
    main()
