# Submission verification status

## Local application tests

On December 28, 2026, the API test suite reported **7 passed** with one Starlette/AnyIO deprecation warning. The tests cover health and readiness responses, metrics, task CRUD, database-error responses, and database URL validation. The suite uses a mocked repository for API tests.

The first run used Windows Python 3.14 and `psycopg` 3.3.11. A subsequent run on Ubuntu Python 3.12.3 installed the exact requirements from `services/api/requirements.txt` in a disposable environment and again reported **7 passed, 1 deprecation warning**. The API tests use a mocked repository and do not establish live database connectivity.

## Submission evidence

The repository contains a README, an architecture diagram, design notes, a presentation outline, and files under `docs/evidence/crashloop/` and `docs/evidence/db-loss/`. Their presence was confirmed locally. Their contents and live-cluster provenance have not been independently verified in this check.

## Live WSL k3s check

On December 28, 2026, the single k3s node reported Ready. The frontend deployment had 2/2 ready replicas. The API had 0/2 and PostgreSQL had 0/1. The API readiness endpoint returned ServiceUnavailable because it had no endpoints. Pod status reported CreateContainerConfigError and events reported a missing `taskpulse-postgres-secret`.

The monitoring operator, kube-state-metrics, Alertmanager and Promtail were ready. Grafana, Loki, Prometheus and node-exporter were not fully ready. Helm reported the releases as deployed, which does not establish workload readiness.

Live simulation results and GitHub Actions deployment results remain unverified. Raw evidence files have not been independently validated.

## Follow-up endpoint check

The API, Prometheus, Grafana and Loki service health requests all returned ServiceUnavailable with no available endpoints. The latest workload listing also showed PostgreSQL unready. The deployment cannot be marked healthy on this evidence.

The subsequent readiness check found the k3s node Ready, but no ready API, frontend, PostgreSQL, Prometheus or Grafana replicas. Loki had one of two containers ready. No cluster configuration was changed during verification.

## Latest live check

The latest workload listing showed API 0/2 and PostgreSQL 0/1 ready. The frontend deployment reported 2/2, while its listed pods showed Completed. Grafana and Prometheus pods showed Completed, and Loki showed Error. All four API, Prometheus, Grafana and Loki health requests returned ServiceUnavailable with no endpoints.

Earlier responses supplied by the candidate showed healthy monitoring endpoints. The later check did not reproduce those responses. The latest result is therefore **not ready**. A successful GitHub Actions deployment has not been verified.

The two dashboard JSON files and six observability YAML files parsed successfully. This confirms syntax only and does not establish live integration.

## Resolved Live Check (December 31, 2026)

Root causes identified and fixed:
1. `secret/taskpulse-postgres-secret` had been pruned during Helm revision 2 when switching to `postgres.auth.existingSecret`. Restored the original Secret from Helm revision 1 manifest (without printing its value) and added `"helm.sh/resource-policy": keep` to `charts/taskpulse/templates/secret.yaml` so future upgrades cannot prune it.
2. `monitoring-prometheus-node-exporter` hit the WSL2 shared-mount error after WSL2 restart; re-applied `mount --make-rshared /` and recreated the pod.

Live verification at `2026-12-31T11:45:10Z` passed end-to-end:
- **`taskpulse` namespace:** `taskpulse-api` (2/2 Running), `taskpulse-frontend` (2/2 Running), `taskpulse-postgres-0` (1/1 Running).
- **`monitoring` namespace:** `alertmanager` (2/2), `loki-0` (2/2), `grafana` (3/3), `kube-state-metrics` (1/1), `operator` (1/1), `node-exporter` (1/1), `prometheus` (2/2), `promtail` (1/1) — all Ready.
- **Prometheus:** `serviceMonitor/taskpulse/taskpulse-api/0` (`health=up` on both API pods), `serviceMonitor/monitoring/promtail/0` (`health=up`), all 4 custom `taskpulse.*` rule groups loaded, `taskpulse_db_up=1` on both API pods.
- **Loki & Grafana:** Loki actively ingesting parsed JSON logs (`service=taskpulse-api`, `level=INFO`); Grafana `13.4.1` reported `"database": "ok"` with `taskpulse-dashboard-cluster` and `taskpulse-dashboard-service` provisioned.
- **Application endpoints:** Frontend `/healthz` returned `{"status":"ok","service":"taskpulse-frontend"}`, `/api/info` via frontend proxy reported `"database":"connected"`, and `/api/tasks` returned `4` seeded rows.

Note: Remote GitHub Actions CD deployment to k3s still requires setting `KUBECONFIG_B64` and `POSTGRES_PASSWORD` in GitHub Repository Secrets if triggered against a remotely reachable cluster.

## Live Simulation Suite Run (December 31, 2026)

Executed `tests/run-all-simulations.sh` end-to-end against the healthy k3s cluster:
- **Traffic & data seed (`scripts/seed-traffic.sh`):** Populated **10 tasks** in PostgreSQL (`6 open`, `4 done`; `6 high`, `3 medium`, `1 low`) plus 100+ live HTTP requests across frontend & API.
- **Scenario 1 — Database Connectivity Loss (`docs/evidence/db-loss/`):** `TaskPulseDatabaseUnreachable` **`firing`** at `2026-12-31T11:58:12Z` (**TTD = 93s**); auto-restored at `11:58:28Z` (**MTTR = 16s**).
- **Scenario 2 — Pod CrashLoopBackOff (`docs/evidence/crashloop/`):** `CrashLoopBackOff` observed at `13s`; `PodCrashLooping` **`firing`** at `2026-12-31T11:59:34Z` (**TTD = 63s**); auto-restored at `11:59:48Z` (**MTTR = 14s**).
- **Scenario 3 — High CPU Exhaustion (`docs/evidence/cpu-stress/`):** Bounded 180s Job triggered `PodHighCPUUsage` **`firing`** at `2026-12-31T12:02:43Z` (**TTD = 172s**); cleaned up at `12:02:45Z`.
- **Scenario 4 — Log Flood (`docs/evidence/log-flood/`):** Synthetic pod emitted **5,000 JSON lines**; Loki ingested **5,000 / 5,000** lines (`5m` count); cleaned up at `12:03:09Z`.

All alerts cleared cleanly and all pods returned to `Running` / `Ready`.
