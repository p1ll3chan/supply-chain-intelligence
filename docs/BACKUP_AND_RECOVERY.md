# Backup and recovery

**Status:** backups, restore and the restore drill have been run against the production stack on
a local Docker host. CI runs the drill on every push, but it has not run on GitHub yet. Copying
backups off the server is not automated: you must set that up (see below).

## What is backed up

| Data | How | Where |
|------|-----|-------|
| Database: every workspace, user, order, audit log | `pg_dump --format=custom` as the Postgres superuser (row-level security would hide rows from other roles) | `BACKUP_HOST_DIR/db-<UTC time>.dump` + `.sha256` |
| Uploaded files (local storage) | `tar.gz` of the storage volume | `BACKUP_HOST_DIR/files-<UTC time>.tar.gz` + `.sha256` |
| Uploaded files (S3) | Not by this service: turn on bucket versioning and the provider's replication or backups | the bucket |
| Configuration | Not backed up: keep `deploy/.env.production` and `deploy/app.env` in your password manager | — |

The `backup` service backs up once at start and then every `BACKUP_INTERVAL_HOURS` (default 24).
It deletes backups older than `BACKUP_RETENTION_DAYS` (default 14). Files are written
with mode 600, owned by `BACKUP_UID:BACKUP_GID`, because they contain every customer's data.

Back up on demand (also done automatically by `deploy.sh` before each deploy):

```bash
docker compose -f deploy/compose.prod.yml --env-file deploy/.env.production exec backup /scripts/backup.sh
```

## Off-server copies (you must set this up)

A backup on the same disk as the database does not survive losing the server. Copy
`BACKUP_HOST_DIR` elsewhere at least daily, for example to a bucket in another region, with
versioning and a lifecycle rule:

```bash
# cron on the host, after the backup service's daily run
aws s3 sync /srv/sci/deploy/backups s3://<backup-bucket>/sci/ --sse AES256
# or: rclone sync /srv/sci/deploy/backups remote:sci-backups
```

Use credentials that can write but not delete. The bucket's own lifecycle rule removes old
copies.

## Targets

| | Target | Basis |
|--|--|--|
| Recovery point (data that can be lost) | 24 hours | daily backups; lower `BACKUP_INTERVAL_HOURS` or use a managed Postgres with point-in-time recovery for less |
| Recovery time | about 1 hour | restore of a small database takes seconds; most of the time is a new server and DNS |

## Restoring

Restore always goes into a **new** database; the script refuses to overwrite the live one.

```bash
DC="docker compose -f deploy/compose.prod.yml --env-file deploy/.env.production"
$DC exec backup ls -1t /backups                                    # pick a backup
$DC exec backup /scripts/restore.sh /backups/db-20261223T020000Z.dump sci_restored
```

This checks the checksum, restores, and prints each table's row count beside the live
database. An older backup has fewer rows, which is expected.

To **switch the application to the restored database**:

1. Stop writers: `$DC stop api worker web`.
2. Take a last backup of the current state if it still works: `$DC exec backup /scripts/backup.sh`.
3. Swap the names:
   ```bash
   $DC exec backup psql -d postgres -c 'ALTER DATABASE sci RENAME TO sci_before_restore'
   $DC exec backup psql -d postgres -c 'ALTER DATABASE sci_restored RENAME TO sci'
   ```
   If the rename fails because of open connections, wait for the stopped containers' connections
   to close and try again.
4. Start again: `$DC up -d --wait`. The `migrate` step brings an older backup up to the current
   schema.
5. Keep `sci_before_restore` until you're sure, then drop it.

**Files:** extract the matching `files-*.tar.gz` into the storage volume:

```bash
# as root, because backup files are readable only by BACKUP_UID; then hand them to the app user
$DC run --rm --no-deps --user root --entrypoint sh -v /srv/sci/deploy/backups:/b:ro api \
  -c 'tar -xzf /b/files-20261223T020000Z.tar.gz -C /data/storage && chown -R app:app /data/storage'
```

**On a new server:** follow DEPLOYMENT.md up to the first `up` and stop before signing up. The
first start creates the roles and an empty database. Then restore into `sci_restored` and swap
as above.

## Restore drill

A backup that has never been restored is not a backup. The drill:

1. counts every table's rows in the live database;
2. takes a backup;
3. restores it into a scratch database;
4. checks that the schema revision matches and no table is missing or has fewer rows than the
   count from step 1;
5. drops the scratch database.

```bash
$DC exec backup /scripts/restore-drill.sh        # exit code 0 = passed
```

It runs in CI on every push. Run it on production monthly and after Postgres upgrades.

What was verified on the local production stack:
- the drill passes;
- a stale backup and an inflated reference count are reported as mismatches;
- a restored database keeps its grants and row-level security: the app role sees 0 rows
  without a workspace and only its own rows inside one, can't write another workspace's rows,
  and can't drop tables;
- file backups contain uploaded files and pass their checksum;
- the full procedure above: rows deleted and a file damaged on purpose, then the database
  restored and switched, the file restored, the stack restarted healthy and the app able to
  write the restored file again.
