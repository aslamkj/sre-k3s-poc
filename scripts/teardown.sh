#!/usr/bin/env bash
set -euo pipefail

export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

echo "Uninstalling TaskPulse and observability releases..."
helm uninstall taskpulse -n taskpulse 2>/dev/null || true
helm uninstall promtail -n monitoring 2>/dev/null || true
helm uninstall loki -n monitoring 2>/dev/null || true
helm uninstall monitoring -n monitoring 2>/dev/null || true

kubectl delete namespace taskpulse --ignore-not-found --wait=false
kubectl delete namespace monitoring --ignore-not-found --wait=false

echo "Namespaces marked for deletion."
echo "To also uninstall k3s completely on the VM, run: sudo /usr/local/bin/k3s-uninstall.sh"
