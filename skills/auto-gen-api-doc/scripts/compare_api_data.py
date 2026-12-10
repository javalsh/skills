#!/usr/bin/env python3
"""比较 before/after api_data，判断接口入参/出参是否变化。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

PARAM_SECTIONS = ("request_params", "response_params")


def load_api_data(source: Path) -> dict[str, dict[str, Any]]:
    files = [source] if source.is_file() else sorted(source.glob("api_data*.json"))
    result: dict[str, dict[str, Any]] = {}
    for file in files:
        data = json.loads(file.read_text(encoding="utf-8"))
        method = data.get("method_name") or file.stem.replace("api_data_", "")
        result[method] = data
    return result


def normalize_type(value: Any) -> str:
    return " ".join(str(value or "").split())


def flatten_params(params: list[dict[str, Any]], prefix: str = "") -> dict[str, dict[str, Any]]:
    flattened: dict[str, dict[str, Any]] = {}
    for item in params or []:
        name = str(item.get("name") or item.get("field") or "<anonymous>")
        path = f"{prefix}.{name}" if prefix else name
        flattened[path] = {
            "type": normalize_type(item.get("type")),
            "required": bool(item.get("required", False)),
        }
        children = item.get("children") or []
        if isinstance(children, list):
            flattened.update(flatten_params(children, path))
    return flattened


def diff_flat(old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]]) -> dict[str, Any]:
    old_keys = set(old)
    new_keys = set(new)
    added = sorted(new_keys - old_keys)
    removed = sorted(old_keys - new_keys)
    modified = []
    for key in sorted(old_keys & new_keys):
        if old[key] != new[key]:
            modified.append({"path": key, "before": old[key], "after": new[key]})
    return {"added": added, "removed": removed, "modified": modified}


def section_changed(diff: dict[str, Any]) -> bool:
    return bool(diff["added"] or diff["removed"] or diff["modified"])


def compare_method(method: str, old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any]:
    if old is None and new is None:
        raise ValueError(f"method {method} missing in both sides")
    if old is None:
        return {"method_name": method, "status": "new", "request_changed": True, "response_changed": True}
    if new is None:
        return {"method_name": method, "status": "deleted", "request_changed": True, "response_changed": True}

    request_diff = diff_flat(flatten_params(old.get("request_params", [])), flatten_params(new.get("request_params", [])))
    response_diff = diff_flat(flatten_params(old.get("response_params", [])), flatten_params(new.get("response_params", [])))
    request_changed = section_changed(request_diff)
    response_changed = section_changed(response_diff)
    return {
        "method_name": method,
        "status": "changed" if request_changed or response_changed else "unchanged",
        "request_changed": request_changed,
        "response_changed": response_changed,
        "request_diff": request_diff,
        "response_diff": response_diff,
    }


def write_markdown(path: Path, report: dict[str, Any]) -> None:
    lines = ["# API 入参出参变化报告", ""]
    for item in report["methods"]:
        lines.append(f"## {item['method_name']}")
        lines.append(f"- status: `{item['status']}`")
        lines.append(f"- request_changed: `{item['request_changed']}`")
        lines.append(f"- response_changed: `{item['response_changed']}`")
        for section in PARAM_SECTIONS:
            diff = item.get(section.replace("_params", "_diff"))
            if not diff:
                continue
            lines.append(f"- {section} added: {', '.join(diff['added']) or '无'}")
            lines.append(f"- {section} removed: {', '.join(diff['removed']) or '无'}")
            if diff["modified"]:
                lines.append(f"- {section} modified:")
                for change in diff["modified"]:
                    lines.append(f"  - `{change['path']}`: `{change['before']}` -> `{change['after']}`")
            else:
                lines.append(f"- {section} modified: 无")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="比较 before/after api_data 入参出参结构")
    parser.add_argument("--before", required=True, help="before api_data 文件或目录")
    parser.add_argument("--after", required=True, help="after api_data 文件或目录")
    parser.add_argument("--methods", nargs="*", help="只比较指定方法；默认比较两侧全部方法")
    parser.add_argument("--output", default=".ai/auto-gen-api-doc/api-diff.json", help="JSON 报告输出路径")
    parser.add_argument("--summary", help="可选：Markdown 报告输出路径；默认不生成非必要报告文件")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    before = load_api_data(Path(args.before))
    after = load_api_data(Path(args.after))
    methods = args.methods or sorted(set(before) | set(after))
    report = {"methods": [compare_method(method, before.get(method), after.get(method)) for method in methods]}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.summary:
        write_markdown(Path(args.summary), report)
    changed = [item["method_name"] for item in report["methods"] if item["status"] != "unchanged"]
    print("changed methods: " + (", ".join(changed) if changed else "none"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
