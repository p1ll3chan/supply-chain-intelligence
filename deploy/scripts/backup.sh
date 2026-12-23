#!/bin/sh
# One backup: the database (pg_dump custom format) and, if mounted, the local file storage.
# Runs in the `backup` service (postgres image, same major version as the database).
#   BACKUP_DIR              where to write (default /backups)
#   BACKUP_RETENTION_DAYS   delete backups older than this (default 14)
# Connection: PGHOST, PGUSER, PGPASSWORD, PGDATABASE. The superuser is used because the
# tenant tables FORCE row-level security, which would hide rows from any other role.
set -eu
DIR="${BACKUP_DIR:-/backups}"
KEEP="${BACKUP_RETENTION_DAYS:-14}"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$DIR"
umask 077                                    # backups contain every customer's data

pg_dump --format=custom --compress=6 --no-password --file "$DIR/db-$TS.dump.partial"
mv "$DIR/db-$TS.dump.partial" "$DIR/db-$TS.dump"
( cd "$DIR" && sha256sum "db-$TS.dump" > "db-$TS.dump.sha256" )

if [ -d /data/storage ] && [ -n "$(ls -A /data/storage 2>/dev/null)" ]; then
  tar -czf "$DIR/files-$TS.tar.gz.partial" -C /data/storage .
  mv "$DIR/files-$TS.tar.gz.partial" "$DIR/files-$TS.tar.gz"
  ( cd "$DIR" && sha256sum "files-$TS.tar.gz" > "files-$TS.tar.gz.sha256" )
fi

find "$DIR" -maxdepth 1 -type f \( -name 'db-*' -o -name 'files-*' \) -mtime +"$KEEP" -print -delete
echo "backup $TS written to $DIR ($(du -h "$DIR/db-$TS.dump" | cut -f1) database)"
