#!/usr/bin/env python3
"""Plan reviewed artifact batches offline; never execute builds or deployments."""

from __future__ import annotations

import sys

# Import the shared validator without creating bytecode files beside the scripts.
sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path
import re
from typing import Optional

from affected_artifacts import validate_artifacts


def positive_integer(value: str) -> int:
    if not re.fullmatch(r"\+?[0-9]+", value):
        raise argparse.ArgumentTypeError("batch size must be a positive integer")
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("batch size must be a positive integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError("batch size must be a positive integer")
    return number


def plan_batches(artifacts: object, mode: str = "list",
                 batch_size: Optional[int] = None) -> dict:
    # JSON comparison must distinguish True from 1 despite Python equality.
    validate_artifacts(artifacts)
    seen = {}
    selected = []
    for index, item in enumerate(artifacts):
        url = item["url"]
        metadata = json.dumps(item, sort_keys=True, ensure_ascii=False, allow_nan=False)
        if url in seen:
            if seen[url] != metadata:
                raise ValueError("artifact {}: conflicting metadata for the same url".format(index))
            continue
        seen[url] = metadata
        selected.append(item)

    batches = []
    size = batch_size if batch_size is not None else len(selected)
    if selected:
        for start in range(0, len(selected), size):
            items = selected[start:start + size]
            batches.append({
                "index": len(batches) + 1,
                "count": len(items),
                "artifacts": items,
                "urls": [item["url"] for item in items],
            })
    return {
        "mode": mode,
        "artifact_count": len(selected),
        "batch_size": batch_size,
        "batch_count": len(batches),
        "batches": batches,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--artifacts", required=True,
                        help="UTF-8 JSON array of final, manually reviewed artifacts")
    parser.add_argument("--mode", choices=("list", "build", "deploy"), default="list",
                        help="requested execution mode recorded in the plan only (default: list)")
    parser.add_argument("--batch-size", type=positive_integer,
                        help="maximum artifacts per batch; omit to select all in one batch")
    args = parser.parse_args()
    try:
        artifacts = json.loads(Path(args.artifacts).read_bytes().decode("utf-8"))
        result = plan_batches(artifacts, args.mode, args.batch_size)
        output = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
    except (OSError, ValueError, RecursionError) as exc:
        message = str(exc).splitlines()[0][:240]
        print("invalid input: " + message, file=sys.stderr)
        return 2

    sys.stdout.buffer.write(output + b"\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
