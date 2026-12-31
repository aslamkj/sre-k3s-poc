# TaskPulse — k3s SRE Internal Evaluation PoC

**Candidate:** Aslam K J  
**Evaluation Date:** Monday, December 28, 2026  
**Estimated Final Delivery:** **December 29, 2026, 7:00 PM GMT+5:30**  
**Contact / Evaluator:** Rahul Devakumar (`hr@nerdience.com`)

A complete, reproducible SRE Proof of Concept deploying a containerized 3-tier microservice (**TaskPulse**) onto single-node **k3s**, automated with **GitHub Actions CI/CD** (pushing to **GHCR** and deploying via **Helm**), monitored with **Prometheus / Alertmanager / Grafana / Loki / Promtail**, and validated with scripted failure simulations, real alert/log evidence, 5-Why RCAs, runbooks, and security notes.

---

## Architecture

```mermaid
flowchart LR
    User["User / Reviewer"] -->|"HTTP :80 or port-forward"| Ingress["Traefik Ingress (k3s)"]
    Ingress -->|"/"| FE["TaskPulse Frontend (Nginx, non-root)"]
    Ingress -->|"/api/*"| API["TaskPulse API (FastAPI, non-root)"]
    FE -->|"/api/* proxy"| API
    API -->|"TCP :5432 (NetworkPolicy)"| DB["PostgreSQL 16 (StatefulSet + PVC)"]

    API -.->|"/metrics (15s)"| Prom["Prometheus"]
    Prom --> AM["Alertmanager"]
    Prom --> Graf["Grafana (2 Dashboards)"]
    K8s["Node Exporter / kube-state-metrics"] -.-> Prom

    API -.->|"JSON stdout"| PT["Promtail (DaemonSet)"]
    FE -.->|"JSON stdout"| PT
    PT --> Loki["Loki (SingleBinary, 72h)"]
    Loki --> Graf

    GHA["GitHub Actions (CI/CD)"] -->|"Build, Scan, Push"| GHCR["ghcr.io"]
    GHA -->|"helm upgrade --atomic"| k3s["k3s Cluster"]
```

---

## Pre-Start Confirmation & Delivery Info

| Item | Details |
| :--- | :--- |
| **Linux Distro & VM Size** | Ubuntu 24.04.4 LTS (WSL2 with systemd) — 16 vCPUs, 7.6 GiB RAM, 954 GB disk free. Scripts also run unchanged on a standalone Ubuntu 22.04 LTS VM (4 vCPUs, 4 GB RAM, 40+ GB disk). |
| **Container Registry** | GitHub Container Registry (`ghcr.io/<owner>/sre-k3s-poc-api` and `ghcr.io/<owner>/sre-k3s-poc-frontend`). |
| **Assumptions / Deviations** | Local k3s on WSL2 Ubuntu is used instead of a cloud VM (zero cost, reproducible). Access is documented via `kubectl port-forward` and Traefik Ingress (`taskpulse.local`). No external IP whitelisting required for local review. |
| **Estimated Delivery** | **Dec 29, 2026, 7:00 PM GMT+5:30** (aligned with the 2-day evaluation window; no blockers). |

See [docs/design-notes.md](docs/design-notes.md) for full architectural decisions and trade-offs.

---

## Repository Structure

