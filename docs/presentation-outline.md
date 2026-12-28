# 15-Minute Demo & Presentation Outline

## Slide / Segment Plan

| Time | Segment | What to Show |
| :--- | :--- | :--- |
| 0:00 – 1:30 | **1. Context & Architecture** | Show Mermaid diagram from `README.md`: Ubuntu + k3s + Traefik → Nginx Frontend → FastAPI API → PostgreSQL StatefulSet, monitored by Prometheus/Alertmanager/Grafana + Promtail/Loki. Mention pre-start confirmations (registry `ghcr.io`, no deviations except WSL2 Ubuntu). |
| 1:30 – 3:30 | **2. Live App & Helm Chart** | Show `kubectl get pods,svc,ingress,networkpolicy -n taskpulse`, open TaskPulse UI (`http://localhost:8080`), create/toggle a task, highlight `/readyz`, `/metrics`, non-root `securityContext`, and Helm secret guard (`values.yaml` has zero passwords). |
| 3:30 – 5:30 | **3. CI/CD Pipeline** | Walk through `.github/workflows/ci.yml` (pytest, ruff, Helm lint, secret guard, Trivy) and `cd.yml` (GHCR push, SHA tag, Helm `--atomic` deploy, smoke test, GitHub Secrets). |
| 5:30 – 8:00 | **4. Observability Dashboards** | Open Grafana (`http://localhost:3000`): show **TaskPulse — Service Health & SLO** dashboard (request rate, error ratio, latency, DB status, live Loki logs) and **k3s Cluster & Workload Metrics** dashboard (CPU/mem/disk, restarts, Loki ingestion rate). Show active Prometheus rules. |
| 8:00 – 11:30 | **5. Failure Drills & Alert Firing** | Run or walk through captured evidence from `tests/simulate-crashloop.sh` and `tests/simulate-db-loss.sh`. Show `PodCrashLooping` / `TaskPulseDatabaseUnreachable` firing in Prometheus, matching `ERROR` JSON logs in Loki, and exact time-to-detection (TTD). |
| 11:30 – 13:30 | **6. RCAs, Runbooks & Security** | Highlight 5-Why root cause analysis, timelines, corrective actions with owners (`docs/rca-001-*.md`, `docs/rca-002-*.md`), `docs/runbooks.md`, and `docs/security-notes.md`. |
| 13:30 – 15:00 | **7. Q&A & Next Steps** | Mention production enhancements (External Secrets Operator, cert-manager TLS, multi-node HA + Velero backups, Slack/PagerDuty Alertmanager receiver, Cosign signing). |

## Quick Live Demo Commands

```bash
# Port-forward services (separate terminals or background)
kubectl -n taskpulse port-forward svc/taskpulse-frontend 8080:8080 &
kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80 &
kubectl -n monitoring port-forward svc/monitoring-prometheus 9090:9090 &

# Show cluster health
kubectl get pods -n taskpulse
kubectl get pods -n monitoring

# Trigger live failure drill (optional)
./tests/simulate-db-loss.sh --hold
# ... inspect Grafana + Prometheus alerts + Loki ...
./tests/simulate-db-loss.sh --restore
```
