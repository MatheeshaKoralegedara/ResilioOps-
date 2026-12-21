#!/usr/bin/env bash
# Take a backup right now, using the same job as the schedule.
set -euo pipefail
NAME="postgres-backup-manual-$(date +%s)"
kubectl create job -n resilioops --from=cronjob/postgres-backup "$NAME"
kubectl wait -n resilioops --for=condition=complete "job/$NAME" --timeout=600s || {
  kubectl logs -n resilioops "job/$NAME" --all-containers --tail=30
  exit 1
}
kubectl logs -n resilioops "job/$NAME" --all-containers
