#!/bin/sh
# Schema revision and row count of every table, compared with a reference.
#   compare.sh <database> [reference-database]     reference defaults to the live database
#   compare.sh <database> @<counts-file>           compare with counts saved earlier
#   compare.sh --save <database> <counts-file>     save counts for a later comparison
# Exit 1 if the revision differs, a table is missing, or any table has fewer rows than the
# reference.
set -eu

rows() {
  q=$(psql -d "$1" -tA -c "
    SELECT string_agg(format('SELECT %L AS t, count(*)::text AS n FROM %I', table_name, table_name),
                      ' UNION ALL ' ORDER BY table_name)
    FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'")
  psql -d "$1" -tA -F' ' -c "$q UNION ALL SELECT '~alembic_version', version_num FROM alembic_version" | sort
}

if [ "${1:-}" = "--save" ]; then
  rows "${2:?database}" > "${3:?counts file}"
  exit 0
fi
DB="${1:?usage: compare.sh <database> [reference-database | @counts-file]}"
REF="${2:-${PGDATABASE:-sci}}"
A=$(mktemp); B=$(mktemp)
rows "$DB" > "$A"
case "$REF" in
  @*) sort "${REF#@}" > "$B"; REF_LABEL="before backup" ;;
  *)  rows "$REF" > "$B"; REF_LABEL="$REF" ;;
esac
printf '%-34s %14s %14s\n' table "$DB" "$REF_LABEL"
join -a1 -a2 -e MISSING -o 0,1.2,2.2 "$A" "$B" | while read -r t n m; do
  flag=""
  if [ "$t" = "~alembic_version" ]; then
    if [ "$n" != "$m" ]; then flag="  <-- revision differs"; fi
  elif [ "$n" = MISSING ]; then flag="  <-- missing"
  elif [ "$m" != MISSING ] && [ "$n" -lt "$m" ]; then flag="  <-- fewer rows"; fi
  printf '%-34s %14s %14s%s\n' "$t" "$n" "$m" "$flag"
  if [ -n "$flag" ]; then echo x >> "$A.bad"; fi
done
STATUS=0
if [ -f "$A.bad" ]; then STATUS=1; fi
rm -f "$A" "$B" "$A.bad"
if [ $STATUS -eq 0 ]; then echo "OK: same revision, no table missing or with fewer rows"; else echo "MISMATCH" >&2; fi
exit $STATUS
