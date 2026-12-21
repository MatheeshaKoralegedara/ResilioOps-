#!/usr/bin/env bash
# Store the Backblaze B2 keys in the backup-storage Secret, then check that they work.
# The keys are typed at a hidden prompt, so they never appear on screen or in shell history.
set -euo pipefail

NS=resilioops

read -rp  "B2 keyID: " KEY_ID
read -rsp "B2 applicationKey (hidden): " APP_KEY; echo
read -rp  "Bucket name: " BUCKET

if [ -z "$KEY_ID" ] || [ -z "$APP_KEY" ] || [ -z "$BUCKET" ]; then
  echo "All three values are needed." >&2
  exit 1
fi

# create or replace, so the script can be run again to change the keys
kubectl create secret generic backup-storage -n "$NS" \
  --from-literal=RCLONE_CONFIG_OFFSITE_TYPE=b2 \
  --from-literal=RCLONE_CONFIG_OFFSITE_ACCOUNT="$KEY_ID" \
  --from-literal=RCLONE_CONFIG_OFFSITE_KEY="$APP_KEY" \
  --from-literal=RCLONE_CONFIG_OFFSITE_HARD_DELETE=true \
  --from-literal=BACKUP_TARGET="offsite:$BUCKET/postgres" \
  --dry-run=client -o yaml | kubectl apply -f -
unset APP_KEY

echo "Checking that the keys can write to and delete from the bucket..."
POD="b2-check-$(date +%s)"
# $BACKUP_TARGET is expanded inside the pod, from the Secret
# shellcheck disable=SC2016
kubectl run "$POD" -n "$NS" --rm -i --restart=Never --quiet --pod-running-timeout=5m \
  --image=rclone/rclone:1.76.1 \
  --overrides='{"spec":{"enableServiceLinks":false,"containers":[{"name":"c","image":"rclone/rclone:1.76.1","command":["sh","-ec","export HOME=/tmp RCLONE_CONFIG=/tmp/rclone.conf; echo ok > /tmp/check.txt; rclone copyto /tmp/check.txt \"$BACKUP_TARGET/.access-check\"; rclone deletefile \"$BACKUP_TARGET/.access-check\"; echo \"B2 access OK: $BACKUP_TARGET\""],"envFrom":[{"secretRef":{"name":"backup-storage"}}]}]}}'
