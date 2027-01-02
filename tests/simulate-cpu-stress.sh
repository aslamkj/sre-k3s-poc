#!/usr/bin/env bash
set -euo pipefail

# Failure Scenario 3: High CPU Exhaustion via bounded Kubernetes Job
# Pushes CPU utilization past 80% of container limit in namespace 'taskpulse'
# to trigger PodHighCPUUsage alert, captures evidence, and restores cleanly.
# Usage:
#   ./tests/simulate-cpu-stress.sh --auto-restore
#   ./tests/simulate-cpu-stress.sh --hold
#   ./tests/simulate-cpu-stress.sh --restore

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

APP_NS="taskpulse"
MON_NS="monitoring"
JOB_NAME="cpu-stress-drill"
EVIDENCE_DIR="${EVIDENCE_DIR:-${ROOT_DIR}/evidence/cpu-stress}"
mkdir -p "${EVIDENCE_DIR}"

MODE="${1:-auto}"

restore() {
  echo "[RESTORE] Deleting CPU stress job ${JOB_NAME}..."
  kubectl -n "${APP_NS}" delete job "${JOB_NAME}" --ignore-not-found
  echo "[RESTORE] Cleaned up at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
}

if [ "${MODE}" = "--restore" ]; then
  restore
  exit 0
fi

kubectl -n "${APP_NS}" delete job "${JOB_NAME}" --ignore-not-found >/dev/null 2>&1 || true

kubectl -n "${MON_NS}" port-forward svc/monitoring-prometheus 19092:9090 >/tmp/pf-prom-cpu.log 2>&1 &
PF_PROM=$!
trap 'kill ${PF_PROM} 2>/dev/null || true' EXIT
sleep 3

START_EPOCH=$(date +%s)
START_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "=== [CPU Stress] Launching bounded CPU burn Job at ${START_ISO} (180s) ==="

kubectl -n "${APP_NS}" apply -f - <<'EOF'
apiVersion: batch/v1
kind: Job
metadata:
  name: cpu-stress-drill
  labels:
    app: cpu-stress-drill
spec:
  ttlSecondsAfterFinished: 60
  backoffLimit: 0
  template:
    metadata:
      labels:
        app: cpu-stress-drill
    spec:
      restartPolicy: Never
      containers:
        - name: stress
          image: busybox:1.36
          command:
            - sh
            - -c
            - |
              echo "Starting CPU stress for 180s..."
              end=$(( $(date +%s) + 180 ))
              while [ "$(date +%s)" -lt "$end" ]; do :; done
              echo "CPU stress finished."
          resources:
            requests:
              cpu: 100m
              memory: 16Mi
            limits:
              cpu: 200m
              memory: 32Mi
EOF

kubectl -n "${APP_NS}" wait --for=condition=Ready pod -l app=cpu-stress-drill --timeout=60s || true
kubectl -n "${APP_NS}" get pods -l app=cpu-stress-drill -o wide | tee "${EVIDENCE_DIR}/pods.txt"

echo "Polling Prometheus for PodHighCPUUsage alert (up to 180s)..."
ALERT_ISO=""
ALERT_STATE="not_detected"
ALERT_EPOCH=""
for i in $(seq 1 36); do
  ALERTS_JSON=$(curl -sf http://127.0.0.1:19092/api/v1/alerts || echo '{"data":{"alerts":[]}}')
  MATCH=$(echo "${ALERTS_JSON}" | jq -r '[.data.alerts[] | select(.labels.alertname=="PodHighCPUUsage")] | if length>0 then .[0].state else "" end')
  if [ "${MATCH}" = "firing" ]; then
    ALERT_EPOCH=$(date +%s)
    ALERT_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    ALERT_STATE="firing"
    echo "${ALERTS_JSON}" | jq '[.data.alerts[] | select(.labels.alertname=="PodHighCPUUsage" or .labels.service=="taskpulse")]' > "${EVIDENCE_DIR}/prometheus-alerts.json"
    echo "PodHighCPUUsage FIRING at ${ALERT_ISO} — TTD: $((ALERT_EPOCH - START_EPOCH))s"
    break
  fi
  if [ -n "${MATCH}" ]; then
    echo "  [${i}] PodHighCPUUsage state=${MATCH}"
  fi
  sleep 5
done

if [ "${ALERT_STATE}" != "firing" ]; then
  curl -sf http://127.0.0.1:19092/api/v1/alerts | jq '.data.alerts' > "${EVIDENCE_DIR}/prometheus-alerts.json" || true
fi

# Capture CPU utilization metric snapshot
curl -sfG "http://127.0.0.1:19092/api/v1/query" \
  --data-urlencode 'query=(sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="taskpulse",pod=~"cpu-stress-drill.*"}[2m])) / sum by (pod) (kube_pod_container_resource_limits{namespace="taskpulse",pod=~"cpu-stress-drill.*",resource="cpu"})) * 100' \
  | jq '.' > "${EVIDENCE_DIR}/cpu-metric.json" || true

kubectl -n "${APP_NS}" top pod -l app=cpu-stress-drill > "${EVIDENCE_DIR}/top-pod.txt" 2>&1 || true

TTD_JSON="null"
if [ -n "${ALERT_EPOCH}" ]; then
  TTD_JSON="$((ALERT_EPOCH - START_EPOCH))"
fi

cat > "${EVIDENCE_DIR}/summary.json" <<EOF
{
  "scenario": "cpu-stress-exhaustion",
  "injected_at": "${START_ISO}",
  "alert_name": "PodHighCPUUsage",
  "alert_state": "${ALERT_STATE}",
  "alert_fired_at": "${ALERT_ISO}",
  "ttd_seconds": ${TTD_JSON}
}
EOF

echo "Evidence saved under ${EVIDENCE_DIR}"
cat "${EVIDENCE_DIR}/summary.json"

if [ "${MODE}" != "--hold" ]; then
  restore
fi
