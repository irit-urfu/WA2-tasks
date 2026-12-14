#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
KUBECTL=${KUBECTL:-kubectl}
CONTEXT=${CONTEXT:-k3d-boardy-lab9}
BASE=${BASE:-http://127.0.0.1:18090}
mkdir -p "$ROOT/lab/lab9/evidence"
START=$(date +%s)

k() { "$KUBECTL" --context "$CONTEXT" "$@"; }

k apply -f "$ROOT/lab/lab9/k8s/00-config.yaml"
k apply -f "$ROOT/lab/lab9/k8s/10-data.yaml"
k -n boardy rollout status deployment/mysql --timeout=300s
k -n boardy rollout status deployment/redis --timeout=300s
if ! k -n boardy get secret boardy-comment-jwt >/dev/null 2>&1; then
  echo 'Отсутствует Secret boardy-comment-jwt. Создайте его из ключей ДЗ 8 перед deploy.' >&2
  exit 1
fi
if k -n boardy get job boardy-migrate-v1 >/dev/null 2>&1; then
  COMPLETE=$(k -n boardy get job boardy-migrate-v1 -o jsonpath='{.status.conditions[?(@.type=="Complete")].status}')
  FAILED=$(k -n boardy get job boardy-migrate-v1 -o jsonpath='{.status.conditions[?(@.type=="Failed")].status}')
  if [ "$COMPLETE" = "True" ]; then
    echo 'Job boardy-migrate-v1 уже завершена; повторный apply не требуется'
  elif [ "$FAILED" = "True" ]; then
    k -n boardy delete job boardy-migrate-v1
    k apply -f "$ROOT/lab/lab9/k8s/20-migrate.yaml"
  else
    echo 'Job boardy-migrate-v1 уже существует и выполняется; жду её завершения'
  fi
else
  k apply -f "$ROOT/lab/lab9/k8s/20-migrate.yaml"
fi
if ! k -n boardy wait --for=condition=complete job/boardy-migrate-v1 --timeout=300s; then
  k -n boardy logs job/boardy-migrate-v1 --tail=200
  exit 1
fi
k apply -f "$ROOT/lab/lab9/k8s/50-rabbitmq.yaml"
k -n boardy rollout status deployment/rabbitmq --timeout=300s
k apply -f "$ROOT/lab/lab9/k8s/30-apps.yaml"
k -n boardy rollout restart deployment/php deployment/api deployment/nginx
k -n boardy rollout status deployment/php --timeout=300s
k -n boardy rollout status deployment/api --timeout=300s
k -n boardy rollout status deployment/nginx --timeout=300s

for attempt in $(seq 1 120); do
  if curl -fsS --max-time 2 "$BASE/health" >/dev/null \
    && curl -fsS --max-time 5 "$BASE/" >/dev/null \
    && curl -fsS --max-time 5 "$BASE/api/ads/1/comments" >/dev/null; then
    break
  fi
  if [ "$attempt" = 120 ]; then
    echo 'Boardy did not become ready' >&2
    exit 1
  fi
  sleep 2
done

END=$(date +%s)
{
  echo "context=$CONTEXT"
  echo "base=$BASE"
  echo "clean_start_seconds=$((END-START))"
  k version
  k get nodes -o wide
  k -n boardy get pods -o wide
  k -n boardy get svc,pvc
  curl -fsS "$BASE/release.txt"
} | tee "$ROOT/lab/lab9/evidence/clean-start.txt"
