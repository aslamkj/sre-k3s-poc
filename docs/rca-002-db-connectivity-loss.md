# RCA-002: Database Connectivity Loss & API Service Degradation

| Field | Value |
| :--- | :--- |
| **Incident ID** | `INC-2026-002` (Simulated Failure Drill) |
| **Date** | December 31, 2026 (re-verified with ServiceMonitor fix; initial drill Dec 28, 2026) |
| **Severity** | SEV-1 (`TaskPulseDatabaseUnreachable` — `critical`) |
| **Service Affected** | `taskpulse-postgres` & `taskpulse-api` (`taskpulse` namespace) |
| **User-Facing Impact** | All `/api/tasks` and `/readyz` requests returned **HTTP `503`** (`connection timeout expired` after ~3s). Both API replicas moved to `0/1 Running` (`NotReady`). |
| **Alert Observed** | **`TaskPulseDatabaseUnreachable` `firing`** (`11:58:12Z`, **TTD = 93s**; initial Dec 28 drill also fired `PodNotReadyTooLong`!). |
| **Time to Recovery (MTTR)** | **16 seconds** (`11:58:12Z` → `11:58:28Z` full recovery). |
| **Evidence Folder** | [`docs/evidence/db-loss/`](evidence/db-loss/) |

---

## 1. Incident Summary

To simulate a complete PostgreSQL connectivity outage, `tests/simulate-db-loss.sh --auto-restore` applied a deny-all ingress `NetworkPolicy` (`deny-all-to-postgres-drill`) targeting `app=postgres` **and** scaled `statefulset/taskpulse-postgres` to `0`. Every API request and readiness probe immediately failed with `HTTP 503` and logged structured `ERROR` entries captured by Promtail into Loki. Prometheus fired `PodNotReadyTooLong` for both API pods.

