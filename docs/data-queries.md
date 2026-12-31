# Data Queries Reference (PromQL · LogQL · PostgreSQL SQL)

Copy-pasteable queries for inspecting **TaskPulse** metrics in Prometheus (`http://localhost:9090/query`), logs in **Grafana → Explore → Loki**, and live rows in **PostgreSQL**.

---

## 1. PromQL Queries (Prometheus)

### Service Health & Availability
```promql
# API scrape target health (1 = up, 0 = down)
up{job=~".*taskpulse-api.*"}

# Live database connectivity reported by each API pod (1 = connected, 0 = down)
taskpulse_db_up

# PostgreSQL StatefulSet ready replicas
kube_statefulset_status_replicas_ready{namespace="taskpulse", statefulset="taskpulse-postgres"}

# Total tasks stored in Postgres by status (open / done)
taskpulse_tasks_total
```

### Traffic, Errors & Latency (Golden Signals)
```promql
# Total request rate (req/s) across TaskPulse API
sum(rate(taskpulse_http_requests_total[5m]))

# Pre-computed recording rule: request rate
taskpulse:http_requests:rate5m

# Request rate grouped by HTTP status code
sum by (status) (rate(taskpulse_http_requests_total[5m]))

# Request rate grouped by endpoint and method
sum by (method, endpoint) (rate(taskpulse_http_requests_total[5m]))

# 5xx error ratio (recording rule; 0.05 = 5%)
taskpulse:http_error_ratio:rate5m

# Error counter by category (db_connectivity, db_query, db_write, unhandled_exception)
sum by (type) (increase(taskpulse_errors_total[15m]))

# p50 / p95 / p99 HTTP latency (seconds)
histogram_quantile(0.50, sum by (le) (rate(taskpulse_http_request_duration_seconds_bucket[5m])))
histogram_quantile(0.95, sum by (le) (rate(taskpulse_http_request_duration_seconds_bucket[5m])))
histogram_quantile(0.99, sum by (le) (rate(taskpulse_http_request_duration_seconds_bucket[5m])))

# Pre-computed recording rule: p95 latency
taskpulse:http_latency_seconds:p95_5m

# PostgreSQL query latency p95 by operation (ping, list_tasks, create_task, update_task, delete_task, stats)
histogram_quantile(0.95, sum by (le, operation) (rate(taskpulse_db_query_duration_seconds_bucket[5m])))
```

### Kubernetes Workload & Pod Health
```promql
# Pods currently in CrashLoopBackOff
kube_pod_container_status_waiting_reason{namespace="taskpulse", reason="CrashLoopBackOff"} == 1

# Pod restarts in the last 1 hour
increase(kube_pod_container_status_restarts_total{namespace="taskpulse"}[1h])

# Pods currently NotReady
sum by (pod) (kube_pod_status_ready{namespace="taskpulse", condition="false"} == 1)

# Pod CPU usage (cores) vs container limit (%)
(
  sum by (pod, container) (rate(container_cpu_usage_seconds_total{namespace="taskpulse", container!=""}[2m]))
  /
  sum by (pod, container) (kube_pod_container_resource_limits{namespace="taskpulse", resource="cpu"})
) * 100

# Pod memory working set (bytes)
sum by (pod) (container_memory_working_set_bytes{namespace="taskpulse", container!=""})

# Namespace CPU & memory recording rules
namespace:container_cpu_usage_seconds:sum_rate5m
namespace:container_memory_working_set_bytes:sum
```

### Node Infrastructure & Logging Pipeline
```promql
# Node CPU utilization (%)
100 - (avg(rate(node_cpu_seconds_total{mode="idle"}[2m])) * 100)

# Node memory utilization (%)
(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100

# Root filesystem usage (%)
(1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100

# Loki log ingestion rate (lines/sec)
sum(rate(loki_distributor_lines_received_total[2m]))

# Currently firing alerts
ALERTS{alertstate="firing"}
```

---

## 2. LogQL Queries (Loki via Grafana Explore)

```logql
# All logs in the taskpulse namespace
{namespace="taskpulse"}

# Structured JSON API logs only
{namespace="taskpulse", service="taskpulse-api"}

# Errors only (parsed by Promtail pipeline)
{namespace="taskpulse", service="taskpulse-api", level="ERROR"}

# Database connectivity failures
{namespace="taskpulse", service="taskpulse-api"} |= "Database ping failed"

# Slow HTTP requests (> 100ms) using JSON parser
{namespace="taskpulse", service="taskpulse-api"} | json | duration_ms > 100

# Startup / CrashLoopBackOff fatal errors
{namespace="taskpulse", service="taskpulse-api"} |= "Fatal startup configuration error"

# Nginx frontend logs (5xx responses)
{namespace="taskpulse", service="taskpulse-frontend"} | json | status >= 500

# Log volume rate by pod (detect noisy pods / log floods)
sum by (pod) (rate({namespace="taskpulse"}[1m]))

# Count error logs per 5 minutes by pod
sum by (pod) (count_over_time({namespace="taskpulse", level="ERROR"}[5m]))

# Synthetic log-flood drill logs
{namespace="taskpulse", app="log-flood-drill"}
```

---

## 3. PostgreSQL SQL Queries

Run inside the cluster without exposing Postgres publicly:
```bash
kubectl -n taskpulse exec -it statefulset/taskpulse-postgres -- \
  psql -U taskpulse_user -d taskpulse
```

```sql
-- View all tasks (most recent first)
SELECT id, title, status, priority, owner, created_at, updated_at
FROM tasks
ORDER BY id DESC;

-- Task counts by status
SELECT status, COUNT(*) AS task_count
FROM tasks
GROUP BY status
ORDER BY status;

-- Task counts by priority and status
SELECT priority, status, COUNT(*) AS task_count
FROM tasks
GROUP BY priority, status
ORDER BY priority, status;

-- High-priority open tasks
SELECT id, title, owner, created_at
FROM tasks
WHERE status = 'open' AND priority = 'high'
ORDER BY created_at DESC;

-- Database & table disk footprint
SELECT
  pg_size_pretty(pg_database_size('taskpulse')) AS db_size,
  pg_size_pretty(pg_total_relation_size('tasks')) AS tasks_table_size;

-- Active PostgreSQL client connections
SELECT datname, usename, client_addr, state, COUNT(*) AS conns
FROM pg_stat_activity
WHERE datname = 'taskpulse'
GROUP BY datname, usename, client_addr, state;
```

---

## 4. Quick REST / Seed Commands

```bash
# Seed realistic tasks + traffic so Prometheus & Grafana charts populate immediately
./scripts/seed-traffic.sh

# Direct curl checks
curl -s http://localhost:8000/api/info | jq .
curl -s http://localhost:8000/api/stats | jq .
curl -s http://localhost:8000/api/tasks | jq .
curl -s http://localhost:8000/metrics | grep '^taskpulse_'
```
