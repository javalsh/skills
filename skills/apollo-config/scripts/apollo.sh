#!/usr/bin/env bash
# Resolve the helper relative to this package; never interpolate arguments into code.
set -euo pipefail
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 -B "$SCRIPT_DIR/apollo.py" "$@"
