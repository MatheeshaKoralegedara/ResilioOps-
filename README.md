# ResilioOps

Smart Auto-Healing DevOps Infrastructure Platform: a small Flask API with PostgreSQL and Redis,
run on Kubernetes with monitoring and alerting, as the base for auto-healing, disaster recovery
and chaos engineering.

## Status

| Feature | Status |
|---|---|
| Kubernetes deployment | Done |
| Monitoring and Discord alerts | Done ([monitoring/README.md](monitoring/README.md)) |
| CI/CD | Builds and pushes the image; tests and deployment planned |
| Auto-healing | Planned |
| Disaster recovery | Planned |
| Chaos engineering | Planned |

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

# Everything else
kubectl apply -R -f kubernetes/
kubectl get pods -n resilioops
curl http://localhost:32466/   # NodePort; with kind you may need: kubectl port-forward -n resilioops svc/backend 5000:5000
```

PostgreSQL only reads the password the first time it creates its data. To change it later,
change it inside PostgreSQL as well as in the Secret.

`backend-ingress.yml` is optional and needs an ingress controller.

## Project layout

```
backend/       Flask API and Dockerfile
kubernetes/    Namespace, backend, PostgreSQL and Redis manifests
monitoring/    ServiceMonitor, alert rules and monitoring setup guide
alerts/        Alertmanager Helm values (Discord)
```
