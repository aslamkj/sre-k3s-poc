#!/usr/bin/env bash
set -euo pipefail

# Failure Scenario 4: Excess Logging / Log Flood for Loki validation
# Emits 5,000 structured JSON log lines, verifies Promtail->Loki ingestion and
# ingestion rate metrics, saves output under evidence/log-flood/, and cleans up.
# Usage:
#   ./tests/simulate-log-flood.sh --auto-restore
#   ./tests/simulate-log-flood.sh --hold
#   ./tests/simulate-log-flood.sh --restore

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

APP_NS="taskpulse"
MON_NS="monitoring"
POD_NAME="log-flood-drill"
EVIDENCE_DIR="${EVIDENCE_DIR:-${ROOT_DIR}/evidence/log-flood}"
mkdir -p "${EVIDENCE_DIR}"

MODE="${1:-auto}"

restore() {
  echo "[RESTORE] Deleting log flood pod ${POD_NAME}..."
  kubectl -n "${APP_NS}" delete pod "${POD_NAME}" --ignore-not-found
  echo "[RESTORE] Cleaned up at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
}

if [ "${MODE}" = "--restore" ]; then
  restore
  exit 0
fi

kubectl -n "${APP_NS}" delete pod "${POD_NAME}" --ignore-not-found >/dev/null 2>&1 || true

kubectl -n "${MON_NS}" port-forward svc/loki 13103:3100 >/tmp/pf-loki-lf.log 2>&1 &
PF_LOKI=$!
kubectl -n "${MON_NS}" port-forward svc/monitoring-prometheus 19093:9090 >/tmp/pf-prom-lf.log 2>&1 &
PF_PROM=$!
trap 'kill ${PF_LOKI} ${PF_PROM} 2>/dev/null || true' EXIT
sleep 3

START_EPOCH=$(date +%s)
START_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "=== [Log Flood] Launching burst logger pod (5,000 JSON lines) at ${START_ISO} ==="

kubectl -n "${APP_NS}" run "${POD_NAME}" --restart=Never --image=busybox:1.36 \
  --labels="app=log-flood-drill,service=log-flood-drill" -- \
  sh -c 'i=0; while [ $i -lt 5000 ]; do echo "{\"level\":\"WARN\",\"service\":\"log-flood-drill\",\"message\":\"synthetic log burst line $i\"}"; i=$((i+1)); done; sleep 10'

sleep 20
kubectl -n "${APP_NS}" get pod "${POD_NAME}" -o wide | tee "${EVIDENCE_DIR}/pod.txt" || true

START_NS=$((START_EPOCH * 1000000000))
END_NS=$(( $(date +%s) * 1000000000 ))

echo "Querying Loki for ingested burst logs..."
curl -sfG "http://127.0.0.1:13103/loki/api/v1/query_range" \
  --data-urlencode 'query={namespace="taskpulse",app="log-flood-drill"}' \
  --data-urlencode "start=${START_NS}" \
  --data-urlencode "end=${END_NS}" \
  --data-urlencode 'limit=25' \
  | jq '.' > "${EVIDENCE_DIR}/loki-sample.json" || true

INGESTED_COUNT=$(curl -sfG "http://127.0.0.1:13103/loki/api/v1/query" \
  --data-urlencode 'query=sum(count_over_time({namespace="taskpulse",app="log-flood-drill"}[5m]))' \
  | jq -r '.data.result[0].value[1] // "0"' || echo "0")

LOKI_RATE=$(curl -sfG "http://127.0.0.1:19093/api/v1/query" \
  --data-urlencode 'query=sum(rate(loki_distributor_lines_received_total[2m]))' \
  | jq -r '.data.result[0].value[1] // "0"' || echo "0")

cat > "${EVIDENCE_DIR}/summary.json" <<EOF
{
  "scenario": "log-flood",
  "injected_at": "${START_ISO}",
  "emitted_lines": 5000,
  "loki_ingested_lines_5m": ${INGESTED_COUNT},
  "loki_ingestion_rate_lps": ${LOKI_RATE}
}
EOF

echo "Evidence saved under ${EVIDENCE_DIR}"
cat "${EVIDENCE_DIR}/summary.json"

if [ "${MODE}" != "--hold" ]; then
  restore
fi
