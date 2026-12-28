#!/usr/bin/env bash
set -euo pipefail

# Provision k3s (with Traefik ingress and local-path storage) + Helm + jq
# Tested on Ubuntu 22.04 LTS and Ubuntu 24.04 LTS (including WSL2 with systemd).

K3S_CHANNEL="${K3S_CHANNEL:-stable}"

echo "[1/4] Installing prerequisite packages..."
sudo apt-get update -qq
sudo apt-get install -y -qq curl ca-certificates jq openssl

# WSL2 compatibility: ensure root mount is shared so node-exporter can bind host mounts
if grep -qi microsoft /proc/version 2>/dev/null; then
  echo "Detected WSL2 — ensuring shared root mount propagation..."
  sudo mount --make-rshared / || true
fi

echo "[2/4] Installing k3s (${K3S_CHANNEL})..."
if ! command -v k3s >/dev/null 2>&1; then
  curl -sfL https://get.k3s.io | INSTALL_K3S_CHANNEL="${K3S_CHANNEL}" sh -s - \
    --write-kubeconfig-mode 644
else
  echo "k3s already installed: $(k3s --version | head -n1)"
fi

echo "[3/4] Installing Helm 3..."
if ! command -v helm >/dev/null 2>&1; then
  curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
else
  echo "Helm already installed: $(helm version --short)"
fi

echo "[4/4] Waiting for k3s node to become Ready..."
sudo k3s kubectl wait --for=condition=Ready node --all --timeout=120s
sudo k3s kubectl get nodes -o wide

echo ""
echo "Setup complete! Tip: export KUBECONFIG=/etc/rancher/k3s/k3s.yaml"
