#!/bin/sh
# Prove backups can be restored: back up now, restore into a scratch database, compare it
# with the live one, then drop the scratch database. Run it regularly (e.g. monthly) and in CI.
set -eu
SCRATCH="sci_drill_$(date -u +%Y%m%d%H%M%S)"
BEFORE=$(mktemp)
trap 'psql -d postgres -qc "DROP DATABASE IF EXISTS \"$SCRATCH\"" >/dev/null; rm -f "$BEFORE"' EXIT
# Count first: rows written while the backup runs can only add to the restored copy
/scripts/compare.sh --save "${PGDATABASE:-sci}" "$BEFORE"
/scripts/backup.sh
LATEST=$(ls -1t "${BACKUP_DIR:-/backups}"/db-*.dump | head -1)
/scripts/restore.sh "$LATEST" "$SCRATCH" > /dev/null
/scripts/compare.sh "$SCRATCH" "@$BEFORE"
echo "restore drill passed with $LATEST"
