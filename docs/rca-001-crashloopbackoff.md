# RCA-001: Pod CrashLoopBackOff Due to Corrupt Startup Configuration

| Field | Value |
| :--- | :--- |
| **Incident ID** | `INC-2026-001` (Simulated Failure Drill) |
| **Date** | December 31, 2026 (re-verified; initial drill Dec 28, 2026) |
| **Severity** | SEV-2 (`PodCrashLooping` — `critical`) |
| **Service Affected** | `taskpulse-api` (`taskpulse` namespace) |
| **User-Facing Impact** | **None** — `RollingUpdate` (`maxUnavailable: 0, maxSurge: 1`) kept both existing healthy replicas (`bqgtk`, `ldz5f`) serving traffic while the faulty surge pod (`p9pvm`) crash-looped. |
| **Time to Detection (TTD)** | **63 seconds** (`11:58:31Z` injection → `11:59:34Z` Prometheus `PodCrashLooping` firing; Dec 28 run: 84s) |
| **Time to Recovery (MTTR)** | **14 seconds** after ConfigMap fix (`11:59:34Z` → `11:59:48Z` full rollout) |
| **Evidence Folder** | [`docs/evidence/crashloop/`](evidence/crashloop/) |

---

## 1. Incident Summary

To validate alerting and rollout safety, `tests/simulate-crashloop.sh --auto-restore` patched `ConfigMap/taskpulse-api-config` with an invalid `DATABASE_URL` (`corrupt-scheme://invalid-startup-config`) and triggered a rolling restart of `deployment/taskpulse-api`. The new pod (`taskpulse-api-86f4f69477-4b5n7`) failed fast on startup validation, entered `CrashLoopBackOff` within 13 seconds, and triggered the Prometheus `PodCrashLooping` critical alert at 84 seconds.

## 2. Reproduction Steps

```bash
./tests/simulate-crashloop.sh --auto-restore
```

Manual equivalent:
```bash
kubectl -n taskpulse patch configmap taskpulse-api-config \
  --type merge -p '{"data":{"DATABASE_URL":"corrupt-scheme://invalid-startup-config"}}'
kubectl -n taskpulse rollout restart deployment/taskpulse-api
```

## 3. Timeline (UTC)

| Timestamp | Event |
| :--- | :--- |
| `05:59:25Z` | Fault injected: `DATABASE_URL` set to `corrupt-scheme://invalid-startup-config`; rollout restart triggered. |
| `05:59:33Z` | `PodNotReadyTooLong` entered `pending` state in Prometheus for `taskpulse-api-86f4f69477-4b5n7`. |
| `05:59:38Z` | `CrashLoopBackOff` observed on `taskpulse-api-86f4f69477-4b5n7` (`13s` after injection). Existing replicas `4jtlx` and `s5qq8` remained `1/1 Running`. |
| `06:00:03Z` | `PodCrashLooping` entered `pending` state in Prometheus (`kube_pod_container_status_waiting_reason{reason="CrashLoopBackOff"} == 1`). |
| `06:00:15Z` | API pod logged `CRITICAL: Fatal startup configuration error` (`Invalid DATABASE_URL scheme or host`) and exited non-zero. |
| `06:00:49Z` | **`PodCrashLooping` fired** in Prometheus (`severity: critical`, **TTD = 84s**). |
| `06:00:49Z` | Mitigation started: removed corrupt `DATABASE_URL` key from `taskpulse-api-config` and restarted deployment. |
| `06:01:03Z` | Full recovery verified: `deployment "taskpulse-api" successfully rolled out` (**MTTR = 14s**). |

## 4. Evidence

### Prometheus Alert Snapshot ([`prometheus-alerts.json`](evidence/crashloop/prometheus-alerts.json))
```json
{
  "labels": {
    "alertname": "PodCrashLooping",
    "container": "api",
    "namespace": "taskpulse",
    "pod": "taskpulse-api-86f4f69477-4b5n7",
    "reason": "CrashLoopBackOff",
    "service": "taskpulse",
    "severity": "critical"
  },
  "annotations": {
    "summary": "Pod taskpulse-api-86f4f69477-4b5n7 is crash-looping",
    "runbook": "docs/runbooks.md#1-pod-crashloopbackoff"
  },
  "state": "firing",
  "activeAt": "2026-12-28T06:00:03.920765106Z",
  "value": "1e+00"
}
```

### Pod Startup Failure Log ([`pod-previous.log`](evidence/crashloop/pod-previous.log))
```json
{"timestamp": "2026-12-28T06:00:15.767908+00:00", "level": "CRITICAL", "logger": "taskpulse.api", "service": "taskpulse-api", "pod": "taskpulse-api-86f4f69477-4b5n7", "message": "Fatal startup configuration error", "error": "Invalid DATABASE_URL scheme or host: 'corrupt-scheme://invalid-startup-config' (expected postgresql://user:pass@host:port/db)"}
```

### Loki Logs Verification ([`loki-logs.json`](evidence/crashloop/loki-logs.json))
Promtail ingested and parsed structured JSON logs under `{namespace="taskpulse", service="taskpulse-api"}`, confirming the healthy replicas (`s5qq8`) continued serving `/readyz` (`status: 200`, ~10–12 ms latency) throughout the bad rollout.

## 5. Five-Why Root Cause Analysis

1. **Why did the new `taskpulse-api` pod enter `CrashLoopBackOff`?**  
   Because the FastAPI lifespan startup check raised `RuntimeError: Startup configuration invalid` and exited immediately on every restart.
2. **Why did startup validation fail?**  
   Because `DATABASE_URL` in `ConfigMap/taskpulse-api-config` contained an invalid URI scheme (`corrupt-scheme://invalid-startup-config`).
3. **Why was an invalid `DATABASE_URL` able to reach a running pod?**  
   Because the ConfigMap was patched directly without schema validation or admission-policy checks (e.g., Kyverno/OPA or `helm --atomic` CI validation).
4. **Why did the rollout NOT cause an outage?**  
   Because the Deployment uses `strategy: RollingUpdate` with `maxUnavailable: 0, maxSurge: 1` plus a `readinessProbe` on `/readyz`, preventing Kubernetes from terminating healthy replicas.
5. **Why did detection take 84 seconds instead of <30s?**  
   Because `PodCrashLooping` combines `kube-state-metrics` scrape intervals (15–30s), Kubernetes backoff delay, and a `for: 30s` alert hold window to avoid noisy transient restarts.

## 6. Corrective & Preventive Actions

| # | Action | Owner | Target Date | Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Restrict direct `kubectl patch configmap` RBAC in production; enforce ConfigMap changes via GitOps / Helm `--atomic` with PR review. | Platform SRE | Jan 5, 2027 | Open |
| 2 | Add Helm schema validation (`values.schema.json`) to validate `api.databaseUrlOverride` URI scheme (`postgresql://`) before deploy. | Aslam K J | Jan 3, 2027 | Open |
| 3 | Add admission policy (Kyverno) warning/blocking unvalidated `DATABASE_URL` overrides on `taskpulse-api-config`. | Security / SRE | Jan 12, 2027 | Open |
| 4 | Add Alertmanager Slack/PagerDuty webhook receiver so `PodCrashLooping` pages on-call automatically (currently logged locally). | Observability | Jan 4, 2027 | Open |
