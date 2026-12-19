# Argo CD (GitOps)

Argo CD runs inside the cluster and keeps it in sync with the `main` branch:

| Application | Watches | Deploys to |
|---|---|---|
| `resilioops` | `kubernetes/` | `resilioops` namespace |
| `resilioops-monitoring` | `monitoring/*.yaml` | `monitoring` namespace |
| `resilioops-healer` | `healer/deploy/` | `monitoring` namespace |

Anything merged into `main` is applied within about 3 minutes. Manual changes made with
`kubectl` are reverted (self-heal), so change the files in git instead.

## Install (once)

```bash
kubectl create namespace argocd
kubectl apply -n argocd --server-side --force-conflicts \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.7/manifests/install.yaml
kubectl wait -n argocd --for=condition=available deploy --all --timeout=300s
kubectl apply -f argocd/applications.yaml
```

The Secrets `postgres-credentials` and `alertmanager-discord` are not in git, so create them
before the first sync (see the main README and `monitoring/README.md`).

## Check status

```bash
kubectl get applications -n argocd
```

All should show `Synced` and `Healthy`.

## Web UI

```bash
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d; echo
kubectl port-forward -n argocd svc/argocd-server 8081:443
```

Open https://localhost:8081 and sign in as `admin` (accept the self-signed certificate).

## Releasing a new backend version

```bash
git tag v4.1.0
git push origin v4.1.0
```

CI tests, scans and pushes both images as `4.1.0`, then commits the new tag to
`kubernetes/kustomization.yaml` and `healer/deploy/kustomization.yaml` on `main`. Argo CD sees that commit and rolls it out.

## Testing alerts with Argo CD running

Self-heal undoes `kubectl scale ... --replicas=0` within seconds. Pause it first:

```bash
kubectl patch application resilioops -n argocd --type merge -p '{"spec":{"syncPolicy":{"automated":null}}}'
# ... test ...
kubectl apply -f argocd/applications.yaml   # turns automatic sync back on
```
