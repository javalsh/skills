#!/usr/bin/env bash
# Start/stop the event bridge without keeping a Codex turn open.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
OP="${1:?usage: codex-bridge.sh start|stop|status <watch-id> [--thread UUID]}"; shift
KEY="${1:?watch-id required}"; shift
WD="$(find_watch_dir_by_group "$KEY")"
[ -n "$WD" ] || die "no instance for $KEY"
ID="$(basename "$WD")"
LABEL="com.dingtalk-watch.codex.$ID"
PLIST="$LAUNCH_AGENTS/$LABEL.plist"

case "$OP" in
  start)
    ASYNC_PROBE=0
    if [ "${1:-}" = --async-probe ]; then ASYNC_PROBE=1; shift; fi
    python3 "$SCRIPTS_DIR/codex_bridge.py" --watch-dir "$WD" configure "$@"
    if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
      launchctl bootout "gui/$(id -u)/$LABEL"
    fi
    # launchd cannot read a repository under Desktop/Documents on every machine.
    BIN="$WD/codex-bridge/bin"
    mkdir -p "$BIN" "$LAUNCH_AGENTS"
    cp "$SCRIPTS_DIR/"*.py "$SCRIPTS_DIR/"*.sh "$BIN/"
    python3 - "$PLIST" "$LABEL" "$WD" "$BIN" "$PATH" "$(command -v python3)" <<'PY'
import os, plistlib, sys
path, label, wd, scripts, search_path, python = sys.argv[1:]
with open(path, 'wb') as f:
    environment = {'PATH': search_path, 'HOME': os.path.expanduser('~'),
                   'DINGTALK_WATCH_ROOT': os.path.dirname(wd)}
    if os.environ.get('CODEX_HOME'):
        environment['CODEX_HOME'] = os.environ['CODEX_HOME']
    plistlib.dump({'Label': label, 'ProgramArguments': [python, scripts+'/codex_bridge.py', '--watch-dir', wd, 'run'],
                  'EnvironmentVariables': environment,
                  'RunAtLoad': True, 'KeepAlive': {'SuccessfulExit': False}, 'ThrottleInterval': 15,
                  'StandardOutPath': wd+'/codex-bridge.log', 'StandardErrorPath': wd+'/codex-bridge.log'}, f)
PY
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    if [ "$ASYNC_PROBE" = 1 ]; then
      python3 "$SCRIPTS_DIR/codex_bridge.py" --watch-dir "$WD" status
      # A reused verified instance does not receive another probe.
      if python3 - "$WD" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1]) / 'codex-bridge/state.json'
sys.exit(0 if p.exists() and json.loads(p.read_text()).get('probe_verified') else 1)
PY
      then bash "$SCRIPTS_DIR/codex-bridge.sh" announce-ready "$ID"; fi
      exit 0
    fi
    python3 - "$WD" "$BIN" <<'PY'
import json, sys, time
sys.path.insert(0, sys.argv[2])
from codex_bridge import Bridge
b = Bridge(sys.argv[1])
deadline = time.monotonic()+55
while time.monotonic() < deadline:
    status = b.status()
    if status['bridge'] == 'running' and status['probe_verified']:
        print(json.dumps(status, ensure_ascii=False)); break
    # A warning may race a successful desktop receipt. Wait for that same token;
    # never turn a warning into a second submission.
    time.sleep(1)
else:
    sys.exit('Codex probe has not been acknowledged; listener readiness is not proof of chat wake-up. Check codex-bridge status.')
PY
    ;;
  announce-ready)
    python3 "$SCRIPTS_DIR/maintenance.py" --watch-dir "$WD" startup
    ;;
  stop)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    python3 - "$WD" "$SCRIPTS_DIR" <<'PY'
import sys
sys.path.insert(0, sys.argv[2])
from codex_bridge import Bridge, lock, read, save
b = Bridge(sys.argv[1])
with lock(b.root):
    cfg = read(b.config_path, {})
    if cfg:
        cfg['enabled'] = False
        save(b.config_path, cfg)
print('Codex bridge disabled; events, tasks and uncertain wake deliveries retained')
PY
    ;;
  status) python3 "$SCRIPTS_DIR/codex_bridge.py" --watch-dir "$WD" status ;;
  *) die "unknown operation: $OP" ;;
esac
