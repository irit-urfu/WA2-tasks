#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
KUBECTL=${KUBECTL:-kubectl}
CONTEXT=${CONTEXT:-k3d-boardy-lab9}
APP=${1:?usage: drill-pod.sh php|api|mysql|redis [graceful|forced]}
MODE=${2:-graceful}
DURATION=${3:-45}
mkdir -p "$ROOT/lab/lab9/evidence"
OUT="$ROOT/lab/lab9/evidence/drill-$APP-$MODE"
k() { "$KUBECTL" --context "$CONTEXT" "$@"; }

node "$ROOT/lab/lab9/rollout-load.mjs" "$DURATION" "$OUT.json" > "$OUT-load.log" 2>&1 &
LOAD_PID=$!
sleep 5
POD=$(k -n boardy get pods -l "app=$APP" -o name | head -n 1)
echo "selected=$POD" | tee "$OUT-action.txt"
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
