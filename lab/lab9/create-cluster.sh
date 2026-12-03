#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
K3D=${K3D:-k3d}
CLUSTER=${CLUSTER:-boardy-lab9}

if ! "$K3D" cluster get "$CLUSTER" >/dev/null 2>&1; then
  "$K3D" cluster create "$CLUSTER" \
    --servers 1 \
    --agents 1 \
    --image rancher/k3s:v1.35.5-k3s1 \
    --k3s-arg "--disable=traefik@server:0" \
    --port "18090:80@loadbalancer" \
    --wait
fi
