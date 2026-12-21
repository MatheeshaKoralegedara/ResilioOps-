# Disaster recovery

| | |
|---|---|
| What is backed up | The PostgreSQL database (`resilioops_db`) |
| How often | Every 6 hours (a missed run starts when the cluster is back) |
| Where | Backblaze B2, outside the cluster and outside the laptop |
| Kept for | 14 days |
| Worst-case data loss (RPO) | 6 hours |
| Restore time (RTO) | Measured by CI on every pull request (see the run summary) |

Everything else (deployments, monitoring, alerts, the healer) is rebuilt from git by Argo CD.
Secrets are not in git: keep `.env`, the Discord webhook URL and the B2 keys in a password manager.

## One-time setup: Backblaze B2

1. Create a free account at https://www.backblaze.com/sign-up/cloud-storage.
2. **Buckets → Create a Bucket**: a unique name (e.g. `resilioops-backups-<something>`),
   **Private**, default encryption **Enable**.
3. **Application Keys → Add a New Application Key**: name `resilioops-backup`, allow access to
   **only that bucket**, type **Read and Write**. Copy the `keyID` and `applicationKey`
   (shown once).
4. Store them in the cluster and check they work (in Ubuntu). The script asks for the keyID,
   the applicationKey (hidden) and the bucket name:

```bash
bash dr/setup-b2-secret.sh
```

It ends with `B2 access OK: offsite:<bucket>/postgres`. Without the script, the same Secret is:

```bash
kubectl create secret generic backup-storage -n resilioops \
  --from-literal=RCLONE_CONFIG_OFFSITE_TYPE=b2 \
  --from-literal=RCLONE_CONFIG_OFFSITE_ACCOUNT='<keyID>' \
  --from-literal=RCLONE_CONFIG_OFFSITE_KEY='<applicationKey>' \
  --from-literal=RCLONE_CONFIG_OFFSITE_HARD_DELETE=true \
  --from-literal=BACKUP_TARGET='offsite:<bucket-name>/postgres'
```

## Take a backup now

```bash
bash dr/backup-now.sh
```

## Restore

```bash
bash dr/restore.sh                                   # newest backup
bash dr/restore.sh resilioops-20261221T060000Z.dump   # a specific one
```

The restore replaces the current database contents. To see which backups exist, look in the
bucket on the Backblaze website, or check the last lines of a backup job's log.

## Alerts

| Alert | Fires when |
|---|---|
| BackupFailed | The last scheduled backup did not succeed (checked 30 minutes after it started) |
| BackupOverdue | The last successful backup is more than 8 hours old |

## Rebuild everything on a new cluster

For example after `kind delete cluster`, a new laptop, or a broken Docker Desktop.

```bash
# 1. Cluster
kind create cluster

# 2. Secrets (values from your password manager)
kubectl create namespace resilioops
kubectl create namespace monitoring
kubectl create secret generic postgres-credentials -n resilioops --from-env-file=.env
kubectl create secret generic alertmanager-discord -n monitoring --from-literal=webhook-url='<webhook>'
bash dr/setup-b2-secret.sh

# 3. Monitoring
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm install kube-stack prometheus-community/kube-prometheus-stack -n monitoring \
  --version 86.1.0 -f alerts/alertmanager-config.yaml

# 4. Argo CD deploys everything else from git (see argocd/README.md)
kubectl create namespace argocd
kubectl apply -n argocd --server-side --force-conflicts \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.7/manifests/install.yaml
kubectl wait -n argocd --for=condition=available deploy --all --timeout=600s
kubectl apply -f argocd/applications.yaml
kubectl wait -n resilioops --for=condition=available deploy --all --timeout=600s

# 5. Data
bash dr/restore.sh
```

## How it works

- `kubernetes/backup/backup-cronjob.yaml`: `pg_dump` checks that the dump can be read back,
  then `rclone` uploads it and deletes backups older than 14 days.
- `dr/restore-job.yaml`: `rclone` downloads a backup, then `pg_restore` replaces the tables.
- The storage location comes only from the `backup-storage` Secret, so the same jobs work with
  B2, any S3 service, or the throwaway S3 server CI uses for its drill.
