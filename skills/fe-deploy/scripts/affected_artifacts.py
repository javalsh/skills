#!/usr/bin/env python3
"""Map changed repository paths to artifact metadata without deploying or writing files."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path, PureWindowsPath


TYPE_ROOTS = {
    "pages": "pages",
    "widgets": "widgets",
    "entries": "entries",
    "shared-modules": "extensions/shared-modules",
    "shared-packages": "node_modules",
}
DOT_TO_SLASH_TYPES = ("pages", "widgets", "entries")
DOC_NAMES = {
    "readme", "changelog", "contributing", "license", "licence", "notice",
    "authors", "code_of_conduct", "security", "support", "history",
}
DOC_SUFFIXES = {".md", ".markdown", ".txt", ".rst", ".adoc"}
DEPENDENCY_FILES = {
    "package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock",
    "pnpm-lock.yaml", "pnpm-lock.yml", "bun.lock", "bun.lockb",
}
IGNORED_DIRS = {
    ".ai-tracker", ".cursor", ".github", ".gitlab", ".idea", ".qoder", ".vscode",
}
AGENT_DOC_NAMES = {
    "agents.md", "claude.md", "gemini.md", ".cursorrules", ".windsurfrules",
}


def normalize_path(raw: str) -> str:
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ValueError("paths must be nonempty strings without NUL characters")
    if raw.startswith("/") or PureWindowsPath(raw).drive:
        raise ValueError(f"absolute paths are not allowed: {raw!r}")
    if ".." in raw.split("/"):
        raise ValueError(f"parent traversal is not allowed: {raw!r}")
    while raw.startswith("./"):
        raw = raw[2:]
    if any(part in ("", ".") for part in raw.split("/")):
        raise ValueError(f"expected a repository-relative file path: {raw!r}")
    return raw


def validate_artifacts(value: object) -> list[dict]:
    if not isinstance(value, list):
        raise ValueError("artifacts must be a JSON array")
    artifacts = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"artifact {index} must be an object")
        for field in ("name", "type", "url"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise ValueError(f"artifact {index}: {field} must be a nonempty string")
        normalize_path(item["name"])
        if "scope" in item:
            if not isinstance(item["scope"], str):
                raise ValueError(f"artifact {index}: scope must be a string")
            if item["scope"]:
                normalize_path(item["scope"])
        if item not in artifacts:
            artifacts.append(item)
    return artifacts


def candidate_dirs(artifact: dict) -> list[str]:
    type_ = artifact["type"]
    if type_ not in TYPE_ROOTS:
        return []
    root = TYPE_ROOTS[type_]
    if type_ != "shared-packages" and artifact.get("scope"):
        root = normalize_path(artifact["scope"])
    name = normalize_path(artifact["name"])
    dirs = [f"{root}/{name}"]
    if type_ in DOT_TO_SLASH_TYPES and "." in name:
        try:
            slashed = normalize_path(name.replace(".", "/"))
        except ValueError:
            return dirs
        if slashed != name:
            dirs.append(f"{root}/{slashed}")
    return dirs


def matches(file_path: str, dirs: list[str]) -> bool:
    return any(file_path == directory or file_path.startswith(directory + "/")
               for directory in dirs)


def repository_path(repo: Path, path: str) -> Path:
    target = repo / path
    try:
        target.resolve().relative_to(repo)
    except ValueError:
        raise ValueError(f"path resolves outside the repository: {path!r}") from None
    return target


def ignore_reason(path: str) -> str:
    first = path.split("/", 1)[0]
    if path.startswith("openspec/"):
        return "Explicitly ignored openspec/ path"
    if first in IGNORED_DIRS:
        return f"Tooling, editor, or agent configuration under {first}/"
    name = path.rsplit("/", 1)[-1].lower()
    suffix = Path(name).suffix
    stem = name[:-len(suffix)] if suffix else name
    if name in AGENT_DOC_NAMES:
        return "Agent instruction document with no runtime effect"
    if name.endswith(".d.ts"):
        return "TypeScript declaration file, erased at compile time"
    if stem in DOC_NAMES and (not suffix or suffix in DOC_SUFFIXES):
        return "Conventional documentation filename with a plain-text extension"
    if "docs" in path.split("/")[:-1] and suffix in DOC_SUFFIXES:
        return "Documentation text under a docs/ directory"
    return ""


def map_artifacts(repo: Path, artifacts: list[dict], changed: list[str]) -> dict:
    ignored = []
    active = []
    dependencies = set()
    for path in changed:
        repository_path(repo, path)
        reason = ignore_reason(path)
        if reason:
            ignored.append({"file": path, "reason": reason})
        else:
            active.append(path)
            if path.rsplit("/", 1)[-1] in DEPENDENCY_FILES:
                dependencies.add(path)

    candidates = []
    for artifact in artifacts:
        roots = []
        observed = []
        for directory in candidate_dirs(artifact):
            target = repository_path(repo, directory)
            if target.exists() and not target.is_dir():
                continue
            roots.append(directory)
            if target.is_dir() or any(matches(path, [directory])
                                      for path in active if path not in dependencies):
                observed.append(directory)
        candidates.append({"artifact": artifact, "directories": roots, "observed": observed})

    owned = [[] for _ in artifacts]
    unmatched = []
    ambiguous = []
    for path in active:
        hits = [] if path in dependencies else [
            index for index, candidate in enumerate(candidates)
            if matches(path, candidate["directories"])
        ]
        if not hits:
            unmatched.append(path)
        elif len(hits) > 1 or len(candidates[hits[0]]["observed"]) > 1:
            ambiguous.append({
                "file": path,
                "reason": ("Multiple artifacts match this path" if len(hits) > 1
                           else "Literal and dot-to-slash layouts cannot be uniquely attributed"),
                "candidates": [
                    {"artifact": candidates[index]["artifact"],
                     "directories": candidates[index]["observed"]}
                    for index in hits
                ],
            })
        else:
            owned[hits[0]].append(path)

    matched = [{"artifact": artifact, "files": files}
               for artifact, files in zip(artifacts, owned) if files]
    manual = bool(unmatched or ambiguous)
    unsupported = [{"type": type_} for type_ in sorted(
        {item["type"] for item in artifacts} - set(TYPE_ROOTS))]
    message = "Manual review required" if manual else "All paths matched or explicitly ignored"
    if not artifacts:
        message = "No artifacts supplied. " + message
    elif not matched:
        message = "Zero confirmed artifact matches. " + message
    if unsupported:
        message += (" Artifact types absent from the mapping: "
                    + ", ".join(entry["type"] for entry in unsupported)
                    + "; see summary.unsupported_types.")
    return {
        "matched": matched,
        "ignored": ignored,
        "unmatched": unmatched,
        "ambiguous": ambiguous,
        "summary": {
            "artifact_count": len(artifacts),
            "matched_artifact_count": len(matched),
            "manual_review_required": manual,
            "unsupported_types": unsupported,
            "message": message,
        },
    }


def read_input(path: str) -> str:
    data = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
    return data.decode("utf-8")


def read_changed(path: str, json_input: bool, nul: bool) -> list[str]:
    text = read_input(path)
    if json_input:
        records = json.loads(text)
        if not isinstance(records, list):
            raise ValueError("files JSON must be an array of path strings (merged old_path/new_path)")
    elif nul:
        records = text.split("\x00") if text else []
        if records and records[-1] == "":
            records.pop()
    else:
        records = [line for line in text.split("\n") if line != ""]
    return list(dict.fromkeys(normalize_path(record) for record in records))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", required=True, help="artifact_list JSON array file")
    parser.add_argument("--repo", required=True, help="existing repository directory")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--files", help="UTF-8 changed paths, one per line; '-' or omitted reads stdin")
    inputs.add_argument("--files-json", help="JSON string array merging MR old_path/new_path; '-' reads stdin")
    parser.add_argument("--null", action="store_true",
                        help="NUL-separated git diff --name-only --no-renames -z paths; keep old and new paths")
    args = parser.parse_args()
    if args.null and args.files_json is not None:
        parser.error("--null cannot be combined with --files-json")

    try:
        repo = Path(args.repo).resolve()
        if not repo.is_dir():
            raise ValueError("--repo must be an existing directory")
        artifacts = validate_artifacts(json.loads(Path(args.artifacts).read_bytes().decode("utf-8")))
        json_input = args.files_json is not None
        path = args.files_json if json_input else (args.files if args.files is not None else "-")
        changed = read_changed(path, json_input, args.null)
        result = map_artifacts(repo, artifacts, changed)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 3 if result["summary"]["manual_review_required"] else 0


if __name__ == "__main__":
    sys.exit(main())
