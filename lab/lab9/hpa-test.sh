#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
KUBECTL=${KUBECTL:-kubectl}
CONTEXT=${CONTEXT:-k3d-boardy-lab9}
DURATION=${1:-120}
OUT="$ROOT/lab/lab9/evidence/hpa-100-users"
mkdir -p "$ROOT/lab/lab9/evidence"
k() { "$KUBECTL" --context "$CONTEXT" "$@"; }

k apply -f "$ROOT/lab/lab9/k8s/40-hpa.yaml"
k -n kube-system rollout status deployment/metrics-server --timeout=180s
k wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout=180s
sleep 20
k -n boardy get hpa > "$OUT-before.txt"
(
  while true; do
    date -u +%Y-%m-%dT%H:%M:%SZ
    k -n boardy get hpa
    k -n boardy top pods
    k top nodes
    sleep 5
  done
) > "$OUT-watch.txt" 2>&1 &
WATCH_PID=$!
set +e
node "$ROOT/lab/lab9/100-users.mjs" "$DURATION" 100 "$OUT.json" > "$OUT-load.log" 2>&1
LOAD_STATUS=$?
set -e
kill "$WATCH_PID" 2>/dev/null || true
wait "$WATCH_PID" 2>/dev/null || true
k -n boardy get hpa,deploy,rs,pods -o wide > "$OUT-after.txt"
k -n boardy get hpa -o yaml > "$OUT-hpa.yaml"
cat "$OUT-load.log"
k delete -f "$ROOT/lab/lab9/k8s/40-hpa.yaml"
k -n boardy scale deployment/php --replicas=2
k -n boardy scale deployment/api --replicas=2
k -n boardy rollout status deployment/php --timeout=180s
k -n boardy rollout status deployment/api --timeout=180s
echo "load_status=$LOAD_STATUS"
exit "$LOAD_STATUS"
