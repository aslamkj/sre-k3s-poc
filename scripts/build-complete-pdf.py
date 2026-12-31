#!/usr/bin/env python3
"""
Generate a comprehensive, print-ready PDF guide for TaskPulse (SRE k3s PoC):
  - Inline SVG Architecture & End-to-End Connection Diagram
  - How every component connects (ports, labels, selectors, ConfigMaps, Secrets, NetworkPolicy)
  - Data flow walkthroughs (Request, Metrics/Alerts, Logs, CI/CD)
  - Live Data Queries Reference (PromQL, LogQL, PostgreSQL SQL)
  - Live Failure Simulation Summaries & Evidence (auto-loaded from docs/evidence/*)
  - RCAs, Runbooks, Security Notes, Design Notes
  - COMPLETE source code for EVERY project file (with Pygments syntax highlighting
    and a per-file "Role & Connections" explanation box)

Uses Microsoft Edge or Google Chrome headless --print-to-pdf.
"""

from __future__ import annotations

import html
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import (
    BashLexer,
    CssLexer,
    DockerLexer,
    HtmlLexer,
    JavascriptLexer,
    JsonLexer,
    NginxConfLexer,
    PythonLexer,
    TextLexer,
    YamlLexer,
    get_lexer_for_filename,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_HTML = REPO_ROOT / "docs" / "TaskPulse-SRE-Complete-Guide.html"
OUT_PDF = REPO_ROOT / "docs" / "TaskPulse-SRE-Complete-Guide.pdf"

# Explicit per-file explanations: (role, connects_to)
FILE_EXPLANATIONS: dict[str, tuple[str, str]] = {
    ".env.example": (
        "Template listing local Docker Compose environment variables with safe placeholder values (no real secrets).",
        "Copied manually to .env (gitignored) for docker-compose.yml.",
    ),
    ".gitignore": (
        "Prevents secrets (.env, kubeconfig*, *.secret), Python caches, and temporary Helm packages from being committed.",
        "Applies repository-wide to Git.",
    ),
    ".gitattributes": (
        "Forces LF line endings across shell scripts, YAML, Python, Dockerfiles, and web assets so Windows edits run cleanly in Linux/WSL2.",
        "Applies repository-wide to Git checkouts and CI.",
    ),
    "docker-compose.yml": (
        "Optional local development stack running PostgreSQL 16, TaskPulse API, and TaskPulse Frontend without Kubernetes.",
        "Uses services/api/Dockerfile, services/frontend/Dockerfile, and .env variables.",
    ),
    "services/api/requirements.txt": (
        "Pinned Python dependencies for FastAPI, Uvicorn, psycopg (PostgreSQL driver), Pydantic, Prometheus client, httpx, and pytest.",
        "Installed during services/api/Dockerfile build and in GitHub Actions CI/CD.",
    ),
    "services/api/app.py": (
        "Core FastAPI backend microservice: structured JSON logging to stdout, strict DATABASE_URL validation, PostgreSQL CRUD repo, /healthz, /readyz, /metrics, and /api/* endpoints.",
        "Connects to PostgreSQL on TCP/5432 via DB_HOST/DB_USER/DB_PASSWORD (or DATABASE_URL); scraped by Prometheus on /metrics:8000; stdout logs collected by Promtail -> Loki; proxied by Nginx frontend.",
    ),
    "services/api/Dockerfile": (
        "Multi-stage python:3.12-slim container build running as non-root UID 10001 (appuser) on port 8000.",
        "Built by CI/CD (pushed to ghcr.io) and run by charts/taskpulse/templates/api-deployment.yaml.",
    ),
    "services/api/.dockerignore": (
        "Excludes tests, caches, and .env from the API container build context.",
        "Used when building services/api/Dockerfile.",
    ),
    "services/api/tests/test_api.py": (
        "7 pytest unit tests covering /healthz, /readyz (healthy/unhealthy), /metrics, full task CRUD, DB error 503 handling, and invalid DATABASE_URL validation.",
        "Executed in .github/workflows/ci.yml and cd.yml using a mocked repository.",
    ),
    "services/frontend/index.html": (
        "TaskPulse web dashboard UI displaying live API/DB/Pod health badges, KPI cards, task creation form, filterable queue, and footer observability links.",
        "Served by Nginx; loads styles.css and app.js; interacts with /api/*.",
    ),
    "services/frontend/styles.css": (
        "Dark-slate responsive stylesheet for the TaskPulse operations dashboard.",
        "Loaded by services/frontend/index.html.",
    ),
    "services/frontend/app.js": (
        "Client-side JS polling /api/info, /api/tasks, and /api/stats, measuring browser->API latency, and handling create/toggle/delete actions.",
        "Calls relative /api/* paths proxied by Nginx to http://taskpulse-api:8000.",
    ),
    "services/frontend/nginx.conf": (
        "Unprivileged Nginx config (port 8080, PID in /tmp) emitting JSON access logs, serving /healthz and static assets, and proxying /api/ to taskpulse-api:8000.",
        "Baked into frontend image (and overridden via ConfigMap in k3s Helm chart); proxies to Kubernetes Service taskpulse-api.",
    ),
    "services/frontend/Dockerfile": (
        "Minimal nginx:1.27-alpine build running as non-root user nginx on port 8080.",
        "Built by CI/CD (pushed to ghcr.io) and deployed via charts/taskpulse/templates/frontend-deployment.yaml.",
    ),
    "services/frontend/.dockerignore": (
        "Excludes markdown/OS files from the frontend image build context.",
        "Used when building services/frontend/Dockerfile.",
    ),
    "charts/taskpulse/Chart.yaml": (
        "Helm chart metadata (name: taskpulse, chart version 1.0.0, appVersion 1.0.0).",
        "Root descriptor for all templates under charts/taskpulse/templates/.",
    ),
    "charts/taskpulse/values.yaml": (
        "Default Helm configuration for replicas, GHCR images, resources, probes, Postgres (empty password guard), Traefik Ingress, NetworkPolicy, ServiceMonitor, and security contexts.",
        "Read by every template in charts/taskpulse/templates/; overridden in CI/CD or scripts/deploy-all.sh.",
    ),
    "charts/taskpulse/values-staging.yaml": (
        "Lightweight override profile reducing replicas, PVC size, and CPU/RAM requests for constrained nodes.",
        "Optional override passed via -f charts/taskpulse/values-staging.yaml.",
    ),
    "charts/taskpulse/templates/_helpers.tpl": (
        "Reusable Helm template helpers for consistent naming, labels, selectorLabels, ServiceAccount, and Postgres host/secret names.",
        "Included across all Kubernetes manifests in charts/taskpulse/templates/.",
    ),
    "charts/taskpulse/templates/serviceaccount.yaml": (
        "Creates a dedicated least-privilege ServiceAccount with automountServiceAccountToken: false.",
        "Referenced by api-deployment, frontend-deployment, and postgres-statefulset.",
    ),
    "charts/taskpulse/templates/configmap.yaml": (
        "Defines taskpulse-api-config (non-secret app/DB env vars) and taskpulse-frontend-nginx (Nginx reverse proxy config).",
        "Mounted/envFrom into api-deployment and frontend-deployment; checksum/config annotation triggers rolling restarts on change.",
    ),
    "charts/taskpulse/templates/secret.yaml": (
        "Creates taskpulse-postgres-secret with Helm required guard (fails if password missing) and helm.sh/resource-policy: keep annotation to prevent accidental pruning.",
        "Referenced via secretKeyRef by both postgres-statefulset (POSTGRES_PASSWORD) and api-deployment (DB_PASSWORD).",
    ),
    "charts/taskpulse/templates/postgres-statefulset.yaml": (
        "Single-replica PostgreSQL 16 StatefulSet with 2Gi PVC (local-path RWO), fsGroup 70, and pg_isready startup/readiness/liveness probes.",
        "Reads password from taskpulse-postgres-secret; exposed by postgres-service; protected by networkpolicy.yaml.",
    ),
    "charts/taskpulse/templates/postgres-service.yaml": (
        "ClusterIP Service (taskpulse-postgres:5432) exposing PostgreSQL inside the taskpulse namespace.",
        "Used as DB_HOST in taskpulse-api-config.",
    ),
    "charts/taskpulse/templates/api-deployment.yaml": (
        "2-replica FastAPI Deployment with RollingUpdate (maxUnavailable: 0, maxSurge: 1), non-root securityContext, resource limits, and HTTP /healthz & /readyz probes.",
        "Reads ConfigMap taskpulse-api-config + Secret taskpulse-postgres-secret; fronted by api-service; scraped via ServiceMonitor.",
    ),
    "charts/taskpulse/templates/api-service.yaml": (
        "ClusterIP Service (taskpulse-api:8000) carrying taskpulse.selectorLabels so both Ingress and ServiceMonitor match cleanly.",
        "Targets api-deployment pods; matched by ingress.yaml, frontend nginx.conf, and servicemonitor.yaml.",
    ),
    "charts/taskpulse/templates/api-pdb.yaml": (
        "PodDisruptionBudget ensuring at least 1 healthy API replica remains available during voluntary node drains.",
        "Selects api-deployment pods.",
    ),
    "charts/taskpulse/templates/api-hpa.yaml": (
        "Optional HorizontalPodAutoscaler (disabled by default) scaling API replicas between 2 and 5 at 70% CPU.",
        "Targets Deployment/taskpulse-api using k3s metrics-server.",
    ),
    "charts/taskpulse/templates/frontend-deployment.yaml": (
        "2-replica Nginx Deployment running as UID/GID 101 with zero-downtime rolling updates and /healthz probes.",
        "Mounts nginx.conf from taskpulse-frontend-nginx ConfigMap; exposed by frontend-service.",
    ),
    "charts/taskpulse/templates/frontend-service.yaml": (
        "ClusterIP Service (taskpulse-frontend:8080) exposing the web dashboard internally.",
        "Targeted by Traefik Ingress (/) and kubectl port-forward.",
    ),
    "charts/taskpulse/templates/ingress.yaml": (
        "Traefik Ingress routing taskpulse.local/api -> taskpulse-api:8000 and taskpulse.local/ -> taskpulse-frontend:8080.",
        "Connects external HTTP traffic on k3s port 80 into ClusterIP services.",
    ),
    "charts/taskpulse/templates/networkpolicy.yaml": (
        "Zero-trust DB ingress segmentation allowing TCP/5432 into PostgreSQL ONLY from pods labeled component=api.",
        "Protects taskpulse-postgres-0; frontend and arbitrary pods cannot reach Postgres.",
    ),
    "charts/taskpulse/templates/servicemonitor.yaml": (
        "Prometheus Operator ServiceMonitor instructing Prometheus to scrape taskpulse-api /metrics every 15s.",
        "Matches api-service via selectorLabels; discovered automatically by monitoring-prometheus.",
    ),
    "charts/taskpulse/templates/NOTES.txt": (
        "Post-install instructions printed by Helm showing Ingress URL, port-forward commands, and smoke tests.",
        "Displayed by helm install / upgrade.",
    ),
    ".github/workflows/ci.yml": (
        "Pull-request CI workflow running ruff lint, pytest unit tests, Helm lint & secret-guard test, Docker build, and Trivy vulnerability scan.",
        "Validates services/api, services/frontend, and charts/taskpulse before merge.",
    ),
    ".github/workflows/cd.yml": (
        "Main/release branch CD pipeline: tests -> builds & pushes API/Frontend images to ghcr.io -> Trivy scan -> atomic Helm deploy to k3s -> rollout & curl smoke test.",
        "Uses GITHUB_TOKEN for GHCR plus KUBECONFIG_B64 and POSTGRES_PASSWORD GitHub Secrets for cluster deploy.",
    ),
    "observability/prometheus/values.yaml": (
        "kube-prometheus-stack Helm values tuned for single-node k3s: disables unused control-plane jobs, auto-discovers cross-namespace ServiceMonitors/Rules, provisions Loki datasource and dashboard sidecar.",
        "Deployed by scripts/deploy-all.sh into namespace monitoring.",
    ),
    "observability/prometheus/alerts.yaml": (
        "10 PrometheusRule alerts across pod health (CrashLoop, NotReady>5m, CPU, Mem), service SLO (API down, DB unreachable w/ StatefulSet fallback, 5xx rate, p95 latency), and infra/logging (Disk, Loki rate).",
        "Loaded by monitoring-prometheus; evaluated every 15s/30s; routed to Alertmanager.",
    ),
    "observability/prometheus/recording-rules.yaml": (
        "6 pre-computed recording rules for request rate, status breakdown, 5xx error ratio, p95 latency, and namespace CPU/memory.",
        "Referenced by alerts.yaml and Grafana dashboards for fast queries.",
    ),
    "observability/prometheus/prometheus-scrape-config.yaml": (
        "Portable reference static prometheus.yml showing equivalent scrape jobs for API, node-exporter, kube-state-metrics, Loki, and Promtail.",
        "Documentation companion to ServiceMonitor CRDs.",
    ),
    "observability/loki/loki-values.yaml": (
        "SingleBinary Loki 3.x config using local TSDB filesystem storage (2Gi PVC), 72h retention, compaction, and ingestion/stream rate limits.",
        "Receives logs on :3100/loki/api/v1/push from Promtail; queried by Grafana.",
    ),
    "observability/loki/promtail-values.yaml": (
        "Promtail DaemonSet reading k3s CRI logs (/var/log/pods), extracting JSON fields (level, service, status, error), promoting labels, and pushing to Loki.",
        "Ships logs to http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/push; scraped by Prometheus.",
    ),
    "observability/grafana/dashboards/service-health.json": (
        "Importable/provisioned Grafana dashboard JSON: DB status, req/s, 5xx ratio, p95, task counts, latency percentiles, DB query latency, restarts, and live Loki logs.",
        "Loaded via ConfigMap label grafana_dashboard=1; uses Prometheus + Loki datasources.",
    ),
    "observability/grafana/dashboards/cluster-metrics.json": (
        "Importable/provisioned Grafana dashboard JSON: node CPU/mem/disk gauges, firing alerts count, per-pod CPU/mem, namespace recording rule, Loki ingestion rate, and CrashLoop table.",
        "Loaded via ConfigMap label grafana_dashboard=1; uses Prometheus datasource.",
    ),
    "observability/grafana/README.md": (
        "Instructions for both automatic ConfigMap sidecar provisioning and manual JSON import into Grafana UI.",
        "Documents dashboards/ JSON files.",
    ),
    "scripts/setup-k3s.sh": (
        "Installs prerequisites, applies WSL2 shared mount fix (mount --make-rshared /), provisions k3s + Helm 3, and waits for node Ready.",
        "Bootstrap script for Ubuntu 22.04/24.04 VM or WSL2.",
    ),
    "scripts/deploy-all.sh": (
        "End-to-end installer deploying kube-prometheus-stack, Loki, Promtail, alert/recording rules, Grafana dashboard ConfigMaps, and TaskPulse Helm chart.",
        "Orchestrates observability/* and charts/taskpulse/* using env-supplied secrets.",
    ),
    "scripts/seed-traffic.sh": (
        "Creates 6 realistic SRE tasks (marks 2 done), drives read/health traffic across frontend and API, triggers 1 intentional 404, and prints live DB stats.",
        "Populates PostgreSQL, Prometheus metrics/histograms, Grafana panels, and Loki logs.",
    ),
    "scripts/teardown.sh": (
        "Uninstalls Helm releases and deletes taskpulse and monitoring namespaces cleanly.",
        "Reverse of scripts/deploy-all.sh.",
    ),
    "tests/verify-observability.sh": (
        "Checks live Prometheus scrape targets, custom taskpulse.* rule groups, taskpulse_db_up gauge, Loki log streams, Grafana health, and dashboard ConfigMaps.",
        "Connects via temporary port-forwards (19090, 13100, 13000).",
    ),
    "tests/simulate-crashloop.sh": (
        "Injects corrupt DATABASE_URL into ConfigMap, restarts API deployment, observes CrashLoopBackOff, polls PodCrashLooping firing alert, saves evidence, and auto-restores.",
        "Writes to docs/evidence/crashloop/.",
    ),
    "tests/simulate-db-loss.sh": (
        "Applies deny-all NetworkPolicy to Postgres and scales StatefulSet to 0, drives failing /api/tasks & /readyz traffic, polls TaskPulseDatabaseUnreachable, saves evidence, and restores.",
        "Writes to docs/evidence/db-loss/.",
    ),
    "tests/simulate-cpu-stress.sh": (
        "Launches a bounded 180s CPU-burn Kubernetes Job (limit 200m) to trigger PodHighCPUUsage, captures CPU metrics/top output, saves evidence, and cleans up.",
        "Writes to docs/evidence/cpu-stress/.",
    ),
    "tests/simulate-log-flood.sh": (
        "Runs a synthetic pod emitting 5,000 JSON log lines to validate Promtail->Loki ingestion count & rate metrics, saves evidence, and cleans up.",
        "Writes to docs/evidence/log-flood/.",
    ),
    "tests/run-all-simulations.sh": (
        "Master runner executing seed-traffic.sh followed by all 4 failure simulation drills and printing consolidated evidence summaries.",
        "Calls scripts/seed-traffic.sh and tests/simulate-*.sh.",
    ),
    "scripts/build-complete-pdf.py": (
        "This PDF generator: builds an HTML guide with inline SVG diagram, live evidence tables, docs, and Pygments-highlighted source code, then prints via headless Edge/Chrome.",
        "Outputs docs/TaskPulse-SRE-Complete-Guide.pdf.",
    ),
}

ORDERED_CODE_SECTIONS: list[tuple[str, list[str]]] = [
    ("Application — FastAPI Backend", [
        "services/api/requirements.txt",
        "services/api/app.py",
        "services/api/Dockerfile",
        "services/api/.dockerignore",
        "services/api/tests/test_api.py",
    ]),
    ("Application — Nginx Frontend", [
        "services/frontend/index.html",
        "services/frontend/styles.css",
        "services/frontend/app.js",
        "services/frontend/nginx.conf",
        "services/frontend/Dockerfile",
        "services/frontend/.dockerignore",
    ]),
    ("Repository Config & Local Dev", [
        ".env.example",
        ".gitignore",
        ".gitattributes",
        "docker-compose.yml",
    ]),
    ("Kubernetes Helm Chart (charts/taskpulse)", [
        "charts/taskpulse/Chart.yaml",
        "charts/taskpulse/values.yaml",
        "charts/taskpulse/values-staging.yaml",
        "charts/taskpulse/templates/_helpers.tpl",
        "charts/taskpulse/templates/serviceaccount.yaml",
        "charts/taskpulse/templates/configmap.yaml",
        "charts/taskpulse/templates/secret.yaml",
        "charts/taskpulse/templates/postgres-statefulset.yaml",
        "charts/taskpulse/templates/postgres-service.yaml",
        "charts/taskpulse/templates/api-deployment.yaml",
        "charts/taskpulse/templates/api-service.yaml",
        "charts/taskpulse/templates/api-pdb.yaml",
        "charts/taskpulse/templates/api-hpa.yaml",
        "charts/taskpulse/templates/frontend-deployment.yaml",
        "charts/taskpulse/templates/frontend-service.yaml",
        "charts/taskpulse/templates/ingress.yaml",
        "charts/taskpulse/templates/networkpolicy.yaml",
        "charts/taskpulse/templates/servicemonitor.yaml",
        "charts/taskpulse/templates/NOTES.txt",
    ]),
    ("CI/CD Pipelines (GitHub Actions)", [
        ".github/workflows/ci.yml",
        ".github/workflows/cd.yml",
    ]),
    ("Observability Stack (Prometheus, Loki, Promtail, Grafana)", [
        "observability/prometheus/values.yaml",
        "observability/prometheus/alerts.yaml",
        "observability/prometheus/recording-rules.yaml",
        "observability/prometheus/prometheus-scrape-config.yaml",
        "observability/loki/loki-values.yaml",
        "observability/loki/promtail-values.yaml",
        "observability/grafana/dashboards/service-health.json",
        "observability/grafana/dashboards/cluster-metrics.json",
        "observability/grafana/README.md",
    ]),
    ("Automation & Traffic Seeding Scripts", [
        "scripts/setup-k3s.sh",
        "scripts/deploy-all.sh",
        "scripts/seed-traffic.sh",
        "scripts/teardown.sh",
        "scripts/build-complete-pdf.py",
    ]),
    ("Verification & Failure Simulation Scripts", [
        "tests/verify-observability.sh",
        "tests/run-all-simulations.sh",
        "tests/simulate-db-loss.sh",
        "tests/simulate-crashloop.sh",
        "tests/simulate-cpu-stress.sh",
        "tests/simulate-log-flood.sh",
    ]),
]

DOC_FILES = [
    ("Data Queries Reference (PromQL, LogQL, SQL)", "docs/data-queries.md"),
    ("RCA-001: Pod CrashLoopBackOff", "docs/rca-001-crashloopbackoff.md"),
    ("RCA-002: Database Connectivity Loss", "docs/rca-002-db-connectivity-loss.md"),
    ("Incident Runbooks & Playbooks", "docs/runbooks.md"),
    ("Security Notes & Secrets Handling", "docs/security-notes.md"),
    ("Design Notes & Pre-Start Confirmation", "docs/design-notes.md"),
    ("15-Minute Demo & Presentation Outline", "docs/presentation-outline.md"),
    ("Verification Status Log", "docs/verification-status.md"),
]


def choose_lexer(rel_path: str):
    name = Path(rel_path).name
    if name.startswith("Dockerfile"):
        return DockerLexer()
    if name.endswith((".yml", ".yaml", ".tpl")):
        return YamlLexer()
    if name.endswith(".py"):
        return PythonLexer()
    if name.endswith(".sh"):
        return BashLexer()
    if name.endswith(".js"):
        return JavascriptLexer()
    if name.endswith(".css"):
        return CssLexer()
    if name.endswith(".html"):
        return HtmlLexer()
    if name.endswith(".json"):
        return JsonLexer()
    if name.endswith(".conf"):
        return NginxConfLexer()
    try:
        return get_lexer_for_filename(name)
    except Exception:
        return TextLexer()


def render_md_basic(md_text: str) -> str:
    """Clean lightweight Markdown -> HTML renderer (headings, tables, code blocks, lists, inline code, bold)."""
    lines = md_text.splitlines()
    out: list[str] = []
    in_code = False
    code_lang = ""
    code_buf: list[str] = []
    in_list = False
    in_table = False

    def close_list():
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    def close_table():
        nonlocal in_table
        if in_table:
            out.append("</tbody></table>")
            in_table = False

    def fmt_inline(s: str) -> str:
        import re
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", s)
        return s

    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            if in_code:
                joined = "\n".join(code_buf)
                lexer = TextLexer()
                if code_lang in ("bash", "sh", "shell", "powershell"):
                    lexer = BashLexer()
                elif code_lang in ("yaml", "yml"):
                    lexer = YamlLexer()
                elif code_lang == "json":
                    lexer = JsonLexer()
                elif code_lang == "python":
                    lexer = PythonLexer()
                out.append(highlight(joined, lexer, HtmlFormatter(nowrap=False, cssclass="codehilite")))
                code_buf = []
                in_code = False
            else:
                close_list()
                close_table()
                in_code = True
                code_lang = line.strip()[3:].strip().lower()
            i += 1
            continue

        if in_code:
            code_buf.append(line)
            i += 1
            continue

        if "|" in line and line.strip().startswith("|"):
            close_list()
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not in_table:
                if i + 1 < len(lines) and set(lines[i + 1].replace("|", "").replace(":", "").replace("-", "").strip()) == set():
                    out.append('<table class="md-table"><thead><tr>' + "".join(f"<th>{fmt_inline(c)}</th>" for c in cells) + "</tr></thead><tbody>")
                    in_table = True
                    i += 2
                    continue
            else:
                out.append("<tr>" + "".join(f"<td>{fmt_inline(c)}</td>" for c in cells) + "</tr>")
                i += 1
                continue
        else:
            close_table()

        stripped = line.strip()
        if not stripped:
            close_list()
            i += 1
            continue
        if stripped == "---":
            close_list()
            out.append("<hr/>")
        elif stripped.startswith("### "):
            close_list()
            out.append(f"<h4>{fmt_inline(stripped[4:])}</h4>")
        elif stripped.startswith("## "):
            close_list()
            out.append(f"<h3>{fmt_inline(stripped[3:])}</h3>")
        elif stripped.startswith("# "):
            close_list()
            out.append(f"<h2>{fmt_inline(stripped[2:])}</h2>")
        elif stripped.startswith(("- ", "* ")):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{fmt_inline(stripped[2:])}</li>")
        elif len(stripped) > 2 and stripped[0].isdigit() and stripped[1:3] == ". ":
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{fmt_inline(stripped[3:])}</li>")
        else:
            close_list()
            out.append(f"<p>{fmt_inline(stripped)}</p>")
        i += 1

    close_list()
    close_table()
    return "\n".join(out)


SVG_ARCH = """
<svg viewBox="0 0 980 420" width="100%" xmlns="http://www.w3.org/2000/svg" style="font-family: 'Segoe UI', Arial, sans-serif;">
  <defs>
    <marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="#334155"/>
    </marker>
    <marker id="arrBlue" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="#0284c7"/>
    </marker>
    <marker id="arrGreen" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="#16a34a"/>
    </marker>
    <marker id="arrAmber" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="#d97706"/>
    </marker>
  </defs>

  <!-- Outer Cluster Box -->
  <rect x="195" y="18" width="768" height="310" rx="14" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="6,4"/>
  <text x="212" y="39" font-size="11" font-weight="700" fill="#475569">k3s Cluster (Single Linux Node — Ubuntu 24.04.4 LTS / WSL2, containerd)</text>

  <!-- Namespace: taskpulse -->
  <rect x="212" y="54" width="465" height="150" rx="10" fill="#eff6ff" stroke="#3b82f6" stroke-width="1.2"/>
  <text x="225" y="72" font-size="10.5" font-weight="700" fill="#1d4ed8">Namespace: taskpulse</text>

  <!-- Namespace: monitoring -->
  <rect x="212" y="218" width="734" height="96" rx="10" fill="#f0fdf4" stroke="#22c55e" stroke-width="1.2"/>
  <text x="225" y="236" font-size="10.5" font-weight="700" fill="#15803d">Namespace: monitoring</text>

  <!-- User -->
  <rect x="18" y="96" width="128" height="60" rx="8" fill="#0f172a"/>
  <text x="82" y="122" text-anchor="middle" font-size="12" font-weight="700" fill="#ffffff">User / Reviewer</text>
  <text x="82" y="140" text-anchor="middle" font-size="10" fill="#94a3b8">Browser / curl</text>

  <!-- GitHub Actions -->
  <rect x="18" y="346" width="210" height="58" rx="8" fill="#1e293b"/>
  <text x="123" y="370" text-anchor="middle" font-size="11.5" font-weight="700" fill="#ffffff">GitHub Actions (CI / CD)</text>
  <text x="123" y="388" text-anchor="middle" font-size="9.5" fill="#cbd5e1">pytest · ruff · helm lint · Trivy</text>

  <!-- GHCR -->
  <rect x="290" y="346" width="190" height="58" rx="8" fill="#0369a1"/>
  <text x="385" y="370" text-anchor="middle" font-size="11.5" font-weight="700" fill="#ffffff">GHCR (ghcr.io)</text>
  <text x="385" y="388" text-anchor="middle" font-size="9.5" fill="#e0f2fe">api &amp; frontend images</text>

  <!-- Helm -->
  <rect x="540" y="346" width="210" height="58" rx="8" fill="#4338ca"/>
  <text x="645" y="370" text-anchor="middle" font-size="11.5" font-weight="700" fill="#ffffff">Helm 3 (--atomic)</text>
  <text x="645" y="388" text-anchor="middle" font-size="9.5" fill="#e0e7ff">charts/taskpulse + K8s Secrets</text>

  <!-- Traefik -->
  <rect x="225" y="96" width="90" height="60" rx="8" fill="#e0f2fe" stroke="#0284c7" stroke-width="1.3"/>
  <text x="270" y="121" text-anchor="middle" font-size="11" font-weight="700" fill="#0369a1">Traefik</text>
  <text x="270" y="137" text-anchor="middle" font-size="9.5" fill="#0c4a6e">Ingress :80</text>

  <!-- Frontend -->
  <rect x="342" y="84" width="102" height="54" rx="8" fill="#ffffff" stroke="#0284c7" stroke-width="1.3"/>
  <text x="393" y="106" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f172a">Frontend (×2)</text>
  <text x="393" y="122" text-anchor="middle" font-size="9" fill="#475569">Nginx :8080 (non-root)</text>

  <!-- API -->
  <rect x="470" y="84" width="100" height="82" rx="8" fill="#ffffff" stroke="#0284c7" stroke-width="1.5"/>
  <text x="520" y="107" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f172a">API (×2)</text>
  <text x="520" y="122" text-anchor="middle" font-size="9" fill="#475569">FastAPI :8000</text>
  <text x="520" y="136" text-anchor="middle" font-size="8.5" fill="#16a34a">/healthz /readyz</text>
  <text x="520" y="149" text-anchor="middle" font-size="8.5" fill="#15803d">/metrics (15s)</text>

  <!-- Postgres -->
  <rect x="594" y="92" width="74" height="74" rx="8" fill="#dbeafe" stroke="#1d4ed8" stroke-width="1.5"/>
  <text x="631" y="116" text-anchor="middle" font-size="10" font-weight="700" fill="#1e3a8a">Postgres</text>
  <text x="631" y="130" text-anchor="middle" font-size="8.5" fill="#1e40af">16-alpine</text>
  <text x="631" y="143" text-anchor="middle" font-size="8" fill="#1e40af">:5432 · 2Gi</text>
  <text x="631" y="156" text-anchor="middle" font-size="7.5" fill="#dc2626">NetPolicy</text>

  <!-- K8s Config/Secret note -->
  <rect x="692" y="64" width="250" height="130" rx="8" fill="#fefce8" stroke="#eab308" stroke-width="1.2"/>
  <text x="706" y="84" font-size="10" font-weight="700" fill="#854d0e">Wiring &amp; Security Controls</text>
  <text x="706" y="102" font-size="9" fill="#713f12">• ConfigMap: taskpulse-api-config</text>
  <text x="706" y="118" font-size="9" fill="#713f12">• ConfigMap: taskpulse-frontend-nginx</text>
  <text x="706" y="134" font-size="9" fill="#713f12">• Secret: taskpulse-postgres-secret (keep)</text>
  <text x="706" y="150" font-size="9" fill="#713f12">• NetPolicy: only component=api -&gt; :5432</text>
  <text x="706" y="166" font-size="9" fill="#713f12">• ServiceAccount: automountToken=false</text>
  <text x="706" y="182" font-size="9" fill="#713f12">• PDB: minAvailable=1 · UID 10001 / 101</text>

  <!-- Monitoring boxes -->
  <rect x="228" y="248" width="120" height="52" rx="7" fill="#ffffff" stroke="#16a34a" stroke-width="1.3"/>
  <text x="288" y="270" text-anchor="middle" font-size="10.5" font-weight="700" fill="#14532d">Promtail (DS)</text>
  <text x="288" y="286" text-anchor="middle" font-size="8.5" fill="#475569">/var/log/pods JSON</text>

  <rect x="374" y="248" width="120" height="52" rx="7" fill="#ffffff" stroke="#16a34a" stroke-width="1.3"/>
  <text x="434" y="270" text-anchor="middle" font-size="10.5" font-weight="700" fill="#14532d">Loki (:3100)</text>
  <text x="434" y="286" text-anchor="middle" font-size="8.5" fill="#475569">TSDB · 72h · 2Gi</text>

  <rect x="520" y="248" width="136" height="52" rx="7" fill="#ffffff" stroke="#16a34a" stroke-width="1.3"/>
  <text x="588" y="270" text-anchor="middle" font-size="10.5" font-weight="700" fill="#14532d">Prometheus (:9090)</text>
  <text x="588" y="286" text-anchor="middle" font-size="8.5" fill="#475569">Rules · ServiceMonitor</text>

  <rect x="682" y="248" width="120" height="52" rx="7" fill="#ffffff" stroke="#d97706" stroke-width="1.3"/>
  <text x="742" y="270" text-anchor="middle" font-size="10.5" font-weight="700" fill="#92400e">Alertmanager</text>
  <text x="742" y="286" text-anchor="middle" font-size="8.5" fill="#475569">:9093 routing</text>

  <rect x="824" y="248" width="108" height="52" rx="7" fill="#15803d"/>
  <text x="878" y="270" text-anchor="middle" font-size="10.5" font-weight="700" fill="#ffffff">Grafana (:3000)</text>
  <text x="878" y="286" text-anchor="middle" font-size="8.5" fill="#dcfce7">2 Dashboards</text>

  <!-- Request Flow Arrows -->
  <line x1="146" y1="126" x2="222" y2="126" stroke="#0284c7" stroke-width="2" marker-end="url(#arrBlue)"/>
  <text x="184" y="118" text-anchor="middle" font-size="8.5" fill="#0369a1">:80 / PF</text>

  <line x1="315" y1="112" x2="340" y2="112" stroke="#0284c7" stroke-width="1.8" marker-end="url(#arrBlue)"/>
  <path d="M 315 144 Q 392 178 468 148" fill="none" stroke="#0284c7" stroke-width="1.5" stroke-dasharray="4,2" marker-end="url(#arrBlue)"/>
  <text x="392" y="176" text-anchor="middle" font-size="8" fill="#0369a1">/api/* direct</text>

  <line x1="444" y1="111" x2="468" y2="111" stroke="#0284c7" stroke-width="1.8" marker-end="url(#arrBlue)"/>
  <line x1="570" y1="129" x2="592" y2="129" stroke="#1d4ed8" stroke-width="2" marker-end="url(#arr)"/>

  <!-- Logging arrows -->
  <path d="M 393 138 L 393 192 Q 393 204 378 204 L 288 204 L 288 246" fill="none" stroke="#16a34a" stroke-width="1.3" stroke-dasharray="3,2" marker-end="url(#arrGreen)"/>
  <line x1="348" y1="274" x2="372" y2="274" stroke="#16a34a" stroke-width="1.8" marker-end="url(#arrGreen)"/>

  <!-- Metrics arrows -->
  <path d="M 520 166 L 520 205 L 588 205 L 588 246" fill="none" stroke="#16a34a" stroke-width="1.6" stroke-dasharray="3,2" marker-end="url(#arrGreen)"/>
  <line x1="656" y1="274" x2="680" y2="274" stroke="#d97706" stroke-width="1.8" marker-end="url(#arrAmber)"/>

  <!-- Grafana datasource lines -->
  <path d="M 588 300 Q 730 322 872 302" fill="none" stroke="#15803d" stroke-width="1.3" marker-end="url(#arrGreen)"/>
  <path d="M 434 300 Q 650 328 856 302" fill="none" stroke="#15803d" stroke-width="1.2" stroke-dasharray="3,2" marker-end="url(#arrGreen)"/>

  <!-- CI/CD arrows -->
  <line x1="228" y1="375" x2="288" y2="375" stroke="#334155" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="480" y1="375" x2="538" y2="375" stroke="#334155" stroke-width="1.8" marker-end="url(#arr)"/>
  <path d="M 645 346 L 645 332 L 775 332 L 775 316" fill="none" stroke="#4338ca" stroke-width="1.6" marker-end="url(#arr)"/>
  <text x="728" y="341" font-size="8" fill="#4338ca">deploy via KUBECONFIG_B64</text>
</svg>
"""


def build_evidence_section() -> str:
    ev_root = REPO_ROOT / "docs" / "evidence"
    if not ev_root.exists():
        return "<p>No evidence folder found.</p>"
    parts = []
    summaries = sorted(ev_root.glob("*/summary.json"))
    if summaries:
        rows = []
        for s in summaries:
            data = json.loads(s.read_text(encoding="utf-8"))
            scenario = html.escape(str(data.get("scenario", s.parent.name)))
            injected = html.escape(str(data.get("injected_at", "—")))
            detail = ""
            if "alert_name" in data:
                detail = f"Alert: <code>{html.escape(str(data.get('alert_name')))}</code> — state: <strong>{html.escape(str(data.get('alert_state')))}</strong>, TTD: <strong>{html.escape(str(data.get('ttd_seconds')))}s</strong>"
            elif "emitted_lines" in data:
                detail = f"Emitted: <strong>{data.get('emitted_lines')}</strong> lines · Loki 5m count: <strong>{data.get('loki_ingested_lines_5m')}</strong> · Rate: <strong>{data.get('loki_ingestion_rate_lps')}</strong> lps"
            rows.append(f"<tr><td><strong>{scenario}</strong></td><td><code>{injected}</code></td><td>{detail}</td></tr>")
        parts.append(
            '<table class="md-table"><thead><tr><th>Scenario</th><th>Injected (UTC)</th><th>Live Result</th></tr></thead><tbody>'
            + "".join(rows)
            + "</tbody></table>"
        )
    for s in summaries:
        raw = s.read_text(encoding="utf-8")
        parts.append(f"<h4>{html.escape(str(s.relative_to(REPO_ROOT)).replace(os.sep, '/'))}</h4>")
        parts.append(highlight(raw, JsonLexer(), HtmlFormatter(cssclass="codehilite")))
    return "\n".join(parts)


def build_html() -> str:
    pyg_css = HtmlFormatter(style="friendly").get_style_defs(".codehilite")
    gen_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # Docs sections
    docs_html_parts = []
    for title, rel in DOC_FILES:
        p = REPO_ROOT / rel
        if p.exists():
            docs_html_parts.append(
                f'<section class="page-break"><h1 class="sec-title">{html.escape(title)}</h1>'
                f'<p class="file-meta">Source: <code>{html.escape(rel)}</code></p>'
                + render_md_basic(p.read_text(encoding="utf-8"))
                + "</section>"
            )

    # Source code sections
    code_html_parts = []
    total_files = 0
    for sec_title, rel_list in ORDERED_CODE_SECTIONS:
        sec_blocks = [f'<section class="page-break"><h1 class="sec-title">Source Code: {html.escape(sec_title)}</h1>']
        for rel in rel_list:
            p = REPO_ROOT / rel
            if not p.exists():
                continue
            total_files += 1
            content = p.read_text(encoding="utf-8")
            role, connects = FILE_EXPLANATIONS.get(
                rel,
                ("Project source/configuration file.", "See repository README and architecture diagram."),
            )
            lexer = choose_lexer(rel)
            highlighted = highlight(content, lexer, HtmlFormatter(linenos="table", cssclass="codehilite"))
            line_count = len(content.splitlines())
            sec_blocks.append(f"""
            <div class="code-card">
              <div class="code-header">
                <span class="code-path">{html.escape(rel)}</span>
                <span class="code-lines">{line_count} lines</span>
              </div>
              <div class="code-explain">
                <div><strong>Role:</strong> {html.escape(role)}</div>
                <div><strong>Connects to:</strong> {html.escape(connects)}</div>
              </div>
              <div class="code-body">{highlighted}</div>
            </div>
            """)
        sec_blocks.append("</section>")
        code_html_parts.append("\n".join(sec_blocks))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<title>TaskPulse — Complete SRE PoC Guide &amp; Source Code</title>
<style>
  @page {{
    size: A4;
    margin: 14mm 12mm 16mm 12mm;
    @bottom-left {{ content: "TaskPulse — k3s SRE PoC Complete Guide"; font-size: 8pt; color: #64748b; }}
    @bottom-right {{ content: "Page " counter(page) " of " counter(pages); font-size: 8pt; color: #64748b; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    color: #0f172a;
    font-size: 9.2pt;
    line-height: 1.45;
    margin: 0;
    padding: 0;
  }}
  .cover {{
    min-height: 255mm;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 28px 20px;
    border: 2px solid #0284c7;
    border-radius: 12px;
    background: linear-gradient(160deg, #f0f9ff 0%, #ffffff 48%, #f8fafc 100%);
  }}
  .cover-tag {{
    display: inline-block;
    background: #0284c7;
    color: #fff;
    font-size: 9pt;
    font-weight: 700;
    padding: 5px 12px;
    border-radius: 999px;
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }}
  .cover h1 {{
    font-size: 30pt;
    line-height: 1.15;
    margin: 18px 0 10px 0;
    color: #0f172a;
  }}
  .cover p.lead {{
    font-size: 12pt;
    color: #334155;
    max-width: 92%;
  }}
  .meta-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
    margin-top: 18px;
  }}
  .meta-box {{
    background: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 10px 14px;
  }}
  .meta-box .lbl {{ font-size: 7.5pt; color: #64748b; text-transform: uppercase; font-weight: 700; }}
  .meta-box .val {{ font-size: 10pt; font-weight: 600; color: #0f172a; margin-top: 2px; }}
  .page-break {{ page-break-before: always; }}
  h1.sec-title {{
    font-size: 17pt;
    color: #0c4a6e;
    border-bottom: 2.5px solid #0284c7;
    padding-bottom: 4px;
    margin: 0 0 10px 0;
  }}
  h2 {{ font-size: 12.5pt; color: #0f172a; margin: 14px 0 6px; }}
  h3 {{ font-size: 10.5pt; color: #0369a1; margin: 12px 0 4px; }}
  h4 {{ font-size: 9.5pt; color: #334155; margin: 8px 0 3px; }}
  p {{ margin: 4px 0 7px; }}
  ul {{ margin: 4px 0 8px 18px; padding: 0; }}
  li {{ margin-bottom: 2px; }}
  code {{
    font-family: "Cascadia Mono", Consolas, "Courier New", monospace;
    font-size: 8.2pt;
    background: #f1f5f9;
    padding: 1px 4px;
    border-radius: 3px;
    color: #0f172a;
  }}
  .file-meta {{ font-size: 8pt; color: #64748b; margin-top: -4px; margin-bottom: 10px; }}
  .md-table {{
    width: 100%;
    border-collapse: collapse;
    margin: 8px 0 12px;
    font-size: 8.2pt;
  }}
  .md-table th {{
    background: #e2e8f0;
    color: #0f172a;
    text-align: left;
    padding: 5px 7px;
    border: 1px solid #cbd5e1;
  }}
  .md-table td {{
    padding: 4px 7px;
    border: 1px solid #cbd5e1;
    vertical-align: top;
  }}
  .svg-wrap {{
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    padding: 8px;
    background: #fff;
    margin: 8px 0 12px;
  }}
  .code-card {{
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    margin: 10px 0 14px;
    overflow: hidden;
  }}
  .code-header {{
    background: #0f172a;
    color: #f8fafc;
    padding: 5px 10px;
    display: flex;
    justify-content: space-between;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 8.4pt;
    font-weight: 700;
    page-break-after: avoid;
  }}
  .code-lines {{ color: #94a3b8; font-weight: 400; }}
  .code-explain {{
    background: #f0f9ff;
    border-bottom: 1px solid #bae6fd;
    padding: 6px 10px;
    font-size: 8pt;
    color: #0c4a6e;
    page-break-after: avoid;
  }}
  .code-body {{
    background: #f8fafc;
    padding: 4px 6px;
  }}
  .codehilite {{
    background: #f8fafc;
    margin: 0;
    font-size: 6.9pt;
    line-height: 1.32;
  }}
  .codehilite pre {{
    margin: 0;
    white-space: pre-wrap;
    word-break: break-word;
    font-family: "Cascadia Mono", Consolas, "Courier New", monospace;
  }}
  .codehilite table {{ width: 100%; border-collapse: collapse; }}
  .codehilite td.linenos {{
    width: 28px;
    text-align: right;
    padding-right: 6px;
    color: #94a3b8;
    border-right: 1px solid #e2e8f0;
    user-select: none;
    vertical-align: top;
  }}
  .codehilite td.code {{ padding-left: 6px; vertical-align: top; }}
  .flow-box {{
    border-left: 3px solid #0284c7;
    background: #f8fafc;
    padding: 8px 12px;
    margin: 8px 0;
    border-radius: 0 6px 6px 0;
  }}
  {pyg_css}
</style>
</head>
<body>

<div class="cover">
  <div>
    <span class="cover-tag">SRE Internal Evaluation PoC</span>
    <h1>TaskPulse on k3s<br/>Complete Guide &amp; Source Code</h1>
    <p class="lead">End-to-end architecture, component wiring, PromQL/LogQL/SQL data queries, live failure simulation results, 5-Why RCAs, runbooks, security controls, and every single line of code explained.</p>
    <div class="meta-grid">
      <div class="meta-box"><div class="lbl">Candidate</div><div class="val">Aslam K J</div></div>
      <div class="meta-box"><div class="lbl">Repository</div><div class="val">github.com/aslamkj/sre-k3s-poc</div></div>
      <div class="meta-box"><div class="lbl">Platform</div><div class="val">k3s v1.37 · Helm 3 · Ubuntu 24.04</div></div>
      <div class="meta-box"><div class="lbl">Observability</div><div class="val">Prometheus · Alertmanager · Grafana · Loki · Promtail</div></div>
      <div class="meta-box"><div class="lbl">CI/CD &amp; Registry</div><div class="val">GitHub Actions · Trivy · ghcr.io</div></div>
      <div class="meta-box"><div class="lbl">Files Documented</div><div class="val">{total_files} source/config/script files + 8 docs</div></div>
    </div>
  </div>
  <div style="border-top: 1px solid #cbd5e1; padding-top: 12px; font-size: 8.5pt; color: #475569;">
    <strong>Generated:</strong> {gen_time} &nbsp;|&nbsp; <strong>Estimated Delivery:</strong> Dec 29, 2026 7:00 PM GMT+5:30 &nbsp;|&nbsp; <strong>Evaluator:</strong> Rahul Devakumar (hr@nerdience.com)
  </div>
</div>

<section class="page-break">
  <h1 class="sec-title">1. Architecture &amp; How Everything Connects</h1>
  <div class="svg-wrap">{SVG_ARCH}</div>

  <h2>Component Connection Matrix</h2>
  <table class="md-table">
    <thead><tr><th>From</th><th>To</th><th>Protocol / Port</th><th>Kubernetes Wiring</th><th>Purpose</th></tr></thead>
    <tbody>
      <tr><td>User / Browser</td><td>Traefik Ingress</td><td>HTTP :80 (or PF :8080)</td><td><code>ingress.yaml</code> host <code>taskpulse.local</code></td><td>Single entry point for UI &amp; API.</td></tr>
      <tr><td>Traefik</td><td>Frontend Service</td><td>HTTP :8080</td><td><code>taskpulse-frontend</code> (<code>/</code>)</td><td>Serves static HTML/CSS/JS dashboard.</td></tr>
      <tr><td>Frontend Nginx</td><td>API Service</td><td>HTTP :8000</td><td><code>nginx.conf</code> proxy_pass <code>http://taskpulse-api:8000</code></td><td>Forwards browser <code>/api/*</code> requests inside cluster.</td></tr>
      <tr><td>TaskPulse API</td><td>PostgreSQL</td><td>TCP :5432</td><td><code>DB_HOST=taskpulse-postgres</code>, Secret <code>taskpulse-postgres-secret</code>, <code>NetworkPolicy</code></td><td>Task CRUD persistence; blocked for non-API pods.</td></tr>
      <tr><td>Prometheus</td><td>TaskPulse API</td><td>HTTP :8000/metrics</td><td><code>ServiceMonitor/taskpulse-api</code> matches <code>api-service</code> labels every 15s</td><td>Scrapes <code>taskpulse_*</code> counters, gauges &amp; histograms.</td></tr>
      <tr><td>Prometheus</td><td>kube-state-metrics / node-exporter</td><td>HTTP :8080 / :9100</td><td><code>kube-prometheus-stack</code> ServiceMonitors</td><td>Collects pod status, restarts, CrashLoop, CPU/RAM/disk.</td></tr>
      <tr><td>Prometheus</td><td>Alertmanager</td><td>HTTP :9093</td><td>Evaluates <code>alerts.yaml</code> &amp; <code>recording-rules.yaml</code></td><td>Routes critical/warning firing alerts.</td></tr>
      <tr><td>Promtail (DS)</td><td>Loki</td><td>HTTP :3100/loki/api/v1/push</td><td>Reads <code>/var/log/pods</code>, parses JSON <code>level</code> &amp; <code>service</code></td><td>Ships structured logs from all pods with K8s metadata.</td></tr>
      <tr><td>Grafana</td><td>Prometheus &amp; Loki</td><td>HTTP :9090 &amp; :3100</td><td>Sidecar loads dashboards labeled <code>grafana_dashboard=1</code></td><td>Visualizes Service Health &amp; Cluster Metrics dashboards.</td></tr>
      <tr><td>GitHub Actions</td><td>GHCR &amp; k3s</td><td>HTTPS / K8s API</td><td><code>GITHUB_TOKEN</code> + <code>KUBECONFIG_B64</code> + <code>POSTGRES_PASSWORD</code></td><td>Tests, scans (Trivy), pushes images, atomic Helm deploy.</td></tr>
    </tbody>
  </table>

  <h2>End-to-End Data Flow Walkthroughs</h2>
  <div class="flow-box"><strong>A. User Request Flow:</strong> Browser calls <code>POST /api/tasks</code> &rarr; Traefik/Port-Forward &rarr; Nginx (<code>nginx.conf</code>) proxies <code>/api/</code> to <code>taskpulse-api:8000</code> &rarr; FastAPI validates payload (Pydantic) &rarr; inserts row into PostgreSQL (<code>taskpulse-postgres:5432</code>, allowed by <code>NetworkPolicy</code>) &rarr; increments Prometheus counters &amp; refreshes <code>taskpulse_tasks_total</code> gauge &rarr; logs JSON line to <code>stdout</code>.</div>
  <div class="flow-box"><strong>B. Metrics &amp; Alerting Flow:</strong> Every 15s Prometheus follows <code>ServiceMonitor/taskpulse-api</code> &rarr; scrapes <code>/metrics</code> on both API pods &rarr; computes recording rules (<code>taskpulse:http_*</code>) &rarr; evaluates 10 custom alerts (<code>PodCrashLooping</code>, <code>TaskPulseDatabaseUnreachable</code>, <code>PodNotReadyTooLong</code>, <code>PodHighCPUUsage</code>, <code>LokiHighLogIngestionRate</code>, etc.) &rarr; fires to Alertmanager &amp; renders in Grafana.</div>
  <div class="flow-box"><strong>C. Structured Logging Flow:</strong> FastAPI &amp; Nginx print single-line JSON to <code>stdout</code> &rarr; containerd writes to <code>/var/log/pods</code> &rarr; Promtail DaemonSet parses <code>cri</code> wrapper + JSON fields (<code>level</code>, <code>service</code>, <code>status</code>, <code>error</code>) &rarr; pushes labeled streams to Loki (TSDB, 72h retention) &rarr; Grafana Explore &amp; Service Health dashboard query via LogQL.</div>
  <div class="flow-box"><strong>D. CI/CD Deployment Flow:</strong> PR runs <code>ci.yml</code> (ruff, pytest, Helm lint, secret guard, Docker build, Trivy). Push to <code>main</code> runs <code>cd.yml</code>: builds &amp; pushes SHA-tagged images to <code>ghcr.io</code> &rarr; scans with Trivy &rarr; deploys via <code>helm upgrade --install --atomic</code> using GitHub Secrets &rarr; runs in-cluster curl smoke test against <code>/readyz</code> and <code>/healthz</code>.</div>

  <h2>Table of Contents</h2>
  <ul>
    <li><strong>Section 1:</strong> Architecture, Connection Matrix &amp; Data Flow Walkthroughs</li>
    <li><strong>Section 2:</strong> Live Failure Simulation Results &amp; Evidence Summaries</li>
    <li><strong>Section 3:</strong> Documentation (Data Queries, RCAs, Runbooks, Security, Design, Presentation, Verification)</li>
    <li><strong>Section 4:</strong> Complete Source Code Walkthrough ({total_files} files, grouped by layer, every line included)</li>
  </ul>
</section>

<section class="page-break">
  <h1 class="sec-title">2. Live Failure Simulation Results &amp; Evidence</h1>
  <p>Consolidated results captured automatically from live runs against the k3s cluster under <code>docs/evidence/</code>:</p>
  {build_evidence_section()}
</section>

{"".join(docs_html_parts)}

{"".join(code_html_parts)}

</body>
</html>
"""


def find_browser() -> str:
    for candidate in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if Path(candidate).exists():
            return candidate
    raise FileNotFoundError("Neither Google Chrome nor Microsoft Edge was found for headless PDF printing.")


def main() -> int:
    html_content = build_html()
    OUT_HTML.write_text(html_content, encoding="utf-8")
    print(f"Wrote HTML: {OUT_HTML} ({OUT_HTML.stat().st_size:,} bytes)")

    browser = find_browser()
    print(f"Rendering PDF with: {browser}")
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        f"--print-to-pdf={OUT_PDF}",
        OUT_HTML.as_uri(),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0 or not OUT_PDF.exists():
        print("STDERR:", res.stderr, file=sys.stderr)
        raise RuntimeError(f"PDF generation failed (rc={res.returncode})")

    # Remove intermediate HTML to keep docs/ clean
    OUT_HTML.unlink(missing_ok=True)
    size_mb = OUT_PDF.stat().st_size / (1024 * 1024)
    print(f"SUCCESS: {OUT_PDF} ({size_mb:.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
