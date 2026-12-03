#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
KUBECTL=${KUBECTL:-kubectl}
K3D=${K3D:-k3d}
CONTEXT=${CONTEXT:-k3d-boardy-lab9}
CLUSTER=${CLUSTER:-boardy-lab9}
BASE=${BASE:-http://127.0.0.1:18090}
OUT="$ROOT/lab/lab9/evidence/cluster-restart.txt"
QUERY="SELECT (SELECT COUNT(*) FROM boardy.users), (SELECT COUNT(*) FROM boardy.ads), (SELECT COUNT(*) FROM boardy_api.comments);"
k() { "$KUBECTL" --context "$CONTEXT" "$@"; }
counts() { k -n boardy exec deployment/mysql -- sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -Nse "$1"' sh "$QUERY"; }

BEFORE=$(counts)
"$K3D" cluster stop "$CLUSTER"
START=$(date +%s)
"$K3D" cluster start "$CLUSTER" --wait
for attempt in $(seq 1 120); do
  if curl -fsS --max-time 2 "$BASE/health" >/dev/null \
    && curl -fsS --max-time 5 "$BASE/" >/dev/null \
    && curl -fsS --max-time 5 "$BASE/api/ads/1/comments" >/dev/null; then
    break
  fi
  if [ "$attempt" = 120 ]; then
    echo 'Boardy did not recover after cluster restart' >&2
    exit 1
  fi
  sleep 2
done
HTTP_READY=$(date +%s)
for app in mysql redis php api nginx; do
  k -n boardy rollout status "deployment/$app" --timeout=300s
done
FULL_READY=$(date +%s)
AFTER=$(counts)
{
  echo "counts_before=$BEFORE"
  echo "counts_after=$AFTER"
  echo "counts_equal=$([ "$BEFORE" = "$AFTER" ] && echo true || echo false)"
  echo "http_recovery_seconds=$((HTTP_READY-START))"
  echo "full_recovery_seconds=$((FULL_READY-START))"
  k -n boardy get pods -o wide
  curl -fsS "$BASE/release.txt"
} | tee "$OUT"
[ "$BEFORE" = "$AFTER" ]