```text
sre-k3s-poc/
├── .github/workflows/
│   ├── ci.yml                      # pytest, ruff, Helm lint, secret guard, Trivy scan
│   └── cd.yml                      # Build & push to GHCR, Trivy scan, Helm deploy + smoke test
├── charts/taskpulse/               # Production-grade Helm chart (no hard-coded secrets)
│   ├── Chart.yaml
│   ├── values.yaml
│   ├── values-staging.yaml
│   └── templates/                  # Deployments, StatefulSet, Services, ConfigMap, Secret, Ingress,
│                                   # NetworkPolicy, PDB, HPA, ServiceAccount, ServiceMonitor
├── observability/
│   ├── prometheus/
│   │   ├── values.yaml             # kube-prometheus-stack values tuned for single-node k3s
│   │   ├── alerts.yaml             # PrometheusRule alerts (CrashLoop, NotReady>5m, CPU, Mem, DB, Loki)
│   │   ├── recording-rules.yaml    # Recording rules (req rate, error ratio, p95, namespace CPU/mem)
│   │   └── prometheus-scrape-config.yaml
│   ├── loki/
│   │   ├── loki-values.yaml        # SingleBinary Loki with 72h retention
│   │   └── promtail-values.yaml    # DaemonSet Promtail with JSON log parsing
│   └── grafana/
│       ├── dashboards/
│       │   ├── service-health.json # App health, latency, error ratio, DB, Loki logs
│       │   └── cluster-metrics.json# Node CPU/mem/disk, pod metrics, restarts, log rate
│       └── README.md               # Import & provisioning guide
├── services/
│   ├── api/                        # FastAPI + psycopg + prometheus-client + JSON logs + Dockerfile + tests
│   └── frontend/                   # Nginx + static UI + Dockerfile
├── scripts/
│   ├── setup-k3s.sh                # Provision k3s, Helm, jq on Ubuntu 22.04/24.04
│   ├── deploy-all.sh               # Deploy observability stack + dashboards + TaskPulse
│   ├── seed-traffic.sh             # Seed realistic SRE tasks & HTTP traffic for live metrics
│   ├── build-complete-pdf.py       # Generate complete PDF guide with every source file & diagram
│   └── teardown.sh                 # Remove Helm releases and namespaces
├── tests/
│   ├── verify-observability.sh     # Live check: Prometheus targets/rules, Loki, Grafana
│   ├── run-all-simulations.sh      # Run traffic seeding + all 4 failure drills end-to-end
│   ├── simulate-crashloop.sh       # Scenario 1: Corrupt DATABASE_URL -> CrashLoopBackOff
│   ├── simulate-db-loss.sh         # Scenario 2: NetworkPolicy + DB outage -> 503 & alert
│   ├── simulate-cpu-stress.sh      # Scenario 3: Bounded CPU stress job -> PodHighCPUUsage
│   └── simulate-log-flood.sh       # Scenario 4: Log burst (5,000 JSON lines) for Loki validation
├── docs/
│   ├── data-queries.md             # Copy-paste PromQL, LogQL & PostgreSQL SQL queries
│   ├── rca-001-crashloopbackoff.md # 5-Why RCA + timeline + live evidence
│   ├── rca-002-db-connectivity-loss.md
│   ├── runbooks.md                 # Common incident playbooks
│   ├── security-notes.md           # Secrets, RBAC, NetworkPolicy, Trivy, TLS notes
│   ├── design-notes.md             # Pre-start confirmation & architectural rationale
│   ├── presentation-outline.md     # 15-minute demo script
│   ├── verification-status.md      # Live cluster verification log
│   ├── TaskPulse-SRE-Complete-Guide.pdf # Full guide + SVG diagram + every line of code
│   └── evidence/                   # Raw Prometheus/Loki/kubectl outputs from live drills
├── docker-compose.yml              # Optional local Compose dev stack
└── .env.example                    # Template for local env vars (no real secrets)
```

---

## Quick Start (Ubuntu 22.04 / 24.04 VM or WSL2 with systemd)

### 1. Provision k3s & Helm
```bash
chmod +x scripts/*.sh tests/*.sh
./scripts/setup-k3s.sh
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
```

### 2. Deploy Observability Stack + TaskPulse
Set secrets via environment variables (never committed to Git):
```bash
export POSTGRES_PASSWORD="<strong-random-password>"
export GRAFANA_ADMIN_PASSWORD="<strong-admin-password>"

# Pull images from GHCR (default):
./scripts/deploy-all.sh registry

# OR deploy pre-imported local images (air-gapped / pre-push testing):
./scripts/deploy-all.sh local
```

> **Note:** To use Ingress by hostname, map the VM IP (or `127.0.0.1`) to `taskpulse.local` in `/etc/hosts` and open `http://taskpulse.local`.

---

## Viewing the App & Observability Dashboards

Use `kubectl port-forward` (recommended when no public DNS/firewall rules are configured):

```bash
# TaskPulse UI (proxies /api/* to FastAPI)
kubectl -n taskpulse port-forward svc/taskpulse-frontend 8080:8080

# TaskPulse API direct (health, docs, metrics)
kubectl -n taskpulse port-forward svc/taskpulse-api 8000:8000

# Grafana (user: admin / password from deploy output)
kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80

# Prometheus (Targets, Rules, Alerts, Graph)
kubectl -n monitoring port-forward svc/monitoring-prometheus 9090:9090

# Alertmanager
kubectl -n monitoring port-forward svc/monitoring-alertmanager 9093:9093

# Loki HTTP API
kubectl -n monitoring port-forward svc/loki 3100:3100
```

