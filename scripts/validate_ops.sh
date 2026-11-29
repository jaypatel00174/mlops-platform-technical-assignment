#!/usr/bin/env bash
# Validate the deployment and operations files without needing a cluster:
#   - the Kubernetes manifests build with Kustomize and every object passes strict schema checks
#   - the Prometheus alert rules are valid and their unit tests pass
# Needs only Docker. Used by `make ops-validate` and CI.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
kubernetes_version="${KUBERNETES_VERSION:-1.31.0}"
built="$(mktemp)"
trap 'rm -f "$built"' EXIT

echo "== Kubernetes manifests (Kustomize build, kubeconform $kubernetes_version)"
docker run --rm --platform linux/amd64 -v "$root/deploy:/deploy:ro" \
  registry.k8s.io/kustomize/kustomize:v5.6.0 build /deploy/kubernetes/base > "$built"
docker run --rm -v "$built:/manifests.yaml:ro" ghcr.io/yannh/kubeconform:latest \
  -strict -summary -kubernetes-version "$kubernetes_version" /manifests.yaml

echo "== Prometheus alert rules (promtool)"
docker run --rm --entrypoint promtool -v "$root/ops/prometheus:/rules:ro" prom/prometheus:latest \
  check rules /rules/alerts.yml
docker run --rm --entrypoint promtool -v "$root/ops/prometheus:/rules:ro" prom/prometheus:latest \
  test rules /rules/alerts_test.yml

echo "deploy and ops files are valid"
