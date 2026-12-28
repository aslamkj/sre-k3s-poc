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
