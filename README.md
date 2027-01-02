# TaskPulse on k3s

This is my SRE PoC repository for the internal evaluation (Aslam K J, started Dec 28, 2026).

It runs a small task-tracking app called **TaskPulse** — a FastAPI backend, an Nginx frontend, and PostgreSQL 16 — on a single-node **k3s** cluster. Everything is packaged as a Helm chart, built and pushed to GitHub Container Registry (`ghcr.io`) via GitHub Actions, and monitored with Prometheus, Alertmanager, Grafana, Loki, and Promtail.

## How it is wired together

```mermaid
flowchart LR
    User["Browser / curl"] -->|"HTTP :80 or port-forward"| Ingress["Traefik Ingress"]
    Ingress -->|"/"| FE["Frontend (Nginx :8080)"]
    Ingress -->|"/api/*"| API["API (FastAPI :8000)"]
    FE -->|"/api/* proxy"| API
    API -->|"TCP :5432 (NetworkPolicy)"| DB["PostgreSQL 16 (StatefulSet)"]

    API -.->|"/metrics (15s)"| Prom["Prometheus :9090"]
    Prom --> AM["Alertmanager :9093"]
    Prom --> Graf["Grafana :3000"]
    K8s["node-exporter / kube-state-metrics"] -.-> Prom

    API -.->|"JSON stdout"| PT["Promtail"]
    FE -.->|"JSON stdout"| PT
    PT --> Loki["Loki :3100"]
    Loki --> Graf

    GHA["GitHub Actions"] -->|"build, Trivy scan, push"| GHCR["ghcr.io"]
    GHA -->|"helm upgrade --atomic"| k3s["k3s cluster"]
```

- **Environment:** I ran this locally inside **WSL2 Ubuntu 24.04.4 LTS** (16 vCPUs, 7.6 GiB RAM, plenty of free disk). The scripts also work on a standard Ubuntu 22.04 VM.
- **Note on Docker Desktop:** k3s runs directly inside the `Ubuntu` WSL2 distro using its own `containerd` runtime (`/run/k3s/containerd/containerd.sock`), so pods and images won't show up under Docker Desktop's Kubernetes view or `docker ps`. Use `k3s kubectl` inside WSL2 instead.
- **Registry:** `ghcr.io/aslamkj/sre-k3s-poc-api` and `ghcr.io/aslamkj/sre-k3s-poc-frontend`.
- **Estimated delivery:** Dec 29, 2026, 7:00 PM GMT+5:30.

## Folder layout

```text
sre-k3s-poc/
├── .github/workflows/       # ci.yml (PR checks) and cd.yml (build, push, Trivy, Helm deploy)
├── charts/taskpulse/        # Helm chart (Deployments, StatefulSet, ConfigMaps, Secret, Ingress,
│                            # NetworkPolicy, PDB, HPA, ServiceAccount, ServiceMonitor)
├── observability/
│   ├── prometheus/          # Helm values, alert rules, recording rules, reference scrape config
│   ├── loki/                # SingleBinary Loki (72h retention) and Promtail values
│   └── grafana/             # Exported JSON dashboards (service-health, cluster-metrics)
├── services/
│   ├── api/                 # FastAPI app, Dockerfile, pinned requirements, pytest suite
│   └── frontend/            # Static UI, Nginx reverse proxy config, Dockerfile
├── scripts/
│   ├── setup-k3s.sh         # Installs k3s, Helm, jq (+ WSL2 shared mount fix)
│   ├── deploy-all.sh        # Installs monitoring, Loki/Promtail, rules, dashboards, TaskPulse
│   ├── seed-traffic.sh      # Seeds sample tasks and sends test HTTP traffic
│   └── teardown.sh          # Removes Helm releases and namespaces
├── tests/
│   ├── verify-observability.sh
│   ├── run-all-simulations.sh
│   ├── simulate-crashloop.sh
│   ├── simulate-db-loss.sh
│   ├── simulate-cpu-stress.sh
│   └── simulate-log-flood.sh
├── docker-compose.yml       # Optional local dev setup without k3s
└── .env.example             # Placeholder env vars for docker-compose
```

## Setup

1. Install k3s and Helm on the VM (or WSL2 Ubuntu with systemd):
   ```bash
   chmod +x scripts/*.sh tests/*.sh
   ./scripts/setup-k3s.sh
   export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
   ```

2. Deploy the observability stack and TaskPulse. No passwords are checked into the repo — pass them at deploy time:
   ```bash
   export POSTGRES_PASSWORD="<your-db-password>"
   export GRAFANA_ADMIN_PASSWORD="<your-grafana-password>"

   # Pull images from GHCR:
   ./scripts/deploy-all.sh registry

   # Or use images already imported into k3s containerd:
   ./scripts/deploy-all.sh local
   ```

   If you want to hit the app via Ingress (`http://taskpulse.local`), add your VM IP or `127.0.0.1` for `taskpulse.local` in `/etc/hosts`.

