#!/usr/bin/env python3
"""List referrers of a changed shared module for compatibility review; the module ships alone."""

from __future__ import annotations

import sys

# Reuse the path mapping helpers without creating bytecode files beside the scripts.
sys.dont_write_bytecode = True

import argparse
import json
from collections import deque
from pathlib import Path
import re
import subprocess

from affected_artifacts import (candidate_dirs, map_artifacts, matches, read_changed,
                                validate_artifacts)

MODULE_ROOT = "extensions/shared-modules/"
CODE_PATHS = ("*.js", "*.jsx", "*.ts", "*.tsx", "*.mjs", "*.cjs", "*.vue")
MAX_DEPTH = 8
BOUNDARY_PREFIX = r"(?<![A-Za-z0-9_])"
BOUNDARY_SUFFIX = r"(?![A-Za-z0-9_.\-])"


def run_git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(("git", "-C", str(repo), *args),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)


def validate_revision(revision: str) -> str:
    if not isinstance(revision, str) or not revision.strip():
        raise ValueError("--rev must be a nonempty revision")
    if revision.startswith("-") or len(revision) > 255 or "\x00" in revision:
        raise ValueError("--rev must be a revision, not an option")
    return revision


def module_name(path: str) -> str:
    if not path.startswith(MODULE_ROOT):
        return ""
    return path[len(MODULE_ROOT):].split("/", 1)[0]


def module_artifacts(artifacts: list[dict], name: str) -> list[dict]:
    path = MODULE_ROOT + name
    return [item for item in artifacts if matches(path, candidate_dirs(item))]


def grep_files(repo: Path, revision: str, needle: str) -> list[str]:
    process = run_git(repo, "grep", "-I", "-l", "-z", "-F", "-e", needle, revision,
                      "--", *CODE_PATHS)
    if process.returncode not in (0, 1):
        raise ValueError("git grep failed: "
                         + process.stderr.decode("utf-8", "replace").strip()[:200])
    prefix = revision + ":"
    files = []
    for record in process.stdout.split(b"\x00"):
        if not record:
            continue
        text = record.decode("utf-8", "surrogateescape")
        files.append(text[len(prefix):] if text.startswith(prefix) else text)
    return list(dict.fromkeys(files))


def references_module(repo: Path, revision: str, file_path: str, needle: str) -> bool:
    process = run_git(repo, "show", revision + ":" + file_path)
    if process.returncode != 0:
        raise ValueError("cannot read " + file_path + " at " + revision)
    text = process.stdout.decode("utf-8", "replace")
    pattern = BOUNDARY_PREFIX + re.escape(needle) + BOUNDARY_SUFFIX
    return re.search(pattern, text) is not None


def owned_index(repo: Path, artifacts: list[dict], paths: list[str]) -> tuple[dict, list, list]:
    if not paths:
        return {}, [], []
    result = map_artifacts(repo, artifacts, paths)
    owners = {}
    for entry in result["matched"]:
        for path in entry["files"]:
            owners[path] = entry["artifact"]
    return owners, result["unmatched"], result["ambiguous"]


