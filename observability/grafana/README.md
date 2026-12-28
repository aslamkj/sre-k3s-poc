# Grafana Dashboards

Two dashboards are exported as importable JSON files in `dashboards/`:

1. **`service-health.json`** (`TaskPulse — Service Health & SLO`)
   - Database connectivity stat (`taskpulse_db_up`)
   - Request rate, 5xx error ratio, p95 latency, open/done task counts
   - HTTP requests by status code & latency percentiles (p50/p95/p99)
   - DB query p95 duration by operation
   - Pod restart counts
   - Live TaskPulse logs panel backed by **Loki**

2. **`cluster-metrics.json`** (`k3s Cluster & Workload Metrics`)
   - Node CPU, Memory, and root filesystem utilization gauges
   - Currently firing alerts count
   - Per-pod CPU & memory working set in `taskpulse`
   - Namespace CPU usage (recording rule)
   - Loki log ingestion rate (`lines/sec`)
   - Table of pods waiting (e.g., `CrashLoopBackOff`)

## Automatic Provisioning (Default via `scripts/deploy-all.sh`)

`kube-prometheus-stack` runs a Grafana sidecar watching ConfigMaps labeled `grafana_dashboard=1`:

```bash
kubectl create configmap taskpulse-dashboard-service -n monitoring \
  --from-file=service-health.json=observability/grafana/dashboards/service-health.json \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl label configmap taskpulse-dashboard-service -n monitoring grafana_dashboard=1 --overwrite
```

## Manual Import in Grafana UI

1. Port-forward Grafana:
   ```bash
   kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80
   ```
2. Open `http://localhost:3000` and log in (`admin` / password set during deploy).
3. Go to **Dashboards → New → Import**.
4. Upload `observability/grafana/dashboards/service-health.json` or `cluster-metrics.json`.
5. Confirm datasource mappings: **Prometheus** (`prometheus`) and **Loki** (`loki`).