3. If you are on Windows PowerShell checking the WSL2 cluster:
   ```powershell
   wsl -d Ubuntu -u root -- k3s kubectl get pods -A
   ```

## Accessing the app and dashboards

Port-forwarding is the easiest way to open everything without opening firewall ports:

```bash
kubectl -n taskpulse port-forward svc/taskpulse-frontend 8080:8080
kubectl -n taskpulse port-forward svc/taskpulse-api 8000:8000
kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80
kubectl -n monitoring port-forward svc/monitoring-prometheus 9090:9090
kubectl -n monitoring port-forward svc/monitoring-alertmanager 9093:9093
kubectl -n monitoring port-forward svc/loki 3100:3100
```

- Frontend UI: `http://localhost:8080`
- API docs / health / metrics: `http://localhost:8000/docs`, `/readyz`, `/metrics`
- Grafana (`admin` / password from deploy): `http://localhost:3000`
- Prometheus targets & alerts: `http://localhost:9090/targets`, `http://localhost:9090/alerts`
- Alertmanager: `http://localhost:9093`

## Quick queries

**PromQL (Prometheus)**
```promql
taskpulse_db_up
sum by (status) (rate(taskpulse_http_requests_total[5m]))
taskpulse:http_latency_seconds:p95_5m
ALERTS{namespace="taskpulse"}
```

**LogQL (Grafana -> Explore -> Loki)**
```logql
{namespace="taskpulse", service="taskpulse-api"}
{namespace="taskpulse", service="taskpulse-api", level="ERROR"}
sum by (pod) (rate({namespace="taskpulse"}[1m]))
```

**PostgreSQL**
```bash
kubectl -n taskpulse exec -it statefulset/taskpulse-postgres -- psql -U taskpulse_user -d taskpulse -c "SELECT status, COUNT(*) FROM tasks GROUP BY status;"
```

## Running the failure simulations

You can seed sample tasks/traffic and run all four failure scenarios in one go:

```bash
./tests/run-all-simulations.sh
```

Or run them individually (add `--hold` if you want to leave the fault running while inspecting Grafana/Prometheus, and `--restore` to clean up):

```bash
./tests/simulate-db-loss.sh --auto-restore
./tests/simulate-crashloop.sh --auto-restore
./tests/simulate-cpu-stress.sh --auto-restore
./tests/simulate-log-flood.sh --auto-restore
```

From the live cluster run on Dec 31, 2026:
- **DB connectivity loss:** `TaskPulseDatabaseUnreachable` fired in 93s; recovered in 16s.
- **CrashLoopBackOff:** `PodCrashLooping` fired in 63s while the two healthy replicas kept serving traffic (`maxUnavailable: 0`); recovered in 14s.
- **CPU stress:** bounded 180s job triggered `PodHighCPUUsage` in 172s.
- **Log flood:** temporary pod emitted 5,000 JSON lines and Loki ingested all 5,000.

## CI/CD and secrets

- `ci.yml` runs on PRs and non-`main` branches: `ruff`, `pytest` (with `SKIP_DB_INIT=true` and a mocked repo), `helm lint`/`helm template`, a check that rendering fails without a DB password, Docker builds, and Trivy (`v0.36.0`).
- `cd.yml` runs on `main` and `release/**`: runs tests and chart lint, builds and pushes SHA-tagged images to `ghcr.io`, scans with Trivy using `GITHUB_TOKEN`, and deploys via `helm upgrade --install --atomic` followed by a smoke test against `/readyz` and `/healthz`.

If you want `cd.yml` to deploy directly to a reachable k3s cluster, add these under **Settings -> Secrets and variables -> Actions**:

- `KUBECONFIG_B64` — base64-encoded kubeconfig (`base64 -w0 /etc/rancher/k3s/k3s.yaml`)
- `POSTGRES_PASSWORD` — database password passed to Helm
- `APP_HOST` — optional Ingress hostname (defaults to `taskpulse.local`)

Without `KUBECONFIG_B64` and `POSTGRES_PASSWORD`, the deploy job logs a warning and skips live rollout cleanly. Run `52962503918` passed all jobs after updating `aquasecurity/trivy-action` from `0.28.0` to `v0.36.0` and passing GHCR credentials to Trivy.

## Teardown

```bash
./scripts/teardown.sh
# Remove k3s completely if you no longer need it:
sudo /usr/local/bin/k3s-uninstall.sh
```
