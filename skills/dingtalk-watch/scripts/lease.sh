#!/usr/bin/env bash
# 哨兵租约：会话持有者续租，守护进程据此判断「有人在岗消费」。
# Usage: lease.sh --hold <群名|watch-id>       # 常驻续租（放到后台跑，随会话结束而退出）
#        lease.sh --status <群名|watch-id>     # 打印租约状态
#        lease.sh --release <群名|watch-id>    # 主动释放租约
set -u
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

MODE="${1:?usage: lease.sh --hold|--status|--release <群名|watch-id>}"; shift
KEY="${1:?usage: lease.sh --hold|--status|--release <群名|watch-id>}"; shift
[ $# -eq 0 ] || die "unexpected arg $1"
WD="$(find_watch_dir_by_group "$KEY")"
[ -n "$WD" ] || die "no instance for $KEY"

case "$MODE" in
  --hold)
    exec python3 -u - "$WD" "$SCRIPTS_DIR" <<'PY'
import sys
sys.path.insert(0, sys.argv[2])
from watch_common import lease_hold
lease_hold(sys.argv[1])
PY
    ;;
  --status)
    exec python3 -u - "$WD" "$SCRIPTS_DIR" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[2])
from watch_common import lease_state
state, info = lease_state(sys.argv[1])
print(json.dumps({"lease": state, **info}, ensure_ascii=False))
PY
    ;;
  --release)
    python3 - "$WD" "$SCRIPTS_DIR" <<'PY' || exit $?
import sys
sys.path.insert(0, sys.argv[2])
from watch_common import lease_release
lease_release(sys.argv[1])
PY
    echo "lease released: $WD"
    ;;
  *) die "unknown mode $MODE" ;;
esac
