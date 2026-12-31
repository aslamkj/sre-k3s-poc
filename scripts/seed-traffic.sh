#!/usr/bin/env bash
set -euo pipefail

# Seeds realistic TaskPulse tasks & generates API/frontend HTTP traffic so
# Prometheus metrics, recording rules, Grafana panels, Loki logs, and
# PostgreSQL tables all have live data.

export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

kubectl -n taskpulse port-forward svc/taskpulse-frontend 18082:8080 >/tmp/pf-seed-fe.log 2>&1 &
PF_FE=$!
kubectl -n taskpulse port-forward svc/taskpulse-api 18002:8000 >/tmp/pf-seed-api.log 2>&1 &
PF_API=$!
trap 'kill ${PF_FE} ${PF_API} 2>/dev/null || true' EXIT
sleep 3

BASE_FE="http://127.0.0.1:18082"
BASE_API="http://127.0.0.1:18002"

echo "=== [1/3] Seeding sample SRE tasks ==="
declare -a TITLES=(
  "Review Prometheus recording rules latency accuracy|high|observability"
  "Rotate staging PostgreSQL Secret via External Secrets|high|security"
  "Verify Loki 72h compaction and retention policy|medium|logging"
  "Benchmark API p95 latency under concurrent load|medium|sre-team"
  "Document Helm rollback drill in team wiki|low|platform"
  "Audit Traefik Ingress TLS configuration plan|high|security"
)

CREATED_IDS=()
for entry in "${TITLES[@]}"; do
  IFS='|' read -r title priority owner <<< "${entry}"
  BODY=$(jq -nc --arg t "$title" --arg p "$priority" --arg o "$owner" '{title:$t,priority:$p,owner:$o}')
  ID=$(curl -sf -X POST -H "Content-Type: application/json" -d "$BODY" "${BASE_FE}/api/tasks" | jq -r '.id')
  CREATED_IDS+=("$ID")
  echo "  Created task #${ID}: ${title} (${priority})"
done

# Mark two newly created tasks done for realistic status breakdown
curl -sf -X PATCH -H "Content-Type: application/json" -d '{"status":"done"}' "${BASE_FE}/api/tasks/${CREATED_IDS[2]}" >/dev/null
curl -sf -X PATCH -H "Content-Type: application/json" -d '{"status":"done"}' "${BASE_FE}/api/tasks/${CREATED_IDS[4]}" >/dev/null

echo "=== [2/3] Generating 40 read/health requests across frontend & API ==="
for i in $(seq 1 20); do
  curl -sf "${BASE_FE}/api/tasks" >/dev/null
  curl -sf "${BASE_FE}/api/stats" >/dev/null
  curl -sf "${BASE_FE}/api/info" >/dev/null
  curl -sf "${BASE_API}/readyz" >/dev/null
  curl -sf "${BASE_FE}/healthz" >/dev/null
done

# Trigger one intentional 404 for status-code breakdown visibility
curl -s -o /dev/null -X PATCH -H "Content-Type: application/json" -d '{"status":"done"}' -w "Intentional 404 check -> HTTP %{http_code}\n" "${BASE_FE}/api/tasks/999999" || true

echo "=== [3/3] Summary ==="
curl -sf "${BASE_FE}/api/stats" | jq .
echo "Total tasks currently in Postgres: $(curl -sf "${BASE_FE}/api/tasks" | jq '.count')"
