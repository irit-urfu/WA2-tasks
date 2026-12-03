#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
KUBECTL=${KUBECTL:-kubectl}
CONTEXT=${CONTEXT:-k3d-boardy-lab9}
APP=${1:?usage: drill-pod.sh php|api|mysql|redis [graceful|forced]}
MODE=${2:-graceful}
DURATION=${3:-45}
BASE=${BASE:-http://127.0.0.1:18090}
WS_PORT=${WS_PORT:-18091}
mkdir -p "$ROOT/lab/lab9/evidence"
OUT="$ROOT/lab/lab9/evidence/drill-$APP-$MODE"
k() { "$KUBECTL" --context "$CONTEXT" "$@"; }

POD=$(k -n boardy get pods -l "app=$APP" -o name | head -n 1)
echo "selected=$POD" | tee "$OUT-action.txt"

if [ "$APP" = api ]; then
  k -n boardy port-forward "$POD" "$WS_PORT:8000" > "$OUT-port-forward.log" 2>&1 &
  PF_PID=$!
  trap 'kill "$PF_PID" 2>/dev/null || true; wait "$PF_PID" 2>/dev/null || true' EXIT
  for attempt in $(seq 1 30); do
    if curl -fsS --max-time 2 "http://127.0.0.1:$WS_PORT/health" >/dev/null; then
      break
    fi
    if [ "$attempt" = 30 ]; then
      echo 'WebSocket target did not become ready' >&2
      exit 1
    fi
    sleep 1
  done
  export BOARDY_WS="ws://127.0.0.1:$WS_PORT/ws"
  export BOARDY_WS_RECONNECT="${BASE/http/ws}/api/ws"
fi

node "$ROOT/lab/lab9/rollout-load.mjs" "$DURATION" "$OUT.json" > "$OUT-load.log" 2>&1 &
LOAD_PID=$!
sleep 5
if [ "$MODE" = forced ]; then
  k -n boardy delete "$POD" --force --grace-period=0 --wait=true | tee -a "$OUT-action.txt"
else
  k -n boardy delete "$POD" --wait=true | tee -a "$OUT-action.txt"
fi
k -n boardy rollout status "deployment/$APP" --timeout=240s | tee -a "$OUT-action.txt"
set +e
wait "$LOAD_PID"
LOAD_STATUS=$?
set -e
k -n boardy get pods -o wide > "$OUT-after.txt"
cat "$OUT-load.log"
exit "$LOAD_STATUS"
