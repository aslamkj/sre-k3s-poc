#!/usr/bin/env bash
set -euo pipefail

# Failure Scenario 4 (Bonus): Excess Logging / Log Flood for Loki validation
# Emits structured JSON log bursts to validate Promtail ingestion and Loki rate alert.

export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"
APP_NS="taskpulse"
POD_NAME="log-flood-drill"

if [ "${1:-}" = "--restore" ]; then
  kubectl -n "${APP_NS}" delete pod "${POD_NAME}" --ignore-not-found
  exit 0
fi

kubectl -n "${APP_NS}" delete pod "${POD_NAME}" --ignore-not-found >/dev/null 2>&1 || true

echo "=== [Log Flood] Launching short burst logger pod (5,000 lines) ==="
kubectl -n "${APP_NS}" run "${POD_NAME}" --restart=Never --image=busybox:1.36 \
  --labels="app=log-flood-drill,service=log-flood-drill" -- \
  sh -c 'i=0; while [ $i -lt 5000 ]; do echo "{\"level\":\"WARN\",\"service\":\"log-flood-drill\",\"message\":\"synthetic log burst line $i\"}"; i=$((i+1)); done; sleep 10'

echo "Pod started. Query Loki with: {namespace=\"taskpulse\",app=\"log-flood-drill\"}"
echo "Clean up with: ./tests/simulate-log-flood.sh --restore"
