# Auto-healer

A small service that receives alerts from Alertmanager, fixes what it safely can, and reports
every decision to Discord.

```
Prometheus ──alert──▶ Alertmanager ──webhook──▶ healer ──▶ Kubernetes API
                           │                       │
                           └────▶ Discord ◀────────┘
```

## What it does

| Alert | Action |
|---|---|
| `BackendDown` | Rolling restart of the backend |
| `DeploymentUnavailable` | Rolling restart of that deployment |
| `HighMemoryUsage` | Rolling restart of the pod's deployment (fresh pod, no downtime) |
| `BackendPodDown` | Delete the pod if it is still not ready (Kubernetes replaces it) |
| `KubePodCrashLooping` | Report only, with the last log lines: a restart does not fix a bad release |

Rolling restarts and pod deletions do not conflict with Argo CD. The healer never scales or
rolls back, because Argo CD would undo that: fix those in git.

## Safety rails

- Acts only in the `resilioops` namespace, with permissions for exactly these actions (`deploy/rbac.yaml`)
- 5-minute cooldown per target, at most 6 actions per hour
- Leaves deployments scaled to 0 alone, and does not restart during a rollout
- `DRY_RUN=true` in `deploy/healer.yaml` reports what it would do without doing it
- Every decision goes to the log, Discord, `/actions` and the `healer_actions_total` metric

## See what it did

```bash
kubectl port-forward -n monitoring svc/resilioops-healer 8080:8080
curl localhost:8080/actions
```

## Try it

Freeze Redis for 3 minutes. Its readiness check fails, `DeploymentUnavailable` fires after
1 minute, and the healer restarts Redis:

```bash
kubectl exec -n resilioops deploy/redis -- redis-cli CLIENT PAUSE 180000 ALL
```

Within about 2 minutes Discord shows the alert and a 🛠️ **Auto-healer: done** message.

Send a fake alert directly (nothing in the cluster needs to be broken):

```bash
curl -X POST localhost:8080/alerts -H 'Content-Type: application/json' \
  -d '{"alerts":[{"status":"firing","labels":{"alertname":"DeploymentUnavailable","namespace":"resilioops","deployment":"redis"}}]}'
```

## Develop

```bash
cd healer
pip install -r requirements-dev.txt
pytest -q
ruff check . && ruff format --check .
```
