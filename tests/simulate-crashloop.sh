#!/usr/bin/env bash
set -euo pipefail

# Failure Scenario 1: Pod CrashLoopBackOff via corrupted startup DATABASE_URL
# Captures timestamps, TTD (time-to-detection), Prometheus alert JSON, and Loki logs.
# Usage:
#   ./tests/simulate-crashloop.sh            # Run simulation, capture evidence, leave broken OR pass --auto-restore
#   ./tests/simulate-crashloop.sh --auto-restore
#   ./tests/simulate-crashloop.sh --restore

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

APP_NS="taskpulse"
MON_NS="monitoring"
CM_NAME="taskpulse-api-config"
DEPLOY_NAME="taskpulse-api"
EVIDENCE_DIR="${EVIDENCE_DIR:-${ROOT_DIR}/evidence/crashloop}"
mkdir -p "${EVIDENCE_DIR}"

MODE="${1:-auto}" # auto | hold | --restore | --auto-restore

restore() {
  echo "[RESTORE] Removing corrupted DATABASE_URL from ConfigMap ${CM_NAME}..."
  kubectl -n "${APP_NS}" patch configmap "${CM_NAME}" \
    --type merge -p '{"data":{"DATABASE_URL":null}}'
  kubectl -n "${APP_NS}" rollout restart deployment/"${DEPLOY_NAME}"
  kubectl -n "${APP_NS}" rollout status deployment/"${DEPLOY_NAME}" --timeout=180s
  echo "[RESTORE] Recovered at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
}

if [ "${MODE}" = "--restore" ]; then
  restore
  exit 0
fi

# Start port-forwards for Prometheus and Loki queries
kubectl -n "${MON_NS}" port-forward svc/monitoring-prometheus 19090:9090 >/tmp/pf-prom-cl.log 2>&1 &
PF_PROM=$!
kubectl -n "${MON_NS}" port-forward svc/loki 13100:3100 >/tmp/pf-loki-cl.log 2>&1 &
PF_LOKI=$!
trap 'kill ${PF_PROM} ${PF_LOKI} 2>/dev/null || true' EXIT
sleep 3

START_EPOCH=$(date +%s)
START_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "=== [CrashLoopBackOff] Injection started at ${START_ISO} ==="

kubectl -n "${APP_NS}" patch configmap "${CM_NAME}" \
  --type merge -p '{"data":{"DATABASE_URL":"corrupt-scheme://invalid-startup-config"}}'
kubectl -n "${APP_NS}" rollout restart deployment/"${DEPLOY_NAME}"

echo "Waiting for CrashLoopBackOff state (up to 180s)..."
CRASH_ISO=""
for i in $(seq 1 36); do
  if kubectl -n "${APP_NS}" get pods -l app=taskpulse-api -o jsonpath='{range .items[*]}{.status.containerStatuses[*].state.waiting.reason}{"\n"}{end}' | grep -q "CrashLoopBackOff"; then
    CRASH_EPOCH=$(date +%s)
    CRASH_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    echo "CrashLoopBackOff observed at ${CRASH_ISO} (elapsed $((CRASH_EPOCH - START_EPOCH))s)"
    break
  fi
  sleep 5
done

kubectl -n "${APP_NS}" get pods -l app=taskpulse-api -o wide | tee "${EVIDENCE_DIR}/pods.txt"
kubectl -n "${APP_NS}" describe pod -l app=taskpulse-api | tail -n 60 > "${EVIDENCE_DIR}/describe-tail.txt" || true

echo "Polling Prometheus for PodCrashLooping alert (up to 240s)..."
ALERT_ISO=""
ALERT_STATE="not_detected"
for i in $(seq 1 48); do
  ALERTS_JSON=$(curl -sf http://127.0.0.1:19090/api/v1/alerts || echo '{"data":{"alerts":[]}}')
  MATCH=$(echo "${ALERTS_JSON}" | jq -r '[.data.alerts[] | select(.labels.alertname=="PodCrashLooping")] | if length>0 then .[0].state else "" end')
  if [ "${MATCH}" = "firing" ]; then
    ALERT_EPOCH=$(date +%s)
    ALERT_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    ALERT_STATE="firing"
    echo "${ALERTS_JSON}" | jq '[.data.alerts[] | select(.labels.service=="taskpulse" or .labels.alertname=="PodCrashLooping")]' > "${EVIDENCE_DIR}/prometheus-alerts.json"
    echo "PodCrashLooping FIRING at ${ALERT_ISO} — TTD: $((ALERT_EPOCH - START_EPOCH))s"
    break
  fi
  if [ -n "${MATCH}" ]; then
    echo "  [${i}] PodCrashLooping state=${MATCH}"
  fi
  sleep 5
done

if [ "${ALERT_STATE}" != "firing" ]; then
  curl -sf http://127.0.0.1:19090/api/v1/alerts | jq '.data.alerts' > "${EVIDENCE_DIR}/prometheus-alerts.json" || true
fi

# Capture Loki logs for the incident window
START_NS=$((START_EPOCH * 1000000000))
END_NS=$(( $(date +%s) * 1000000000 ))
curl -sfG "http://127.0.0.1:13100/loki/api/v1/query_range" \
  --data-urlencode 'query={namespace="taskpulse",service="taskpulse-api"}' \
  --data-urlencode "start=${START_NS}" \
  --data-urlencode "end=${END_NS}" \
  --data-urlencode 'limit=50' \
  | jq '.' > "${EVIDENCE_DIR}/loki-logs.json" || true

# Also save direct pod previous logs as backup evidence
kubectl -n "${APP_NS}" logs -l app=taskpulse-api --previous --tail=30 > "${EVIDENCE_DIR}/pod-previous.log" 2>&1 || true

# Record summary JSON
TTD_JSON="null"
if [ -n "${ALERT_EPOCH:-}" ]; then
  TTD_JSON="$((ALERT_EPOCH - START_EPOCH))"
fi

cat > "${EVIDENCE_DIR}/summary.json" <<EOF
{
  "scenario": "crashloopbackoff",
  "injected_at": "${START_ISO}",
  "crashloop_observed_at": "${CRASH_ISO}",
  "alert_name": "PodCrashLooping",
  "alert_state": "${ALERT_STATE}",
  "alert_fired_at": "${ALERT_ISO}",
  "ttd_seconds": ${TTD_JSON}
}
EOF

echo "Evidence saved under ${EVIDENCE_DIR}"
cat "${EVIDENCE_DIR}/summary.json"

if [ "${MODE}" = "--auto-restore" ] || [ "${MODE}" = "auto" ]; then
  restore
fi