def analyse(repo: Path, artifacts: list[dict], changed: list[str], revision: str) -> dict:
    seed_files: dict[str, list[str]] = {}
    for path in changed:
        name = module_name(path)
        if name:
            seed_files.setdefault(name, []).append(path)

    modules: list[dict] = []
    referrers: dict[str, dict] = {}
    compile_time: list[dict] = []
    unresolved: list[dict] = []
    hops = []
    queue = deque((name, 0) for name in sorted(seed_files))
    seen = set()
    while queue:
        name, depth = queue.popleft()
        if name in seen:
            continue
        seen.add(name)
        needle = MODULE_ROOT + name
        owners = module_artifacts(artifacts, name)
        if len(owners) != 1:
            unresolved.append({
                "file": needle, "module": name,
                "reason": ("No artifact owns this shared module directory" if not owners
                           else "Multiple artifacts claim this shared module"),
            })
            continue
        module = owners[0]
        candidates = [path for path in grep_files(repo, revision, needle)
                      if not path.startswith(needle + "/")
                      and references_module(repo, revision, path, needle)]
        owners_by_path, unmatched, ambiguous = owned_index(repo, artifacts, candidates)
        ambiguous_paths = {item["file"] for item in ambiguous}
        importers = []
        for path in candidates:
            owner = owners_by_path.get(path)
            if owner is None:
                if path in ambiguous_paths:
                    reason = next((item["reason"] for item in ambiguous if item["file"] == path),
                                  "Multiple artifacts could own this referrer")
                    unresolved.append({"file": path, "module": name, "reason": reason})
                else:
                    compile_time.append({"file": path, "module": name})
                continue
            importers.append({"file": path, "artifact": owner})
            via = referrers.setdefault(owner["url"], {"artifact": owner, "via": []})
            if name not in via["via"]:
                via["via"].append(name)
            hops.append(depth + 1)
            if owner["type"] == "shared-modules" and owner["name"] not in seen:
                if depth + 1 > MAX_DEPTH:
                    unresolved.append({"file": path, "module": name,
                                       "reason": "Dependency chain exceeded the depth limit"})
                else:
                    queue.append((owner["name"], depth + 1))
        modules.append({
            "artifact": module,
            "name": name,
            "depth": depth,
            "changed_files": seed_files.get(name, []),
            "importers": sorted(importers, key=lambda item: item["file"]),
        })

    for entry in referrers.values():
        entry["via"].sort()
    compile_time.sort(key=lambda item: (item["module"], item["file"]))
    unresolved.sort(key=lambda item: (item["module"], item["file"]))

    manual = bool(unresolved)
    if not seed_files:
        message = "No shared-module source files changed."
    elif manual:
        message = ("Manual review required: a shared module or one of its referrers cannot be "
                   "attributed to a single artifact, or the dependency chain is too deep.")
    else:
        message = ("Shared-module referrers load the module at runtime through its URN, so no host "
                   "rebuild is required by default; publish the changed module artifact and use the "
                   "referrer list only for compatibility review.")
        if compile_time:
            message += (" Referrers listed in compile_time_paths sit in non-artifact source dirs; "
                        "they embed the module at build time, so check whether this change alters "
                        "the reference itself instead of expanding the publish scope.")
    return {
        "revision": revision,
        "modules": sorted(modules, key=lambda item: item["name"]),
        "runtime_referrers": sorted(referrers.values(),
                                   key=lambda item: item["artifact"]["name"]),
        "compile_time_paths": compile_time,
        "unresolved": unresolved,
        "summary": {
            "module_count": len(seed_files),
            "visited_module_count": len(modules),
            "runtime_referrer_count": len(referrers),
            "compile_time_path_count": len(compile_time),
            "depth": max(hops) if hops else 0,
            "manual_review_required": manual,
            "message": message,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", required=True, help="existing repository directory")
    parser.add_argument("--artifacts", required=True, help="artifact_list JSON array file")
    parser.add_argument("--rev", default="HEAD",
                        help="revision to scan; pass the confirmed target branch SHA")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--files", help="UTF-8 changed paths, one per line; '-' or omitted reads stdin")
    inputs.add_argument("--files-json", help="JSON string array merging MR old_path/new_path; '-' reads stdin")
    parser.add_argument("--null", action="store_true",
                        help="NUL-separated git diff --name-only --no-renames -z paths")
    args = parser.parse_args()
    if args.null and args.files_json is not None:
        parser.error("--null cannot be combined with --files-json")

    try:
        repo = Path(args.repo).resolve()
        if not repo.is_dir():
            raise ValueError("--repo must be an existing directory")
        artifacts = validate_artifacts(json.loads(Path(args.artifacts).read_bytes().decode("utf-8")))
        revision = validate_revision(args.rev)
        probe = run_git(repo, "rev-parse", "--verify", revision + "^{commit}")
        if probe.returncode != 0:
            raise ValueError("--rev does not resolve to a commit in this repository")
        revision = probe.stdout.decode("utf-8").strip()
        json_input = args.files_json is not None
        path = args.files_json if json_input else (args.files if args.files is not None else "-")
        changed = read_changed(path, json_input, args.null)
        result = analyse(repo, artifacts, changed, revision)
        output = json.dumps(result, ensure_ascii=True, indent=2).encode("utf-8")
    except (OSError, ValueError, RuntimeError) as exc:
        print("invalid input: " + str(exc).splitlines()[0][:240], file=sys.stderr)
        return 2

    sys.stdout.buffer.write(output + b"\n")
    return 3 if result["summary"]["manual_review_required"] else 0


if __name__ == "__main__":
    sys.exit(main())
