#!/usr/bin/env python3
"""读取 GitLab Merge Request 元信息与 diff，作为 auto-gen-api-doc 的 MR 调试入口。"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

MR_URL_RE = re.compile(r"^(?P<base>https?://[^/]+)/(?P<project>.+?)/-/merge_requests/(?P<iid>\d+)(?:[/?#].*)?$")
API_NAME_HINTS = ("Service", "ServiceImpl", "Controller", "Api", "Endpoint", "Facade")
DTO_SUFFIXES = ("DTO", "Request", "Response", "Req", "Resp", "VO", "BO")


def parse_mr_url(url: str) -> dict[str, str]:
    match = MR_URL_RE.match(url.strip())
    if not match:
        raise ValueError("无法解析 GitLab MR URL，期望格式为 https://host/group/project/-/merge_requests/<iid>")
    return {
        "base_url": match.group("base"),
        "project_path": match.group("project"),
        "iid": match.group("iid"),
    }


def api_get(base_url: str, token: str, path: str) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{base_url}/api/v4/{path}",
        headers={"PRIVATE-TOKEN": token, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - internal GitLab URL
        charset = response.headers.get_content_charset() or "utf-8"
        return json.loads(response.read().decode(charset))


def project_api_path(project_path: str) -> str:
    return f"projects/{urllib.parse.quote(project_path, safe='') }"


def classify_file(path: str) -> str:
    if not path.endswith(".java"):
        return "non-java"
    stem = Path(path).stem
    if stem.endswith(DTO_SUFFIXES):
        return "dto"
    if any(hint in stem for hint in API_NAME_HINTS):
        return "api-container"
    return "java"


def diff_added_lines(diff: str) -> list[str]:
    lines = []
    for raw in diff.splitlines():
        if raw.startswith("+++") or raw.startswith("---"):
            continue
        if raw.startswith("+"):
            lines.append(raw[1:])
    return lines


def summarize_change(change: dict[str, Any]) -> dict[str, Any]:
    new_path = change.get("new_path") or change.get("old_path") or ""
    diff = change.get("diff") or ""
    added_lines = diff_added_lines(diff)
    thrift_fields = []
    field_names = []
    for index, line in enumerate(added_lines):
        stripped = line.strip()
        if stripped.startswith("@ThriftField"):
            thrift_fields.append(stripped)
            for lookahead in added_lines[index + 1 : index + 6]:
                match = re.search(r"\bprivate\s+([\w<>?,\s]+)\s+(\w+)\s*;", lookahead.strip())
                if match:
                    field_names.append({"type": " ".join(match.group(1).split()), "name": match.group(2)})
                    break
    return {
        "old_path": change.get("old_path"),
        "new_path": new_path,
        "new_file": bool(change.get("new_file")),
        "deleted_file": bool(change.get("deleted_file")),
        "renamed_file": bool(change.get("renamed_file")),
        "classification": classify_file(new_path),
        "added_thrift_fields": thrift_fields,
        "added_field_names": field_names,
        "diff": diff,
    }


def build_report(mr_url: str, token: str) -> dict[str, Any]:
    parsed = parse_mr_url(mr_url)
    project_path = parsed["project_path"]
    iid = parsed["iid"]
    prefix = project_api_path(project_path)
    mr = api_get(parsed["base_url"], token, f"{prefix}/merge_requests/{iid}")
    changes = api_get(parsed["base_url"], token, f"{prefix}/merge_requests/{iid}/changes")
    summarized_changes = [summarize_change(item) for item in changes.get("changes", [])]
    api_candidates = [
        item
        for item in summarized_changes
        if item["classification"] in {"dto", "api-container"} or item["added_thrift_fields"]
    ]
    return {
        "mr": {
            "url": mr.get("web_url") or mr_url,
            "iid": mr.get("iid"),
            "title": mr.get("title"),
            "state": mr.get("state"),
            "source_branch": mr.get("source_branch"),
            "target_branch": mr.get("target_branch"),
            "sha": mr.get("sha"),
            "merge_commit_sha": mr.get("merge_commit_sha"),
        },
        "project_path": project_path,
        "changes_count": len(summarized_changes),
        "changes": summarized_changes,
        "api_candidates": api_candidates,
    }


def write_outputs(report: dict[str, Any], output: Path, summary: Path | None = None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if summary is None:
        return

    mr = report["mr"]
    lines = [
        "# GitLab MR 接口文档影响摘要",
        "",
        f"- MR: {mr.get('url')}",
        f"- title: {mr.get('title')}",
        f"- state: {mr.get('state')}",
        f"- source_branch: `{mr.get('source_branch')}`",
        f"- target_branch: `{mr.get('target_branch')}`",
        f"- changed files: {report['changes_count']}",
        "",
        "## 候选接口/DTO 变更",
    ]
    if report["api_candidates"]:
        for item in report["api_candidates"]:
            lines.append(f"- `{item['new_path']}` ({item['classification']})")
            for field in item["added_field_names"]:
                lines.append(f"  - added field: `{field['name']}: {field['type']}`")
    else:
        lines.append("- 未发现 DTO / Service / Controller / Thrift 候选变更")

    lines.extend(["", "## 全量文件列表"])
    for item in report["changes"]:
        lines.append(f"- `{item['new_path']}` ({item['classification']})")
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="读取 GitLab MR 信息与 diff，供 auto-gen-api-doc 调试分析")
    parser.add_argument("--mr-url", required=True, help="GitLab MR URL")
    parser.add_argument("--token-env", default="GITLAB_TOKEN", help="GitLab token 所在环境变量名，默认 GITLAB_TOKEN")
    parser.add_argument("--output", default=".ai/auto-gen-api-doc/mr-context.json")
    parser.add_argument("--summary", help="可选：Markdown 摘要输出路径；默认不生成非必要摘要文件")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    token = os.environ.get(args.token_env) or os.environ.get(args.token_env, "")
    if not token:
        token = os.environ.get("GITLAB_TOKEN") or ""
    if not token:
        print(f"Error: 缺少 GitLab token，请设置环境变量 {args.token_env}，不要在命令行传明文 token", file=sys.stderr)
        return 1
    try:
        report = build_report(args.mr_url, token)
    except Exception as exc:  # noqa: BLE001 - CLI 统一错误出口
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    summary = Path(args.summary) if args.summary else None
    write_outputs(report, Path(args.output), summary)
    print(f"已写入 {args.output}")
    if args.summary:
        print(f"已写入 {args.summary}")
    print(f"api_candidates={len(report['api_candidates'])} changes={report['changes_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
