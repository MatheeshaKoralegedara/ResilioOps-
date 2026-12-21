#!/usr/bin/env bash
# Restore PostgreSQL from a backup.
#   dr/restore.sh                                  newest backup
#   dr/restore.sh resilioops-20261221T060000Z.dump a specific backup
set -euo pipefail
FILE="${1:-latest}"
DIR="$(cd "$(dirname "$0")" && pwd)"
START=$(date +%s)
kubectl delete job -n resilioops postgres-restore --ignore-not-found
sed "s/value: latest/value: \"$FILE\"/" "$DIR/restore-job.yaml" | kubectl apply -f -
if ! kubectl wait -n resilioops --for=condition=complete job/postgres-restore --timeout=600s; then
  kubectl logs -n resilioops job/postgres-restore --all-containers --tail=30
  exit 1
fi
kubectl logs -n resilioops job/postgres-restore --all-containers
echo "Restore took $(( $(date +%s) - START ))s"
