#!/usr/bin/env python3
"""用 Confluence cqlSearch 搜索候选接口文档。

不写 wiki，只输出候选结果，供上游触发器 skill 或用户决策。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

WIKI_BASE = cfg("urls.wiki")
SEARCH_ENDPOINT = f"{WIKI_BASE}/rest/searchv3/1.0/cqlSearch"


def load_api_data(source: Path) -> list[dict[str, Any]]:
    if source.is_file():
        files = [source]
    else:
        files = sorted(source.glob("api_data*.json"))
    items: list[dict[str, Any]] = []
    for file in files:
        data = json.loads(file.read_text(encoding="utf-8"))
        title = str(data.get("title") or "").strip()
        method_name = str(data.get("method_name") or file.stem.replace("api_data_", "")).strip()
        service_name = str(data.get("service_name") or "").strip()
        route = str(data.get("route") or "").strip()
        query = title or method_name or route
        if not query:
            continue
        items.append(
            {
                "data_file": str(file),
                "title": title,
                "method_name": method_name,
                "service_name": service_name,
                "route": route,
                "query": query,
            }
        )
    return items


def build_url(endpoint: str, user: str, session_uuid: str, query: str, start: int, limit: int) -> str:
    cql = f'siteSearch ~ "{escape_cql_text(query)}"'
    params = {
        "user": user,
        "sessionUuid": session_uuid,
        "cql": cql,
        "start": str(start),
        "limit": str(limit),
        "excerpt": "highlight",
        "includeArchivedSpaces": "false",
    }
    return f"{endpoint}?{urllib.parse.urlencode(params)}"


def escape_cql_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def fetch_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - internal wiki URL
        charset = response.headers.get_content_charset() or "utf-8"
        return json.loads(response.read().decode(charset))


def first_value(*values: Any) -> str:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def nested(data: dict[str, Any], *path: str) -> Any:
    current: Any = data
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def extract_results(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw_results = payload.get("results")
    if raw_results is None and isinstance(payload.get("data"), dict):
        raw_results = payload["data"].get("results")
    if raw_results is None:
        raw_results = payload.get("content") or []
    if not isinstance(raw_results, list):
        return []

    results: list[dict[str, Any]] = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        content = item.get("content") if isinstance(item.get("content"), dict) else {}
        entity = item.get("entity") if isinstance(item.get("entity"), dict) else {}
        title = first_value(item.get("title"), content.get("title"), entity.get("title"))
        page_id = first_value(
            item.get("id"),
            item.get("contentId"),
            content.get("id"),
            entity.get("id"),
            nested(item, "resultGlobalContainer", "id"),
        )
        webui = first_value(
            item.get("url"),
            nested(item, "_links", "webui"),
            nested(content, "_links", "webui"),
            nested(entity, "_links", "webui"),
        )
        if webui.startswith("/"):
            webui = WIKI_BASE + webui
        if not webui and page_id:
            webui = f"{WIKI_BASE}/pages/viewpage.action?pageId={page_id}"
        excerpt = first_value(item.get("excerpt"), item.get("highlight"), item.get("bodyTextHighlights"))
        results.append(
            {
                "title": title,
                "page_id": page_id,
                "url": webui,
                "excerpt": excerpt,
                "raw_type": first_value(item.get("type"), content.get("type"), entity.get("type")),
            }
        )
    return results


def run_search(args: argparse.Namespace) -> dict[str, Any]:
    user = args.user or os.environ.get("WIKI_SEARCH_USER")
    session_uuid = args.session_uuid or os.environ.get("WIKI_SEARCH_SESSION_UUID")
    if not user:
        raise ValueError("缺少 wiki 搜索 user，请传 --user 或设置 WIKI_SEARCH_USER")
    if not session_uuid:
        raise ValueError("缺少 wiki 搜索 sessionUuid，请传 --session-uuid 或设置 WIKI_SEARCH_SESSION_UUID；不要把 sessionUuid 写入仓库")

    tasks = [{"query": args.query, "title": args.query, "method_name": "", "service_name": "", "route": ""}] if args.query else load_api_data(Path(args.source))
    if not tasks:
        raise ValueError(f"未找到可搜索的 api_data 文件或 query：{args.source}")

    output_tasks = []
    for task in tasks:
        url = build_url(args.endpoint, user, session_uuid, task["query"], args.start, args.limit)
        payload = fetch_json(url)
        results = extract_results(payload)
        output_tasks.append(
            {
                **task,
                "search_url_without_session": scrub_session(url),
                "result_count": len(results),
                "action": "update_candidate" if results else "create",
                "candidates": results,
            }
        )
    return {"tasks": output_tasks}


def scrub_session(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    safe_params = [(key, "<hidden>" if key == "sessionUuid" else value) for key, value in params]
    return urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(safe_params)))


def write_outputs(report: dict[str, Any], output: Path, summary: Path | None = None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if summary is None:
        return

    lines = ["# Wiki 接口文档搜索结果", ""]
    for task in report["tasks"]:
        lines.append(f"## {task.get('title') or task.get('query')}")
        lines.append(f"- query: `{task['query']}`")
        lines.append(f"- action: `{task['action']}`")
        lines.append(f"- result_count: {task['result_count']}")
        if task["candidates"]:
            lines.append("- candidates:")
            for index, candidate in enumerate(task["candidates"], start=1):
                lines.append(f"  {index}. {candidate.get('title') or '(无标题)'} | {candidate.get('url') or '(无链接)'}")
        else:
            lines.append("- candidates: 无，允许新增文档")
        lines.append("")
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text("\n".join(lines), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="搜索 wiki 中可能已存在的接口文档")
    parser.add_argument("--source", default=".", help="api_data 文件或目录，默认当前目录")
    parser.add_argument("--query", help="直接搜索指定关键词；提供后忽略 --source")
    parser.add_argument("--user", help="wiki 搜索 user；也可用 WIKI_SEARCH_USER")
    parser.add_argument("--session-uuid", help="wiki 搜索 sessionUuid；也可用 WIKI_SEARCH_SESSION_UUID，禁止写入仓库")
    parser.add_argument("--endpoint", default=SEARCH_ENDPOINT, help="cqlSearch endpoint")
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--output", default=".ai/auto-gen-api-doc/wiki-search.json")
    parser.add_argument("--summary", help="可选：Markdown 摘要输出路径；默认不生成非必要摘要文件")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        report = run_search(args)
    except Exception as exc:  # noqa: BLE001 - CLI 统一错误出口
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    summary = Path(args.summary) if args.summary else None
    write_outputs(report, Path(args.output), summary)
    update_candidate_count = sum(1 for task in report["tasks"] if task["action"] == "update_candidate")
    create_count = sum(1 for task in report["tasks"] if task["action"] == "create")
    print(f"update_candidate={update_candidate_count} create={create_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
