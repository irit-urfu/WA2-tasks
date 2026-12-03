#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
KUBECTL=${KUBECTL:-kubectl}
CONTEXT=${CONTEXT:-k3d-boardy-lab9}
RELEASE=${1:?usage: rollout.sh v1|v2}
DURATION=${2:-75}
mkdir -p "$ROOT/lab/lab9/evidence"
OUT="$ROOT/lab/lab9/evidence/rollout-$RELEASE"
k() { "$KUBECTL" --context "$CONTEXT" "$@"; }

k -n boardy get deploy,rs,pods -o wide > "$OUT-before.txt"
node "$ROOT/lab/lab9/rollout-load.mjs" "$DURATION" "$OUT.json" > "$OUT-load.log" 2>&1 &
LOAD_PID=$!
sleep 5
START=$(date +%s)
k -n boardy set image deployment/php php="boardy-php:$RELEASE"
k -n boardy set image deployment/api api="boardy-api:$RELEASE"
k -n boardy set image deployment/nginx nginx="boardy-nginx:$RELEASE"
k -n boardy rollout status deployment/php --timeout=240s
k -n boardy rollout status deployment/api --timeout=240s
k -n boardy rollout status deployment/nginx --timeout=240s
END=$(date +%s)
set +e
wait "$LOAD_PID"
LOAD_STATUS=$?
set -e
{
  echo "release=$RELEASE"
  echo "rollout_seconds=$((END-START))"
  echo "load_status=$LOAD_STATUS"
  k -n boardy rollout history deployment/php
  k -n boardy rollout history deployment/api
  k -n boardy rollout history deployment/nginx
  k -n boardy get deploy,rs,pods -o wide
  curl -fsS http://127.0.0.1:18090/release.txt
} > "$OUT-after.txt"
cat "$OUT-load.log"
exit "$LOAD_STATUS"
