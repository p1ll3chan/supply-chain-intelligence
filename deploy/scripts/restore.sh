#!/bin/sh
# Restore a database backup into a NEW database, then report what it contains.
#   restore.sh <db-backup.dump> [target-database]
# The live database is never touched: the target must not exist. Switching the app to the
# restored database is a separate, deliberate step (docs/BACKUP_AND_RECOVERY.md).
set -eu
DUMP="${1:?usage: restore.sh <db-YYYYmmddTHHMMSSZ.dump> [target-database]}"
TARGET="${2:-sci_restore_$(date -u +%Y%m%d%H%M%S)}"
LIVE="${PGDATABASE:-sci}"
[ "$TARGET" = "$LIVE" ] && { echo "refusing to restore over the live database $LIVE" >&2; exit 2; }
if [ -f "$DUMP.sha256" ]; then
  ( cd "$(dirname "$DUMP")" && sha256sum -c "$(basename "$DUMP").sha256" )
fi
EXISTS=$(psql -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$TARGET'")
[ -n "$EXISTS" ] && { echo "database $TARGET already exists" >&2; exit 2; }

psql -v ON_ERROR_STOP=1 -d postgres -c "CREATE DATABASE \"$TARGET\" OWNER sci_owner"
pg_restore --exit-on-error --dbname "$TARGET" "$DUMP"
echo "restored $DUMP into $TARGET"
echo "Compared with the live database (an older backup has fewer rows; that is expected):"
/scripts/compare.sh "$TARGET" || true
