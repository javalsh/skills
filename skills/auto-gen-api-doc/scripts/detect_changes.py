#!/usr/bin/env python3
"""检测 Java 接口变更，输出 auto-gen-api-doc 的候选方法清单。"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

EXCLUDED_DIRS = {".git", ".gradle", ".idea", "target", "build", "out", "node_modules"}
DTO_SUFFIXES = ("DTO", "Request", "Response", "Req", "Resp", "VO", "BO")
API_NAME_HINTS = ("Service", "ServiceImpl", "Controller", "Api", "Endpoint", "Facade")
WIKI_BASE = cfg("urls.wiki")

HUNK_RE = re.compile(r"@@ -\d+(?:,\d+)? \+(?P<start>\d+)(?:,(?P<count>\d+))? @@")
ZERO_SHA_RE = re.compile(r"^0{7,40}$")
CLASS_RE = re.compile(r"\b(?:class|interface|record|enum)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)")
PUBLIC_METHOD_RE = re.compile(
    r"\b(?:public|protected)\s+"
    r"(?:static\s+)?(?:final\s+)?(?:synchronized\s+)?"
    r"(?:<[^;{}()]+>\s+)?"
    r"(?P<return>[A-Za-z_][\w<>\[\].?,\s]*?)\s+"
    r"(?P<name>[a-z][A-Za-z0-9_]*)\s*\("
)
INTERFACE_METHOD_RE = re.compile(
    r"^\s*(?:<[^>]+>\s+)?"
    r"(?P<return>[A-Za-z_][\w<>\[\].?,\s]*?)\s+"
    r"(?P<name>[a-z][A-Za-z0-9_]*)\s*\(.*\)\s*"
    r"(?:throws\s+[A-Za-z0-9_.,\s]+)?;\s*$"
)


@dataclass(frozen=True)
class MethodInfo:
    name: str
    class_name: str
    source_file: str
    start_line: int
    end_line: int
    signature: str
    kind: str
    engine: str


@dataclass(frozen=True)
class Target:
    method_name: str
    class_name: str
    source_file: str
    start_line: int
    end_line: int
    kind: str
    engine: str
    reason: str
    confidence: str


def run_git(root: Path, args: list[str]) -> str:
    proc = subprocess.run(
        ["git", "-C", str(root), *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "git command failed")
    return proc.stdout


def git_optional(root: Path, args: list[str]) -> str:
    try:
        return run_git(root, args).strip()
    except RuntimeError:
        return ""


def load_push_record(path: str | None) -> dict:
    if not path:
        return {}
    record_path = Path(path)
    return json.loads(record_path.read_text(encoding="utf-8"))


def is_zero_sha(value: str) -> bool:
    return bool(ZERO_SHA_RE.fullmatch(value or ""))


def extract_project_name(repository: str | None, root: Path) -> str:
    candidates: list[str] = []
    text = str(repository or "").strip()
    if text:
        cleaned = re.split(r"[?#]", text.replace("\\", "/").rstrip("/"), maxsplit=1)[0]
        if cleaned.endswith(".git"):
            cleaned = cleaned[:-4]
        if "://" in cleaned:
            path = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/]+/?", "", cleaned)
        elif ":" in cleaned and "/" in cleaned.rsplit(":", 1)[-1]:
            path = cleaned.rsplit(":", 1)[-1]
        else:
            path = cleaned
        candidates.append(path.strip("/").split("/")[-1])
    candidates.append(root.name)
    for candidate in candidates:
        normalized = candidate.strip().lower()
        if normalized:
            return normalized
    return ""


def normalize_parent_page_id(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    match = re.search(r"pageId=(\d+)", text)
    if match:
        return match.group(1)
    return text


def resolve_wiki_parent_page(repository: str | None, root: Path, explicit_parent_page_id: str | None = None) -> dict:
    """父页面优先级：显式传参 > 统一配置工程映射 > 统一配置默认值。"""
    project_name = extract_project_name(repository, root)
    explicit_id = normalize_parent_page_id(explicit_parent_page_id)
    project_map = cfg("auto_gen_api_doc.project_parent_page_ids")
    if explicit_id:
        parent_id = explicit_id
        source = "explicit"
    elif project_name in project_map:
        parent_id = normalize_parent_page_id(project_map[project_name])
        source = "project-map"
    else:
        parent_id = normalize_parent_page_id(cfg("auto_gen_api_doc.default_parent_page_id"))
        source = "default" if parent_id else "user-required"
    return {
        "project_name": project_name,
        "parent_page_id": parent_id,
        "parent_page_url": f"{WIKI_BASE}/pages/viewpage.action?pageId={parent_id}" if parent_id else "",
        "source": source,
    }


def repository_from_event(event: dict) -> str:
    for key in ("repository", "project"):
        value = event.get(key)
        if isinstance(value, dict):
            text = (
                value.get("full_name")
                or value.get("path_with_namespace")
                or value.get("name")
                or value.get("web_url")
                or value.get("url")
            )
        else:
            text = value
        text = str(text or "").strip()
        if text:
            return text
    return str(event.get("repository_url") or "").strip()


def build_diff_range(base: str, head: str, mode: str) -> tuple[str, list[str]]:
    warnings: list[str] = []
    if mode == "push":
        if is_zero_sha(base):
            warnings.append("push before 是全 0，新分支首次推送无法还原完整提交范围；已降级为 after^..after。")
            return f"{head}^..{head}", warnings
        return f"{base}..{head}", warnings
    return f"{base}...{head}", warnings


def read_ci_env() -> dict:
    """从常见 CI 平台环境变量自获取 before/after/ref/仓库地址。

    覆盖 GitLab CI 与 GitHub Actions push 触发场景：平台在 pipeline 运行时将
    push 前/后 commit 写入环境变量，这是本地 git 历史本身不记录的信息。非 CI
    环境运行时返回空字典，由调用方回退到 git 推导或人工传入。
    """
    env = os.environ
    if env.get("GITLAB_CI"):
        return {
            "before": env.get("CI_COMMIT_BEFORE_SHA") or None,
            "after": env.get("CI_COMMIT_SHA") or None,
            "ref": env.get("CI_COMMIT_REF_NAME") or None,
            "repository_url": env.get("CI_PROJECT_URL") or env.get("CI_REPOSITORY_URL") or None,
            "source": "gitlab-ci",
        }
    if env.get("GITHUB_ACTIONS"):
        before = None
        after = env.get("GITHUB_SHA") or None
        event_path = env.get("GITHUB_EVENT_PATH")
        if event_path and Path(event_path).is_file():
            try:
                event_data = json.loads(Path(event_path).read_text(encoding="utf-8"))
                before = event_data.get("before") or before
                after = event_data.get("after") or after
            except (OSError, ValueError):
                pass
        repository = env.get("GITHUB_REPOSITORY")
        return {
            "before": before,
            "after": after,
            "ref": env.get("GITHUB_REF_NAME") or None,
            "repository_url": f"https://github.com/{repository}" if repository else None,
            "source": "github-actions",
        }
    return {}


def infer_context(root: Path, args: argparse.Namespace, event: dict) -> tuple[str, str, str, dict]:
    event = dict(event)
    warnings = list(event.get("warnings") or [])
    ci_env = read_ci_env()

    head = (
        args.after
        or event.get("after")
        or ci_env.get("after")
        or git_optional(root, ["rev-parse", "HEAD"])
        or args.head
    )
    base = args.before or event.get("before") or ci_env.get("before")
    push_like = bool(
        args.before
        or args.after
        or args.push_record
        or event.get("before")
        or event.get("after")
        or ci_env.get("before")
        or ci_env.get("after")
    )
    diff_mode = args.diff_mode or ("push" if push_like else "merge-base")

    if diff_mode == "push" and not base:
        base = git_optional(root, ["rev-parse", f"{head}^"])
        if base:
            warnings.append("未收到 push before（本地也未命中 CI 环境变量），已用 after^ 作为降级 before；多 commit push 可能不完整。")
        else:
            base = args.base
            diff_mode = "merge-base"
            warnings.append("未收到 push before 且无法解析 after^，已降级为 base...head 分支对比。")
    elif not base:
        base = args.base

    event.setdefault("after", head)
    event.setdefault("before", base)
    event.setdefault("ref", ci_env.get("ref") or git_optional(root, ["symbolic-ref", "--quiet", "--short", "HEAD"]))
    repository = repository_from_event(event)
    if not repository:
        event["repository_url"] = ci_env.get("repository_url") or git_optional(root, ["config", "--get", "remote.origin.url"])
    if ci_env.get("source"):
        event.setdefault("ci_source", ci_env["source"])
    if getattr(args, "parent_page_id", None):
        event["parent_page_id"] = args.parent_page_id
    event["warnings"] = warnings
    return base, head, diff_mode, event


def rel_path(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def is_excluded(path: Path) -> bool:
    return any(part in EXCLUDED_DIRS for part in path.parts)


def java_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*.java"):
        if not is_excluded(path.relative_to(root)):
            yield path


def changed_java_files(root: Path, diff_range: str) -> list[tuple[str, Path]]:
    output = run_git(root, ["diff", "--name-status", "--diff-filter=ACMRT", diff_range, "--"])
    files: list[tuple[str, Path]] = []
    for raw in output.splitlines():
        if not raw.strip():
            continue
        parts = raw.split("\t")
        status = parts[0]
        file_name = parts[-1]
        if not file_name.endswith(".java"):
            continue
        path = root / file_name
        if path.exists() and not is_excluded(path.relative_to(root)):
            files.append((status, path))
    return files


def changed_new_lines(root: Path, diff_range: str, path: Path) -> set[int]:
    output = run_git(root, ["diff", "--unified=0", diff_range, "--", rel_path(root, path)])
    lines: set[int] = set()
    for raw in output.splitlines():
        match = HUNK_RE.search(raw)
        if not match:
            continue
        start = int(match.group("start"))
        count = int(match.group("count") or "1")
        if count == 0:
            lines.add(start)
        else:
            lines.update(range(start, start + count))
    return lines


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def class_name_from(path: Path, text: str) -> str:
    match = CLASS_RE.search(text)
    return match.group("name") if match else path.stem


def file_kind(path: Path, text: str) -> str:
    stem = path.stem
    if "@ThriftInterface" in text or "@ThriftService" in text:
        return "thrift"
    if "@RestController" in text or re.search(r"@Controller\b", text):
        return "http"
    if "Controller" in stem:
        return "http"
    if "Service" in stem or "Facade" in stem or "Api" in stem:
        return "thrift"
    return "unknown"


def engine_for(kind: str) -> str:
    return "gen-api-doc" if kind == "thrift" else "manual-review"


def looks_like_api_container(path: Path, text: str) -> bool:
    if file_kind(path, text) in {"thrift", "http"}:
        return True
    return any(hint in path.stem for hint in API_NAME_HINTS)


def is_dto_file(path: Path, text: str) -> bool:
    name = class_name_from(path, text)
    return name.endswith(DTO_SUFFIXES)


def collect_signature(lines: list[str], index: int) -> tuple[str, int]:
    parts = [lines[index].strip()]
    end = index
    for offset in range(1, 8):
        joined = " ".join(parts)
        if ")" in joined and ("{" in joined or ";" in joined):
            break
        nxt = index + offset
        if nxt >= len(lines):
            break
        parts.append(lines[nxt].strip())
        end = nxt
    return " ".join(parts), end


def annotation_start(lines: list[str], index: int) -> int:
    start = index
    cursor = index - 1
    while cursor >= 0:
        stripped = lines[cursor].strip()
        if not stripped:
            if start == index:
                break
            start = cursor
            cursor -= 1
            continue
        if (
            stripped.startswith("@")
            or stripped.startswith("//")
            or stripped.startswith("/*")
            or stripped.startswith("*")
            or stripped.startswith("*/")
        ):
            start = cursor
            cursor -= 1
            continue
        break
    return start


def method_end(lines: list[str], start_index: int, signature_end: int) -> int:
    signature = " ".join(line.strip() for line in lines[start_index : signature_end + 1])
    if ";" in signature and "{" not in signature:
        return signature_end
    depth = 0
    seen_body = False
    for index in range(start_index, len(lines)):
        line = re.sub(r'"(?:\\.|[^"\\])*"', '""', lines[index])
        depth += line.count("{")
        if "{" in line:
            seen_body = True
        depth -= line.count("}")
        if seen_body and depth <= 0:
            return index
    return max(start_index, signature_end)


def parse_methods(path: Path, root: Path) -> list[MethodInfo]:
    text = read_text(path)
    lines = text.splitlines()
    class_name = class_name_from(path, text)
    kind = file_kind(path, text)
    engine = engine_for(kind)
    is_interface_file = bool(re.search(r"\binterface\s+" + re.escape(class_name) + r"\b", text))
    methods: list[MethodInfo] = []

    for index, line in enumerate(lines):
        signature, signature_end = collect_signature(lines, index)
        match = PUBLIC_METHOD_RE.search(signature)
        if not match and is_interface_file:
            match = INTERFACE_METHOD_RE.search(signature)
        if not match:
            continue
        name = match.group("name")
        if name == class_name or name in {"if", "for", "while", "switch", "catch"}:
            continue
        start = annotation_start(lines, index)
        end = method_end(lines, index, signature_end)
        methods.append(
            MethodInfo(
                name=name,
                class_name=class_name,
                source_file=rel_path(root, path),
                start_line=start + 1,
                end_line=end + 1,
                signature=signature,
                kind=kind,
                engine=engine,
            )
        )
    return methods


def target_from(method: MethodInfo, reason: str, confidence: str) -> Target:
    return Target(
        method_name=method.name,
        class_name=method.class_name,
        source_file=method.source_file,
        start_line=method.start_line,
        end_line=method.end_line,
        kind=method.kind,
        engine=method.engine,
        reason=reason,
        confidence=confidence,
    )


def method_touched(method: MethodInfo, changed_lines: set[int]) -> bool:
    return any(method.start_line <= line <= method.end_line for line in changed_lines)


def class_level_change(methods: list[MethodInfo], changed_lines: set[int]) -> bool:
    if not methods or not changed_lines:
        return False
    first_method_line = min(method.start_line for method in methods)
    return any(line < first_method_line for line in changed_lines)


def unique_targets(targets: Iterable[Target]) -> list[Target]:
    by_key: dict[tuple[str, str, str], Target] = {}
    rank = {"high": 2, "medium": 1}
    for target in targets:
        key = (target.method_name, target.source_file, target.engine)
        existing = by_key.get(key)
        if not existing or rank[target.confidence] > rank[existing.confidence]:
            by_key[key] = target
    return sorted(by_key.values(), key=lambda item: (item.engine, item.source_file, item.start_line, item.method_name))


def direct_dto_references(root: Path, dto_names: set[str]) -> tuple[list[Target], set[str]]:
    if not dto_names:
        return [], set()
    targets: list[Target] = []
    referenced: set[str] = set()
    for path in java_files(root):
        text = read_text(path)
        if not looks_like_api_container(path, text):
            continue
        for method in parse_methods(path, root):
            matched = {dto for dto in dto_names if re.search(rf"\b{re.escape(dto)}\b", method.signature)}
            if matched:
                referenced.update(matched)
                targets.append(target_from(method, "dto_signature_reference", "medium"))
    return targets, referenced


def detect(root: Path, base: str, head: str, diff_mode: str, event: dict) -> dict:
    diff_range, warnings = build_diff_range(base, head, diff_mode)
    changed_files = changed_java_files(root, diff_range)
    targets: list[Target] = []
    manual_review: list[str] = list(event.get("warnings") or []) + list(warnings)
    changed_dtos: set[str] = set()

    for status, path in changed_files:
        text = read_text(path)
        relative = rel_path(root, path)
        methods = parse_methods(path, root)
        if is_dto_file(path, text):
            changed_dtos.add(class_name_from(path, text))
            continue
        if not looks_like_api_container(path, text):
            continue

        changed_lines = changed_new_lines(root, diff_range, path)
        touched = [method for method in methods if method_touched(method, changed_lines)]
        if touched:
            targets.extend(target_from(method, "method_diff", "high") for method in touched)
        elif status.startswith("A") and methods:
            targets.extend(target_from(method, "new_api_file", "high") for method in methods)
        elif class_level_change(methods, changed_lines):
            targets.extend(target_from(method, "class_level_api_change", "medium") for method in methods)
        elif methods:
            manual_review.append(f"{relative}: 文件发生变更，但未能把 diff 行精确映射到方法，请人工确认。")

    dto_targets, referenced_dtos = direct_dto_references(root, changed_dtos)
    targets.extend(dto_targets)
    for dto in sorted(changed_dtos - referenced_dtos):
        manual_review.append(f"DTO {dto} 发生变更，未找到直接出现在接口方法签名中的引用；嵌套影响需人工复核。")

    final_targets = unique_targets(targets)
    name_count: dict[str, int] = {}
    for target in final_targets:
        if target.engine == "gen-api-doc":
            name_count[target.method_name] = name_count.get(target.method_name, 0) + 1
    duplicates = sorted(name for name, count in name_count.items() if count > 1)
    for name in duplicates:
        manual_review.append(f"方法名 {name} 在多个候选接口中出现；gen-api-doc 按方法名提取，发布前需确认是否重名歧义。")

    gen_methods = sorted({target.method_name for target in final_targets if target.engine == "gen-api-doc"})
    repository = repository_from_event(event)
    wiki_parent_page = resolve_wiki_parent_page(repository, root, event.get("parent_page_id"))
    return {
        "root": str(root),
        "base_ref": base,
        "head_ref": head,
        "diff_mode": diff_mode,
        "diff_range": diff_range,
        "push_event": {
            "ref": event.get("ref"),
            "before": event.get("before"),
            "after": event.get("after"),
            "repository": repository,
            "context_source": event.get("ci_source") or "local-git",
        },
        "wiki_parent_page": wiki_parent_page,
        "changed_files": [{"status": status, "path": rel_path(root, path)} for status, path in changed_files],
        "targets": [asdict(target) for target in final_targets],
        "gen_api_doc_methods": gen_methods,
        "duplicate_method_names": duplicates,
        "manual_review": sorted(set(manual_review)),
    }


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_summary(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Auto Gen API Doc 检测摘要",
        "",
        f"- root: `{data['root']}`",
        f"- mode: `{data['diff_mode']}`",
        f"- diff: `{data['diff_range']}`",
        f"- push ref: `{data['push_event'].get('ref') or ''}`",
        f"- context source: `{data['push_event'].get('context_source') or 'local-git'}`",
        f"- repository: `{data['push_event'].get('repository') or ''}`",
        f"- project name: `{(data.get('wiki_parent_page') or {}).get('project_name') or ''}`",
        f"- wiki parent page: `{(data.get('wiki_parent_page') or {}).get('parent_page_id') or ''}` ({(data.get('wiki_parent_page') or {}).get('parent_page_url') or ''})",
        f"- wiki parent source: `{(data.get('wiki_parent_page') or {}).get('source') or ''}`",
        f"- changed java files: {len(data['changed_files'])}",
        f"- auto methods: {len(data['gen_api_doc_methods'])}",
        "",
        "## 可交给 gen-api-doc 的方法",
    ]
    if data["gen_api_doc_methods"]:
        for method in data["gen_api_doc_methods"]:
            lines.append(f"- `{method}`")
    else:
        lines.append("- 无")

    lines.extend(["", "## 候选明细"])
    if data["targets"]:
        for target in data["targets"]:
            lines.append(
                "- `{method}` `{engine}` `{confidence}` `{reason}` - {file}:{line}".format(
                    method=target["method_name"],
                    engine=target["engine"],
                    confidence=target["confidence"],
                    reason=target["reason"],
                    file=target["source_file"],
                    line=target["start_line"],
                )
            )
    else:
        lines.append("- 无")

    lines.extend(["", "## 人工复核"])
    if data["manual_review"]:
        lines.extend(f"- {item}" for item in data["manual_review"])
    else:
        lines.append("- 无")

    lines.extend(["", "## 下一步命令"])
    if data["gen_api_doc_methods"]:
        joined = " ".join(data["gen_api_doc_methods"])
        parent_id = (data.get("wiki_parent_page") or {}).get("parent_page_id") or "<父页面ID，须用户输入并确认>"
        lines.append(f"```bash\npython3 <gen-api-doc>/scripts/fetch_sources.py {joined}\n```")
        lines.append("父页面缺省按统一配置解析（显式 parent_page_id > 工程映射 > 默认值）；解析为空时必须先向用户询问父页面并获确认，不得发布：")
        lines.append(f"```bash\nuv run --with requests python3 <gen-api-doc>/scripts/publish.py --parent-id {parent_id} --all\n```")
    else:
        lines.append("无需执行 gen-api-doc。")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="检测 Java push 记录中的接口文档候选方法")
    parser.add_argument("--root", default=".", help="Java 工程根目录，默认当前目录")
    parser.add_argument("--base", default="origin/master", help="基准 ref，默认 origin/master")
    parser.add_argument("--head", default="HEAD", help="目标 ref，默认 HEAD")
    parser.add_argument("--before", help="push 记录中的 before commit；提供后默认按 before..after 比较")
    parser.add_argument("--after", help="push 记录中的 after commit；提供后默认按 before..after 比较")
    parser.add_argument("--push-record", help="上游触发器 skill 传入的 push 记录 JSON 文件")
    parser.add_argument("--parent-page-id", help="接口文档父页面 ID 或 wiki URL；可选，未传时按统一配置解析（工程映射 auto_gen_api_doc.project_parent_page_ids，其次默认 auto_gen_api_doc.default_parent_page_id）；解析为空时须用户输入并确认")
    parser.add_argument("--diff-mode", choices=("merge-base", "push"), help="merge-base 使用 base...head；push 使用 before..after")
    parser.add_argument("--output", default=".ai/auto-gen-api-doc/targets.json", help="JSON 输出路径")
    parser.add_argument("--summary", help="可选：Markdown 摘要输出路径；默认不生成非必要摘要文件")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = Path(args.root).resolve()
    try:
        event = load_push_record(args.push_record)
        run_git(root, ["rev-parse", "--is-inside-work-tree"])
        base, head, diff_mode, event = infer_context(root, args, event)
        data = detect(root, base, head, diff_mode, event)
    except Exception as exc:  # noqa: BLE001 - CLI 需要统一错误出口
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    write_json(root / args.output, data)
    print(f"已写入 {args.output}")
    if args.summary:
        write_summary(root / args.summary, data)
        print(f"已写入 {args.summary}")
    if data["gen_api_doc_methods"]:
        print("gen-api-doc methods: " + ", ".join(data["gen_api_doc_methods"]))
    else:
        print("未检测到可自动生成的 gen-api-doc 方法")
    if data["manual_review"]:
        print(f"manual review: {len(data['manual_review'])} item(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
