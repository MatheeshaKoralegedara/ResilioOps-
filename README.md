# ResilioOps

Smart Auto-Healing DevOps Infrastructure Platform: a small Flask API with PostgreSQL and Redis,
run on Kubernetes with monitoring and alerting, as the base for auto-healing, disaster recovery
and chaos engineering.

## Status

| Feature | Status |
|---|---|
| Kubernetes deployment | Done |
| Monitoring and Discord alerts | Done ([monitoring/README.md](monitoring/README.md)) |
| CI/CD | Lint, tests and image scan on every PR; image pushed on merge |
| GitOps deployment | Argo CD syncs the cluster with `main` ([argocd/README.md](argocd/README.md)) |
| Auto-healing | Done ([healer/README.md](healer/README.md)) |
| Disaster recovery | Done ([dr/README.md](dr/README.md)) |
| Chaos engineering | Done ([chaos/README.md](chaos/README.md)) |
| Dashboard | Grafana "ResilioOps overview" ([monitoring/README.md](monitoring/README.md#7-the-resilioops-dashboard)) |

## Backend endpoints

| Path | Purpose |
|---|---|
| `/` | Visitor count, cached in Redis for 30 seconds |
| `/healthz` | Liveness: the process is running |
| `/ready` | Readiness: PostgreSQL is reachable (Redis is optional) |
| `/metrics` | Prometheus metrics |

The backend keeps running when PostgreSQL or Redis goes down: it answers 503 without
PostgreSQL, works without the cache when Redis is down, and recovers by itself.

## Run locally with Docker Compose

```bash
cp .env.example .env        # then set your own password in .env
docker compose up -d --build
curl http://localhost:5000/
```

## Run on Kubernetes (kind)

```bash
# Build and publish the image (the cluster pulls it from Docker Hub)
docker build -t mathdev7/resilioops-backend:4.0 ./backend
docker push mathdev7/resilioops-backend:4.0

# Namespace and database credentials (from your .env, never committed)
kubectl apply -f kubernetes/namespace.yaml
kubectl create secret generic postgres-credentials -n resilioops --from-env-file=.env

# Everything else (or let Argo CD do it: see argocd/README.md)
kubectl apply -k kubernetes/
kubectl get pods -n resilioops
curl http://localhost:32466/   # NodePort; with kind you may need: kubectl port-forward -n resilioops svc/backend 5000:5000
```

PostgreSQL only reads the password the first time it creates its data. To change it later,
change it inside PostgreSQL as well as in the Secret.

`backend-ingress.yml` is optional and needs an ingress controller.

## Tests

The tests need PostgreSQL and Redis. With the Compose stack running:

```bash
cd backend
pip install -r requirements-dev.txt
POSTGRES_DB=resilioops_db POSTGRES_PASSWORD=<your .env password> pytest -q
ruff check . && ruff format --check .
```

CI runs the same checks on every pull request, for the backend and the healer, and
deploys everything to a throwaway kind cluster as a smoke test, including chaos experiments
(pod loss, Redis freeze, PostgreSQL outage under traffic) and a disaster recovery drill
(backup, delete the database, restore, compare).

## Releases

Push a tag such as `v4.2.0`. CI publishes `mathdev7/resilioops-backend:4.2.0` and
`mathdev7/resilioops-healer:4.2.0`, and Argo CD deploys them. Every merge to `main` also publishes `sha-<commit>` and `latest`.

## Project layout

```
backend/       Flask API and Dockerfile
kubernetes/    Namespace, backend, PostgreSQL, Redis and backup manifests (Kustomize)
argocd/        Argo CD applications and setup guide
healer/        Auto-healer service and its Kubernetes files
dr/            Backup and restore scripts, rebuild runbook
chaos/         Chaos experiments and their results
monitoring/    ServiceMonitors, alert rules, Grafana dashboard and setup guide
alerts/        Alertmanager Helm values (Discord)
```
