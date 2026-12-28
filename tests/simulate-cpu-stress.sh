#!/usr/bin/env bash
set -euo pipefail

# Failure Scenario 3 (Bonus): High CPU Exhaustion via bounded Kubernetes Job
# Pushes CPU utilization past 80% of container limit in namespace 'taskpulse'
# to trigger PodHighCPUUsage alert, then cleans up automatically.

export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"
APP_NS="taskpulse"
JOB_NAME="cpu-stress-drill"

if [ "${1:-}" = "--restore" ]; then
  kubectl -n "${APP_NS}" delete job "${JOB_NAME}" --ignore-not-found
  exit 0
fi

kubectl -n "${APP_NS}" delete job "${JOB_NAME}" --ignore-not-found >/dev/null 2>&1 || true

echo "=== [CPU Stress] Launching bounded CPU burn Job in '${APP_NS}' (runs 180s) ==="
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

echo "Job launched. Observe CPU spike & PodHighCPUUsage alert in Grafana/Prometheus."
echo "Run './tests/simulate-cpu-stress.sh --restore' to stop early."
