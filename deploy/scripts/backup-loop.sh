#!/bin/sh
# The backup service's main process: one backup every BACKUP_INTERVAL_HOURS (default 24).
# A failed backup is logged and retried at the next interval; the container keeps running.
set -u
HOURS="${BACKUP_INTERVAL_HOURS:-24}"
until pg_isready -q; do sleep 2; done
while true; do
  /scripts/backup.sh || echo "BACKUP FAILED at $(date -u +%FT%TZ)" >&2
  sleep $((HOURS * 3600))
done
