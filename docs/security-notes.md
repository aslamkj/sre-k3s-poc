# Security Notes & Secrets Handling

## 1. Secrets Management (Zero Hard-Coded Credentials)

- **Repository Hygiene:** No database passwords, tokens, kubeconfigs, or Grafana admin credentials are committed to Git. `.gitignore` explicitly excludes `.env`, `*.kubeconfig`, `kubeconfig*`, `secrets.yaml`, and `values-secrets.yaml`.
- **Helm Secret Guard:** `charts/taskpulse/templates/secret.yaml` uses Helm's `required` function so rendering fails loudly unless either:
  - `postgres.auth.password` is injected at deploy time via `--set-string`, **or**
  - `postgres.auth.existingSecret` points to a pre-created Kubernetes Secret.
- **GitHub Actions CI/CD:** Sensitive deployment values are stored exclusively in **GitHub Repository/Environment Secrets**:
  - `KUBECONFIG_B64` — base64-encoded kubeconfig for the target k3s cluster
  - `POSTGRES_PASSWORD` — PostgreSQL password injected at Helm deploy time
  - `APP_HOST` — target Ingress hostname (optional)
  - `GITHUB_TOKEN` — ephemeral token automatically scoped by GitHub Actions (`packages: write`) to push images to `ghcr.io`
- **Production Hardening Path:** Replace raw Kubernetes `Secret` injection with **External Secrets Operator** (backed by Vault / AWS Secrets Manager / GCP Secret Manager) or **Sealed Secrets** (Bitnami) for GitOps workflows.

## 2. Network Segmentation

- `charts/taskpulse/templates/networkpolicy.yaml` restricts ingress to PostgreSQL (`TCP/5432`) so **only** pods matching `app.kubernetes.io/component=api` can connect.
- Frontend pods and arbitrary workloads in the namespace cannot query the database directly.
- Recommended next step for production: add default-deny `NetworkPolicy` for both Ingress and Egress across `taskpulse`, explicitly allowing DNS (`UDP/53`), API→Postgres (`TCP/5432`), Frontend→API (`TCP/8000`), and Prometheus→API (`TCP/8000`).

## 3. RBAC & Service Accounts

- A dedicated `ServiceAccount` (`taskpulse`) is created per release with `automountServiceAccountToken: false`, preventing pods from holding unnecessary Kubernetes API credentials.
- No `ClusterRoleBinding` or `cluster-admin` rights are granted to application workloads.
- CI/CD deployments should use a namespace-scoped kubeconfig / ServiceAccount restricted to `taskpulse` in production rather than cluster-admin `k3s.yaml`.

## 4. Container & Pod Hardening

- **Non-root execution:**
  - API runs as UID/GID `10001` (`appuser`).
  - Frontend (Nginx) runs as UID/GID `101` (`nginx`) on unprivileged port `8080`.
- **Pod Security Context:** `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities: drop: [ALL]`, `seccompProfile: RuntimeDefault`.
- **Minimal Base Images:** Multi-stage `python:3.12-slim` for API and `nginx:1.27-alpine` for Frontend.

## 5. Supply Chain & Image Scanning

- Both `.github/workflows/ci.yml` and `.github/workflows/cd.yml` run **Trivy** (`aquasecurity/trivy-action`) on built images for `CRITICAL` and `HIGH` CVEs.
- In production, flip `exit-code: "1"` to block vulnerable releases and enable GitHub Dependabot / image signing with **Cosign**.

## 6. Ingress & TLS Considerations

- The PoC exposes HTTP on `taskpulse.local` (or `port-forward`) for local/evaluator access.
- For internet-facing deployments, install **cert-manager** with Let's Encrypt, populate `ingress.tls`, and restrict Grafana/Prometheus/Alertmanager behind SSO/VPN or IP allow-lists (never expose raw Prometheus or Loki ports publicly).