| Endpoint | Purpose |
| :--- | :--- |
| `http://localhost:8080` | TaskPulse web frontend |
| `http://localhost:8000/readyz` | Readiness probe (verifies PostgreSQL connectivity) |
| `http://localhost:8000/metrics` | Prometheus metrics (`taskpulse_*`) |
| `http://localhost:3000` | Grafana (**TaskPulse — Service Health & SLO** & **k3s Cluster & Workload Metrics**) |
| `http://localhost:9090/alerts` | Active Prometheus alerting rules (`PodCrashLooping`, `TaskPulseDatabaseUnreachable`, etc.) |

Sample Loki LogQL queries in **Grafana → Explore → Loki**:
```logql
{namespace="taskpulse", service="taskpulse-api"}
{namespace="taskpulse", service="taskpulse-api", level="ERROR"}
sum by (pod) (rate({namespace="taskpulse"}[1m]))
```

---

## Data Queries (PromQL · LogQL · PostgreSQL SQL)

See [docs/data-queries.md](docs/data-queries.md) for copy-paste queries across Prometheus, Loki, and PostgreSQL. Populate fresh live data anytime with:

```bash
./scripts/seed-traffic.sh
```

## Running Failure Simulations

Run **all 4 scenarios** + traffic seeding in one command, or run each individually:

```bash
# Seed data + run all 4 failure drills and print consolidated summaries
./tests/run-all-simulations.sh
```

Each script injects a controlled failure, records timestamps & time-to-detection (TTD), saves Prometheus alerts and Loki logs under `docs/evidence/`, and cleanly restores the cluster:

```bash
# Scenario 1: Pod CrashLoopBackOff (corrupt startup DATABASE_URL)
./tests/simulate-crashloop.sh --auto-restore

# Scenario 2: Database Connectivity Loss (NetworkPolicy + DB scale-down)
./tests/simulate-db-loss.sh --auto-restore

# Scenario 3: CPU Stress Job (bounded 180s -> PodHighCPUUsage)
./tests/simulate-cpu-stress.sh --auto-restore

# Scenario 4: Log Flood (5,000 JSON lines for Loki validation)
./tests/simulate-log-flood.sh --auto-restore
```

## Complete PDF Guide (Every Source File + Connection Diagram)

Generate the full PDF guide containing the inline SVG architecture diagram, end-to-end connection matrix, data flows, PromQL/LogQL/SQL queries, live simulation evidence, RCAs, runbooks, and every source file with syntax highlighting:

```bash
python scripts/build-complete-pdf.py
# Output: docs/TaskPulse-SRE-Complete-Guide.pdf
```

RCAs and postmortems (5-Why methodology, timeline, corrective actions, owners):
- [docs/rca-001-crashloopbackoff.md](docs/rca-001-crashloopbackoff.md)
- [docs/rca-002-db-connectivity-loss.md](docs/rca-002-db-connectivity-loss.md)

---

## GitHub Actions CI/CD Secrets Setup

Configure these secrets in **GitHub Repository → Settings → Secrets and variables → Actions**:

| Secret | Description |
| :--- | :--- |
| `KUBECONFIG_B64` | Base64-encoded kubeconfig for the target k3s cluster (`base64 -w0 /etc/rancher/k3s/k3s.yaml`). |
| `POSTGRES_PASSWORD` | PostgreSQL password injected at Helm deploy time. |
| `APP_HOST` | *(Optional)* Ingress hostname (defaults to `taskpulse.local`). |

Image pushes to `ghcr.io` authenticate automatically with `GITHUB_TOKEN` (`packages: write`).

---

## Teardown

```bash
./scripts/teardown.sh
# Optional: remove k3s completely on the VM
sudo /usr/local/bin/k3s-uninstall.sh
```

---

## Acceptance Criteria Checklist

- [ ] k3s cluster provisioned, running, and application reachable via Service/Ingress. Latest live API check returned no endpoints.
- [x] Helm chart with Deployments, StatefulSet, Services, ConfigMaps, Secrets (guarded), Ingress, NetworkPolicy, PDB, HPA, resource requests/limits, and liveness/readiness/startup probes.
- [ ] GitHub Actions CI and CD successful. A reported workflow run stopped before tests; a successful deployment run remains unverified.
- [x] Prometheus, Alertmanager, Grafana (2 JSON-exported dashboards), Loki, and Promtail configured with alerting & recording rules.
- [x] Multiple failure simulations executed and documented with RCAs (5-Why, timeline, corrective actions, owners) and real captured evidence.
- [x] No secrets or hard-coded credentials stored in Git.
- [x] Security notes covering NetworkPolicies, RBAC, non-root containers, Trivy scanning, and TLS.

See [the verification status](docs/verification-status.md) for the latest observed results and limitations.
