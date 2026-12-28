#!/usr/bin/env bash
set -euo pipefail

# Deploy the full TaskPulse PoC stack onto k3s:
#   1. kube-prometheus-stack (Prometheus + Alertmanager + Grafana)
#   2. Loki + Promtail
#   3. TaskPulse PrometheusRule + recording rules + Grafana dashboards
#   4. TaskPulse microservice Helm chart (optionally importing local images)

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

MODE="${1:-registry}" # "registry" or "local"
APP_NS="taskpulse"
MON_NS="monitoring"

POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-$(openssl rand -hex 16)}"
GRAFANA_ADMIN_PASSWORD="${GRAFANA_ADMIN_PASSWORD:-$(openssl rand -hex 12)}"

echo "=== Adding Helm repositories ==="
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null
helm repo add grafana https://grafana.github.io/helm-charts >/dev/null
helm repo update >/dev/null

echo "=== [1/4] Installing kube-prometheus-stack in '${MON_NS}' ==="
helm upgrade --install monitoring prometheus-community/kube-prometheus-stack \
  --namespace "${MON_NS}" \
  --create-namespace \
  -f "${ROOT_DIR}/observability/prometheus/values.yaml" \
  --set-string grafana.adminPassword="${GRAFANA_ADMIN_PASSWORD}" \
  --wait --timeout 8m

echo "=== [2/4] Installing Loki & Promtail in '${MON_NS}' ==="
helm upgrade --install loki grafana/loki \
  --namespace "${MON_NS}" \
  -f "${ROOT_DIR}/observability/loki/loki-values.yaml" \
  --wait --timeout 6m

helm upgrade --install promtail grafana/promtail \
  --namespace "${MON_NS}" \
  -f "${ROOT_DIR}/observability/loki/promtail-values.yaml" \
  --wait --timeout 5m

echo "=== [3/4] Applying Prometheus rules & Grafana dashboard ConfigMaps ==="
kubectl apply -n "${MON_NS}" -f "${ROOT_DIR}/observability/prometheus/alerts.yaml"
kubectl apply -n "${MON_NS}" -f "${ROOT_DIR}/observability/prometheus/recording-rules.yaml"

kubectl create configmap taskpulse-dashboard-service \
  -n "${MON_NS}" \
  --from-file=service-health.json="${ROOT_DIR}/observability/grafana/dashboards/service-health.json" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl label configmap taskpulse-dashboard-service -n "${MON_NS}" grafana_dashboard=1 --overwrite

kubectl create configmap taskpulse-dashboard-cluster \
  -n "${MON_NS}" \
  --from-file=cluster-metrics.json="${ROOT_DIR}/observability/grafana/dashboards/cluster-metrics.json" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl label configmap taskpulse-dashboard-cluster -n "${MON_NS}" grafana_dashboard=1 --overwrite

echo "=== [4/4] Deploying TaskPulse Helm chart in '${APP_NS}' ==="
HELM_EXTRA=()
if [ "${MODE}" = "local" ]; then
  HELM_EXTRA+=(
    --set api.image.repository="taskpulse-api"
    --set api.image.tag="local"
    --set api.image.pullPolicy="Never"
    --set frontend.image.repository="taskpulse-frontend"
    --set frontend.image.tag="local"
    --set frontend.image.pullPolicy="Never"
  )
fi

helm upgrade --install taskpulse "${ROOT_DIR}/charts/taskpulse" \
  --namespace "${APP_NS}" \
  --create-namespace \
  --set-string postgres.auth.password="${POSTGRES_PASSWORD}" \
  "${HELM_EXTRA[@]}" \
  --wait --timeout 5m

echo ""
echo "=== Deployment Complete ==="
echo "Grafana admin user: admin"
echo "Grafana admin pass: ${GRAFANA_ADMIN_PASSWORD}  (save locally; not stored in Git)"
echo "Postgres user:      taskpulse_user"
echo "Postgres pass:      <generated or provided via env; stored in k8s Secret taskpulse-postgres-secret>"
echo ""
kubectl get pods -n "${APP_NS}"
kubectl get pods -n "${MON_NS}"
