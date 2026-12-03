#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
KUBECTL=${KUBECTL:-kubectl}
CONTEXT=${CONTEXT:-k3d-boardy-lab9}
START=$(date +%s)
mkdir -p "$ROOT/lab/lab9/evidence"

bash "$ROOT/lab/lab9/create-cluster.sh"
CLUSTER_READY=$(date +%s)
"$KUBECTL" --context "$CONTEXT" apply -f "$ROOT/lab/lab9/k8s/00-config.yaml"
if ! "$KUBECTL" --context "$CONTEXT" -n boardy get secret boardy-comment-jwt >/dev/null 2>&1; then
  if [ ! -r "$ROOT/infra/keys/comments-private.pem" ] || [ ! -r "$ROOT/infra/keys/comments-public.pem" ]; then
    echo 'Нет Secret и PEM-файлов ДЗ 8. Скопируйте существующие ключи или создайте новую пару по инструкции только для новой установки.' >&2
    exit 1
  fi
  "$KUBECTL" --context "$CONTEXT" -n boardy create secret generic boardy-comment-jwt \
    --from-file=comments-private.pem="$ROOT/infra/keys/comments-private.pem" \
    --from-file=comments-public.pem="$ROOT/infra/keys/comments-public.pem" \
    --dry-run=client -o yaml | "$KUBECTL" --context "$CONTEXT" apply -f -
fi
bash "$ROOT/lab/lab9/build.sh"
IMAGES_READY=$(date +%s)
bash "$ROOT/lab/lab9/deploy.sh"
APP_READY=$(date +%s)
node "$ROOT/lab/lab9/e2e.mjs" "$ROOT/lab/lab9/evidence/e2e-initial.json"
E2E_DONE=$(date +%s)
{
  echo "cluster_seconds=$((CLUSTER_READY-START))"
  echo "build_import_seconds=$((IMAGES_READY-CLUSTER_READY))"
  echo "application_deploy_seconds=$((APP_READY-IMAGES_READY))"
  echo "e2e_seconds=$((E2E_DONE-APP_READY))"
  echo "total_seconds=$((E2E_DONE-START))"
  echo "docker_build_cache=allowed"
} | tee "$ROOT/lab/lab9/evidence/bootstrap-timing.txt"
