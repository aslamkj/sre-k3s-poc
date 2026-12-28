# Incident Runbooks & Operational Playbooks

These runbooks cover the most common incidents for **TaskPulse** running on **k3s**.

---

## 1. Pod CrashLoopBackOff

**Alert:** `PodCrashLooping` (`severity: critical`)  
**Impact:** Reduced replica capacity or total API outage if all replicas fail startup.

### Triage
```bash
kubectl -n taskpulse get pods -l app=taskpulse-api -o wide
kubectl -n taskpulse describe pod -l app=taskpulse-api | tail -n 40
kubectl -n taskpulse logs -l app=taskpulse-api --previous --tail=50
```
In Grafana **Explore → Loki**, query:
```logql
{namespace="taskpulse", service="taskpulse-api"} |= "Fatal"
```

### Remediation
- **Bad ConfigMap / env var (e.g. corrupt `DATABASE_URL`):**
  ```bash
  kubectl -n taskpulse get cm taskpulse-api-config -o yaml
  kubectl -n taskpulse patch configmap taskpulse-api-config --type merge -p '{"data":{"DATABASE_URL":null}}'
  kubectl -n taskpulse rollout restart deployment/taskpulse-api
  ```
- **Bad container image / code regression:** Roll back to the previous Helm revision (see [Section 3](#3-rollback--redeploy)).
- **Missing Secret:** Verify `taskpulse-postgres-secret` exists and contains key `password`.

### Verification
```bash
kubectl -n taskpulse rollout status deployment/taskpulse-api --timeout=120s
kubectl -n taskpulse exec deploy/taskpulse-api -- python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/readyz').read().decode())"
```

---

## 2. Pod Not Ready

**Alert:** `PodNotReadyTooLong` (`severity: warning`, `for: 5m`)

### Triage
```bash
kubectl -n taskpulse get pods
kubectl -n taskpulse describe pod <pod-name> | grep -A 25 "Events:"
kubectl -n taskpulse logs <pod-name> --tail=40
```
Check whether `/readyz` is returning `503` (dependency failure) or whether the pod is `Pending` (insufficient CPU/RAM or unbound PVC).

### Remediation
- If `readinessProbe` fails due to DB → follow [Section 4](#4-database-connectivity-loss).
- If `Pending` due to resource pressure → check `kubectl top nodes`, delete unused jobs, or lower requests in `values-staging.yaml`.
- Restart a stuck pod safely:
  ```bash
  kubectl -n taskpulse delete pod <pod-name>
  ```

---

## 3. Rollback & Redeploy

**Alert:** `TaskPulseAPIDown` (`severity: critical`)

### Fast Helm Rollback
```bash
helm -n taskpulse history taskpulse
helm -n taskpulse rollback taskpulse <previous-revision> --wait --timeout 5m
```

### Deployment Rollout Restart (no chart change)
```bash
kubectl -n taskpulse rollout restart deployment/taskpulse-api
kubectl -n taskpulse rollout status deployment/taskpulse-api --timeout=120s
```

### Verify Post-Rollback
```bash
curl -sf http://localhost:8000/readyz
curl -sf http://localhost:8000/api/info
```

---

## 4. Database Connectivity Loss

**Alert:** `TaskPulseDatabaseUnreachable` (`severity: critical`), `TaskPulseHighErrorRate` (`severity: warning`)

### Triage
```bash
kubectl -n taskpulse get statefulset taskpulse-postgres
kubectl -n taskpulse get pods -l app=postgres -o wide
kubectl -n taskpulse get networkpolicy
kubectl -n taskpulse logs statefulset/taskpulse-postgres --tail=50
```
In Loki:
```logql
{namespace="taskpulse", service="taskpulse-api", level="ERROR"}
```

### Remediation
1. **NetworkPolicy blocking TCP/5432:**
   ```bash
   kubectl -n taskpulse describe networkpolicy
   # Remove any unintended drill/blocking policy
   kubectl -n taskpulse delete networkpolicy deny-all-to-postgres-drill --ignore-not-found
   ```
2. **PostgreSQL scaled to 0 or crashed:**
   ```bash
   kubectl -n taskpulse scale statefulset taskpulse-postgres --replicas=1
   kubectl -n taskpulse rollout status statefulset/taskpulse-postgres --timeout=120s
   ```
3. **Failover / Recovery Check:** Confirm PVC is `Bound` and `taskpulse_db_up` returns to `1` in Prometheus:
   ```bash
   kubectl -n taskpulse get pvc
   ```

---

## 5. High CPU or Memory

**Alert:** `PodHighCPUUsage`, `PodHighMemoryUsage`, `TaskPulseHighLatencyP95`

### Triage
```bash
kubectl top nodes
kubectl top pods -n taskpulse
kubectl -n taskpulse get jobs
```

### Remediation
- **Runaway stress/batch job:** Delete the offending job:
  ```bash
  kubectl -n taskpulse delete job cpu-stress-drill
  ```
- **Legitimate traffic spike (Horizontal Scaling):**
  ```bash
  kubectl -n taskpulse scale deployment/taskpulse-api --replicas=4
  ```
  Or enable HPA via Helm:
  ```bash
  helm -n taskpulse upgrade taskpulse charts/taskpulse --reuse-values --set api.autoscaling.enabled=true
  ```
- **Memory leak / OOMKilled:** Inspect `kubectl describe pod` for `OOMKilled`, capture logs, adjust limits or roll back image.

---

## 6. Disk Pressure / Log Flood

**Alert:** `NodeHighDiskUsage`, `LokiHighLogIngestionRate`

### Triage
```bash
df -h /
du -sh /var/log/pods/* 2>/dev/null | sort -hr | head -n 10
kubectl -n taskpulse get pods --sort-by='.status.containerStatuses[0].restartCount'
```
In Loki, check top noisy streams:
```logql
sum by (pod) (rate({namespace="taskpulse"}[1m]))
```

### Remediation
- Delete noisy synthetic/runaway pods (`kubectl -n taskpulse delete pod log-flood-drill`).
- Prune unused container images inside k3s containerd:
  ```bash
  sudo k3s crictl rmi --prune
  ```
- Verify Loki retention & compactor settings (`retention_period: 72h`, `limits_config.per_stream_rate_limit: 5MB` in `observability/loki/loki-values.yaml`).

---

## 7. Node Not Ready

### Triage (on the Linux VM)
```bash
systemctl status k3s
journalctl -u k3s -n 100 --no-pager
kubectl describe node | grep -A 15 "Conditions:"
```

### Remediation
- Restart k3s service if stopped:
  ```bash
  sudo systemctl restart k3s
  sudo k3s kubectl wait --for=condition=Ready node --all --timeout=120s
  ```
- Check disk (`df -h`), memory (`free -h`), and DNS resolution on the host.
