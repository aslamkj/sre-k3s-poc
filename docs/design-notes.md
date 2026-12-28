# Design Notes, Assumptions & Pre-Start Confirmation

## 1. Pre-Start Confirmation (per Evaluation Brief, Page 6)

| Item | Confirmed Choice |
| :--- | :--- |
| **Linux distribution & VM size** | Ubuntu 24.04.4 LTS (WSL2 with systemd) — 16 vCPUs, 7.6 GiB RAM, 954 GB free disk (exceeds required Ubuntu 22.04, 4 vCPUs, 4 GB RAM, 40+ GB disk). Scripts also support a clean standalone Ubuntu 22.04 LTS VM unchanged. |
| **Container registry** | GitHub Container Registry (`ghcr.io/<owner>/sre-k3s-poc-api` and `ghcr.io/<owner>/sre-k3s-poc-frontend`). |
| **Deviations from task** | 1. Running k3s locally inside WSL2 Ubuntu 24.04 (rather than a cloud VM) so the entire cluster and live failure drills are self-contained and zero-cost.<br>2. Grafana/Prometheus/Alertmanager/TaskPulse are documented with `kubectl port-forward` + Traefik Ingress host rules (`taskpulse.local`) instead of a public domain.<br>3. All other requirements (k3s, Helm, Postgres, GitHub Actions, Prometheus, Grafana, Loki, Promtail, 2+ failure simulations, RCAs, runbooks, security notes) are implemented as specified. |
| **Access required** | No reviewer IP whitelisting is needed for local/port-forward evaluation. If hosted on a cloud VM, allow inbound TCP `22` (SSH from CI/reviewer), `80`/`443` (Ingress), and optionally keep `3000`/`9090`/`3100` behind SSH tunnel or `kubectl port-forward`. |
| **Estimated final delivery date** | **Dec 29, 2026, 7:00 PM GMT+5:30** (2-day timeline matching the evaluation brief). |

## 2. Key Architectural Decisions

1. **FastAPI + Nginx + PostgreSQL ("TaskPulse")**
   - Small, realistic 3-tier app with real database persistence, clear failure modes (bad `DATABASE_URL` → `CrashLoopBackOff`, DB outage → `503` + `/readyz` fail + `taskpulse_db_up=0`), native Prometheus metrics, and structured JSON logs.
2. **Traefik (k3s built-in Ingress)**
   - Avoids duplicating an extra ingress controller on a memory-constrained single-node VM while still supporting `ingress.className: nginx` via Helm values.
3. **SingleBinary Loki + Filesystem Storage + Promtail**
   - Keeps memory consumption under ~300 MiB for logging (versus microservice Loki needing multiple pods and object storage), with 72h retention and per-stream rate limits to protect disk during log floods.
4. **Helm Secret Guard + Zero Committed Secrets**
   - Helm template explicitly refuses to render if no DB password or `existingSecret` is supplied, ensuring secrets cannot accidentally be committed in `values.yaml`.
5. **Tuned `kube-prometheus-stack` for Single-Node k3s**
   - Disables separate `kubeControllerManager`, `kubeEtcd`, `kubeScheduler`, and `kubeProxy` scrape jobs (which k3s bundles internally and exposes differently) to eliminate false-positive `TargetDown` alerts.
   - Uses `serviceMonitorSelectorNilUsesHelmValues: false` and `ruleSelectorNilUsesHelmValues: false` so app charts and standalone alert rules are discovered automatically.
6. **Deterministic Failure Simulation Scripts**
   - Each drill in `tests/` captures raw evidence (`pods.txt`, `prometheus-alerts.json`, `loki-logs.json`, `summary.json` with exact TTD) and cleanly restores state via `--restore` or auto-restore mode.
