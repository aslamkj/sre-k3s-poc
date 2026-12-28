#!/usr/bin/env bash
set -euo pipefail

# Quick live verification for Prometheus targets, custom rules, Loki logs, and Grafana health.
export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

kubectl -n monitoring port-forward svc/monitoring-prometheus 19090:9090 >/tmp/pf-v-prom.log 2>&1 &
PF_P=$!
kubectl -n monitoring port-forward svc/loki 13100:3100 >/tmp/pf-v-loki.log 2>&1 &
PF_L=$!
kubectl -n monitoring port-forward svc/monitoring-grafana 13000:80 >/tmp/pf-v-graf.log 2>&1 &
PF_G=$!
trap 'kill ${PF_P} ${PF_L} ${PF_G} 2>/dev/null || true' EXIT
sleep 4

echo "=== PROMETHEUS TARGETS (taskpulse / promtail) ==="
curl -sf http://127.0.0.1:19090/api/v1/targets \
  | jq -r '.data.activeTargets[] | select(.labels.namespace=="taskpulse" or (.scrapePool | test("taskpulse|promtail"))) | "\(.scrapePool) | \(.labels.pod // .labels.instance) | health=\(.health)"'

echo "=== PROMETHEUS CUSTOM RULES ==="
curl -sf http://127.0.0.1:19090/api/v1/rules \
  | jq -r '.data.groups[] | select(.name | startswith("taskpulse.")) | "GROUP: \(.name) (\(.rules|length) rules)"'

echo "=== TASKPULSE_DB_UP ==="
curl -sfG http://127.0.0.1:19090/api/v1/query --data-urlencode 'query=taskpulse_db_up' \
  | jq -c '.data.result[] | {pod:.metric.pod, val:.value[1]}'

echo "=== LOKI TASKPULSE LOG STREAMS ==="
curl -sfG http://127.0.0.1:13100/loki/api/v1/query_range \
  --data-urlencode 'query={namespace="taskpulse"}' \
  --data-urlencode 'limit=5' \
  | jq -r '.data.result[] | "\(.stream.service // .stream.app // "unknown") | level=\(.stream.level // "-") | lines=\(.values|length) | \(.values[0][1][0:110])"'

echo "=== GRAFANA HEALTH ==="
curl -sf http://127.0.0.1:13000/api/health
echo ""

echo "=== PROVISIONED DASHBOARD CONFIGMAPS ==="
kubectl -n monitoring get cm -l grafana_dashboard=1 --no-headers | grep taskpulse
