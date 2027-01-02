#!/usr/bin/env bash
set -euo pipefail

# Runs traffic seeding + all 4 SRE failure simulation drills sequentially
# and prints a consolidated summary of captured evidence.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

echo "=== [0/4] Seeding sample tasks & HTTP traffic ==="
bash "${ROOT_DIR}/scripts/seed-traffic.sh"

echo ""
echo "=== [1/4] Failure Drill: Database Connectivity Loss ==="
bash "${ROOT_DIR}/tests/simulate-db-loss.sh" --auto-restore

echo ""
echo "=== [2/4] Failure Drill: Pod CrashLoopBackOff ==="
bash "${ROOT_DIR}/tests/simulate-crashloop.sh" --auto-restore

echo ""
echo "=== [3/4] Failure Drill: High CPU Exhaustion ==="
bash "${ROOT_DIR}/tests/simulate-cpu-stress.sh" --auto-restore

echo ""
echo "=== [4/4] Failure Drill: Excess Logging / Log Flood ==="
bash "${ROOT_DIR}/tests/simulate-log-flood.sh" --auto-restore

echo ""
echo "=== CONSOLIDATED EVIDENCE SUMMARIES ==="
EVIDENCE_ROOT="${EVIDENCE_ROOT:-${ROOT_DIR}/evidence}"
for s in "${EVIDENCE_ROOT}"/*/summary.json; do
  echo "--- ${s#${ROOT_DIR}/} ---"
  cat "${s}"
  echo ""
done
