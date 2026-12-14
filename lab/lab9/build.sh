#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
K3D=${K3D:-k3d}
KUBECTL=${KUBECTL:-kubectl}
CLUSTER=${CLUSTER:-boardy-lab9}

cd "$ROOT"
docker pull mysql:8.0
docker pull redis:7-alpine
docker pull rancher/mirrored-metrics-server:v0.8.1
docker pull --platform linux/amd64 coredns/coredns:1.14.3
printf 'FROM coredns/coredns:1.14.3\n' | docker build --platform linux/amd64 --provenance=false \
  --tag rancher/mirrored-coredns-coredns:1.14.3 -
docker pull rancher/local-path-provisioner:v0.0.36
docker pull rancher/klipper-lb:v0.4.17
docker pull rabbitmq:4-management
for release in v1 v2; do
  docker build -f services/php/Dockerfile.k8s --build-arg "RELEASE=$release" -t "boardy-php:$release" services/php
  docker build -f services/api/Dockerfile -t "boardy-api:$release" services/api
  docker build -f infra/nginx/Dockerfile.k8s --build-arg "APP_IMAGE=boardy-php:$release" -t "boardy-nginx:$release" infra/nginx
done
ARCHIVE=$(mktemp)
trap 'rm -f "$ARCHIVE"' EXIT
docker image save --platform linux/amd64 --output "$ARCHIVE" \
  boardy-php:v1 boardy-php:v2 \
  boardy-api:v1 boardy-api:v2 \
  boardy-nginx:v1 boardy-nginx:v2 \
  mysql:8.0 redis:7-alpine \
  rancher/mirrored-metrics-server:v0.8.1 \
  rancher/mirrored-coredns-coredns:1.14.3 \
  rancher/local-path-provisioner:v0.0.36 \
  rancher/klipper-lb:v0.4.17 \
  rabbitmq:4-management
"$K3D" image import --cluster "$CLUSTER" --mode direct "$ARCHIVE"
for selector in 'k8s-app=kube-dns' 'k8s-app=metrics-server' 'app=local-path-provisioner'; do
  "$KUBECTL" --context "k3d-$CLUSTER" -n kube-system delete pod -l "$selector" --wait=false
done
