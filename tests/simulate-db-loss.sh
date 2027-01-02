#!/usr/bin/env bash
set -euo pipefail

# Failure Scenario 2: Database Connectivity Loss via NetworkPolicy block
# Blocks TCP/5432 egress/ingress to PostgreSQL, generates API traffic, captures
# Prometheus alerts + Loki error logs + TTD, and restores cleanly.
# Usage:
#   ./tests/simulate-db-loss.sh                # Runs & auto-restores
#   ./tests/simulate-db-loss.sh --hold         # Leaves fault active for live demo
#   ./tests/simulate-db-loss.sh --restore      # Removes fault policy

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

APP_NS="taskpulse"
MON_NS="monitoring"
DENY_POLICY="deny-all-to-postgres-drill"
EVIDENCE_DIR="${EVIDENCE_DIR:-${ROOT_DIR}/evidence/db-loss}"
mkdir -p "${EVIDENCE_DIR}"

MODE="${1:-auto}"

restore() {
  echo "[RESTORE] Deleting drill NetworkPolicy ${DENY_POLICY} and restoring Postgres access..."
  kubectl -n "${APP_NS}" delete networkpolicy "${DENY_POLICY}" --ignore-not-found
  kubectl -n "${APP_NS}" scale statefulset taskpulse-postgres --replicas=1 2>/dev/null || true
  kubectl -n "${APP_NS}" rollout status statefulset/taskpulse-postgres --timeout=120s 2>/dev/null || true
  sleep 6
  kubectl -n "${APP_NS}" get pods -l app=taskpulse-api -o wide
  echo "[RESTORE] Recovered at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
}

if [ "${MODE}" = "--restore" ]; then
  restore
  exit 0
fi

# Note: k3s Flannel/kube-router enforces NetworkPolicies; scaling Postgres to 0
# also guarantees deterministic failure on every CNI. Use --mode scale or default scale+policy.
kubectl -n "${MON_NS}" port-forward svc/monitoring-prometheus 19091:9090 >/tmp/pf-prom-db.log 2>&1 &
PF_PROM=$!
kubectl -n "${MON_NS}" port-forward svc/loki 13101:3100 >/tmp/pf-loki-db.log 2>&1 &
PF_LOKI=$!
kubectl -n "${APP_NS}" port-forward svc/taskpulse-api 18000:8000 >/tmp/pf-api-db.log 2>&1 &
PF_API=$!
trap 'kill ${PF_PROM} ${PF_LOKI} ${PF_API} 2>/dev/null || true' EXIT
sleep 3

START_EPOCH=$(date +%s)
START_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "=== [DB Connectivity Loss] Injection started at ${START_ISO} ==="

# Apply restrictive deny-all ingress NetworkPolicy AND scale Postgres to 0 for deterministic failure
kubectl -n "${APP_NS}" apply -f - <<'EOF'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all-to-postgres-drill
spec:
  podSelector:
    matchLabels:
      app: postgres
  policyTypes:
    - Ingress
  ingress: []
EOF

kubectl -n "${APP_NS}" scale statefulset taskpulse-postgres --replicas=0

echo "Generating API traffic to trigger readiness/5xx errors and taskpulse_db_up=0..."
for i in $(seq 1 12); do
  CODE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:18000/api/tasks || echo "000")
  RCODE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:18000/readyz || echo "000")
  echo "  req ${i}: /api/tasks -> HTTP ${CODE}, /readyz -> HTTP ${RCODE}"
  sleep 2
done

# Record one live pod status showing NotReady
kubectl -n "${APP_NS}" get pods -o wide | tee "${EVIDENCE_DIR}/pods.txt"

echo "Polling Prometheus for TaskPulseDatabaseUnreachable alert (up to 180s)..."
ALERT_ISO=""
ALERT_STATE="not_detected"
for i in $(seq 1 36); do
  # Keep hitting /readyz lightly so taskpulse_db_up stays 0 on API pods
  curl -sf http://127.0.0.1:18000/readyz >/dev/null 2>&1 || true
  ALERTS_JSON=$(curl -sf http://127.0.0.1:19091/api/v1/alerts || echo '{"data":{"alerts":[]}}')
  MATCH=$(echo "${ALERTS_JSON}" | jq -r '[.data.alerts[] | select(.labels.alertname=="TaskPulseDatabaseUnreachable")] | if length>0 then .[0].state else "" end')
  if [ "${MATCH}" = "firing" ]; then
    ALERT_EPOCH=$(date +%s)
    ALERT_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    ALERT_STATE="firing"
    echo "${ALERTS_JSON}" | jq '[.data.alerts[] | select(.labels.service=="taskpulse-api" or .labels.service=="taskpulse")]' > "${EVIDENCE_DIR}/prometheus-alerts.json"
    echo "TaskPulseDatabaseUnreachable FIRING at ${ALERT_ISO} — TTD: $((ALERT_EPOCH - START_EPOCH))s"
    break
  fi
  if [ -n "${MATCH}" ]; then
    echo "  [${i}] TaskPulseDatabaseUnreachable state=${MATCH}"
  fi
  sleep 5
done

if [ "${ALERT_STATE}" != "firing" ]; then
  curl -sf http://127.0.0.1:19091/api/v1/alerts | jq '.data.alerts' > "${EVIDENCE_DIR}/prometheus-alerts.json" || true
fi

# Capture Loki ERROR logs
START_NS=$((START_EPOCH * 1000000000))
END_NS=$(( $(date +%s) * 1000000000 ))
curl -sfG "http://127.0.0.1:13101/loki/api/v1/query_range" \
  --data-urlencode 'query={namespace="taskpulse",service="taskpulse-api",level="ERROR"}' \
  --data-urlencode "start=${START_NS}" \
  --data-urlencode "end=${END_NS}" \
  --data-urlencode 'limit=50' \
  | jq '.' > "${EVIDENCE_DIR}/loki-error-logs.json" || true

# Backup API log tail
kubectl -n "${APP_NS}" logs -l app=taskpulse-api --tail=30 > "${EVIDENCE_DIR}/api-logs.txt" 2>&1 || true

TTD_JSON="null"
if [ -n "${ALERT_EPOCH:-}" ]; then
  TTD_JSON="$((ALERT_EPOCH - START_EPOCH))"
fi

cat > "${EVIDENCE_DIR}/summary.json" <<EOF
{
  "scenario": "database-connectivity-loss",
  "injected_at": "${START_ISO}",
  "alert_name": "TaskPulseDatabaseUnreachable",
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