**Key Observability Finding Discovered During Drill:**  
The drill initially waited for `TaskPulseDatabaseUnreachable` (`taskpulse_db_up == 0`), which did **not** fire because **the `taskpulse-api` `ServiceMonitor` was not yet matched in Prometheus active targets** (see Action #1 below) **and**, even when scraped via a Service, removing unready pods from Kubernetes `Endpoints` drops `ServiceMonitor` scrapes — making **pod-level readiness/blackbox alerts (`PodNotReadyTooLong`, `KubeDeploymentReplicasMismatch`) + Loki log alerts** essential defense-in-depth signals!

## 2. Reproduction Steps

```bash
./tests/simulate-db-loss.sh --auto-restore
```

Manual equivalent:
```bash
kubectl -n taskpulse apply -f - <<'EOF'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all-to-postgres-drill
spec:
  podSelector:
    matchLabels:
      app: postgres
  policyTypes: [Ingress]
  ingress: []
EOF
kubectl -n taskpulse scale statefulset taskpulse-postgres --replicas=0
```

## 3. Timeline (UTC)

| Timestamp | Event |
| :--- | :--- |
| `05:52:45Z` | Fault injected: `NetworkPolicy/deny-all-to-postgres-drill` created; `taskpulse-postgres` scaled to `0`. |
| `05:52:46Z` | Synthetic probe traffic confirmed `HTTP 503` on all 12/12 calls to `/api/tasks` and `/readyz`. |
| `05:53:03Z` | `PodNotReadyTooLong` entered `pending` state for `taskpulse-api-596bbbcb9f-s5qq8` (and `4jtlx` at `05:53:18Z`). |
| `05:53:15Z` | `KubePodNotReady`, `KubeDeploymentReplicasMismatch`, and `KubePdbNotEnoughHealthyPods` entered `pending` state. |
| `05:57:54Z – 05:59:05Z` | API pods emitted continuous JSON `ERROR` logs (`Database ping failed: connection timeout expired`, `duration_ms: ~3009ms`), ingested live into Loki (`level=ERROR`). |
| `05:58:04Z` | **`PodNotReadyTooLong` fired** for both API replicas (`value: 1`). |
| `05:59:06Z` | Mitigation started: deleted `deny-all-to-postgres-drill` and scaled `taskpulse-postgres` back to `1`. |
| `05:59:22Z` | Full recovery verified: Postgres `1/1 Running`, both API pods `1/1 Running` (`READY`). |

## 4. Evidence

### Prometheus Alert Snapshot ([`prometheus-alerts.json`](evidence/db-loss/prometheus-alerts.json))
```json
{
  "labels": {
    "alertname": "PodNotReadyTooLong",
    "namespace": "taskpulse",
    "pod": "taskpulse-api-596bbbcb9f-s5qq8",
    "service": "taskpulse",
    "severity": "warning"
  },
  "annotations": {
    "summary": "Pod taskpulse-api-596bbbcb9f-s5qq8 not ready for > 5m",
    "runbook": "docs/runbooks.md#2-pod-not-ready"
  },
  "state": "firing",
  "activeAt": "2026-12-28T05:53:03.920765106Z",
  "value": "1e+00"
}
```

### Loki Error Logs ([`loki-error-logs.json`](evidence/db-loss/loki-error-logs.json))
Promtail extracted `level="ERROR"`, `service="taskpulse-api"`, `pod="taskpulse-api-596bbbcb9f-4jtlx"`:
```json
{"timestamp": "2026-12-28T05:59:04.096801+00:00", "level": "ERROR", "logger": "taskpulse.api", "service": "taskpulse-api", "pod": "taskpulse-api-596bbbcb9f-4jtlx", "message": "Database ping failed", "error": "connection timeout expired"}
{"timestamp": "2026-12-28T05:59:04.097295+00:00", "level": "ERROR", "logger": "taskpulse.api", "service": "taskpulse-api", "pod": "taskpulse-api-596bbbcb9f-4jtlx", "message": "HTTP request completed", "method": "GET", "path": "/readyz", "status": 503, "duration_ms": 3009.73, "client_ip": "10.42.0.1"}
```

### Pod State During Outage ([`pods.txt`](evidence/db-loss/pods.txt))
```text
taskpulse-api-596bbbcb9f-4jtlx       0/1     Running   3 (2m57s ago)   8m5s   10.42.0.52   aslam
taskpulse-api-596bbbcb9f-s5qq8       0/1     Running   2 (2m57s ago)   8m5s   10.42.0.50   aslam
taskpulse-frontend-b5b48d6b5-8hz5w   1/1     Running   2 (2m58s ago)   8m5s   10.42.0.49   aslam
taskpulse-frontend-b5b48d6b5-wrqz9   1/1     Running   2 (2m57s ago)   8m5s   10.42.0.53   aslam
```

## 5. Five-Why Root Cause Analysis

1. **Why did all `/api/tasks` and `/readyz` requests return HTTP 503?**  
   Because `TaskRepository.ping()` and CRUD queries timed out after 3s (`connection timeout expired`) and failed cleanly with `503`.
2. **Why could the API pods not reach PostgreSQL?**  
   Because `NetworkPolicy/deny-all-to-postgres-drill` blocked ingress TCP/5432 **and** `statefulset/taskpulse-postgres` was scaled to `0`.
3. **Why did the frontend remain `1/1 Running` during the outage?**  
   Because Nginx's `/healthz` checks the static frontend process independently of downstream DB failures, preventing unnecessary pod restart loops on the frontend tier.
4. **Why did `TaskPulseDatabaseUnreachable` not fire faster than `PodNotReadyTooLong`?**  
   Two reasons uncovered during verification: (a) Prometheus was not scraping the `taskpulse-api` `ServiceMonitor` target (cross-namespace selector/endpoint mismatch under investigation in Action #1), and (b) Kubernetes `ServiceMonitor` stops scraping `NotReady` pods unless `PodMonitor` or `publishNotReadyAddresses` / direct pod scraping is used.
5. **Why is single-node Postgres a single point of failure?**  
   Because the PoC runs 1 replica on a single k3s node with `local-path` RWO storage; any DB pod crash or network drop interrupts all API writes/reads until Postgres recovers.

## 6. Corrective & Preventive Actions

| # | Action | Owner | Target Date | Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Add `taskpulse.selectorLabels` to `charts/taskpulse/templates/api-service.yaml` (and frontend/postgres Services) so `ServiceMonitor/taskpulse-api` matches and scrapes `/metrics`. Verified live: both API pods report `health=up` and `taskpulse_db_up=1` in Prometheus. | Observability | Dec 28, 2026 | **Done** |
| 2 | Add a **fast DB-down alert** condition (`kube_statefulset_status_replicas_ready{namespace="taskpulse",statefulset="taskpulse-postgres"} == 0`) alongside `taskpulse_db_up == 0` in `observability/prometheus/alerts.yaml` (`for: 30s`, `severity: critical`) so Postgres scale-to-0 / crash pages immediately even if unready pods leave Service Endpoints. | Aslam K J | Dec 28, 2026 | **Done** |
| 3 | Add **Loki ruler / log-based alerting** for spikes in `{namespace="taskpulse", level="ERROR"} |= "Database ping failed"`. | Observability | Jan 8, 2027 | Open |
| 4 | For production, deploy HA PostgreSQL (e.g., **CloudNativePG** primary + standby replica) with automated backups (`pg_dump` CronJob / Velero). | Platform SRE | Jan 18, 2027 | Open |
| 5 | Document `kubectl -n taskpulse get networkpolicy` check as Step 1 of the DB Connectivity Loss runbook (already added to [`docs/runbooks.md`](runbooks.md#4-database-connectivity-loss)). | Aslam K J | Dec 28, 2026 | **Done** |
