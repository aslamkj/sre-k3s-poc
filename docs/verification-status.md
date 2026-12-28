# Submission verification status

## Local application tests

On December 28, 2026, the API test suite reported **7 passed** with one Starlette/AnyIO deprecation warning. The tests cover health and readiness responses, metrics, task CRUD, database-error responses, and database URL validation. The suite uses a mocked repository for API tests.

The run used Windows, Python 3.14, existing system packages, and `psycopg` 3.3.11 in a temporary environment. Installation of the full pinned requirements did not complete, so this result does not establish compatibility with the exact dependency versions in `services/api/requirements.txt`.

## Submission evidence

The repository contains a README, an architecture diagram, design notes, a presentation outline, and files under `docs/evidence/crashloop/` and `docs/evidence/db-loss/`. Their presence was confirmed locally. Their contents and live-cluster provenance have not been independently verified in this check.

## Live WSL k3s check

On December 28, 2026, the single k3s node reported Ready. The frontend deployment had 2/2 ready replicas. The API had 0/2 and PostgreSQL had 0/1. The API readiness endpoint returned ServiceUnavailable because it had no endpoints. Pod status reported CreateContainerConfigError and events reported a missing `taskpulse-postgres-secret`.

The monitoring operator, kube-state-metrics, Alertmanager and Promtail were ready. Grafana, Loki, Prometheus and node-exporter were not fully ready. Helm reported the releases as deployed, which does not establish workload readiness.

Live simulation results and GitHub Actions deployment results remain unverified. Raw evidence files have not been independently validated.

## Follow-up endpoint check

The API, Prometheus, Grafana and Loki service health requests all returned ServiceUnavailable with no available endpoints. The latest workload listing also showed PostgreSQL unready. The deployment cannot be marked healthy on this evidence.
