#!/usr/bin/env python3
"""Stage and verify a complete, immutable daemon script bundle outside TCC paths."""
import hashlib
import errno
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def install(source, destination):
    source, destination = Path(source), Path(destination)
    files = sorted(p for p in source.iterdir() if p.is_file() and p.suffix in ('.py', '.sh'))
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode() + b'\0' + path.read_bytes())
    destination.mkdir(parents=True, exist_ok=True)
    bundle = destination / digest.hexdigest()[:20]
    with tempfile.TemporaryDirectory(prefix='.stage-', dir=destination) as stage:
        for path in files:
            shutil.copy2(path, Path(stage) / path.name)
        # Isolated import uses only the installed bundle, never the source tree or PYTHONPATH.
        subprocess.run([sys.executable, '-I', '-c',
                        'import sys; sys.path.insert(0,sys.argv[1]); '
                        'import watch_filter, history, health, consumer_state, stage_watch, consumer_supervisor, message_marks, state_lifecycle; '
                        'from health import monitor', stage], check=True, cwd=stage)
        if not bundle.exists():
            try:
                os.rename(stage, bundle)
            except OSError as exc:
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
                # Another start published the identical bundle; verify it below.
        # Refuse a damaged existing bundle rather than claiming it is ready.
        for path in files:
            if (bundle / path.name).read_bytes() != path.read_bytes():
                raise ValueError(f'damaged runtime bundle: {bundle / path.name}')
    return bundle


if __name__ == '__main__':
    print(install(Path(__file__).parent, sys.argv[1]))
