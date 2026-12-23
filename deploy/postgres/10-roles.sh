#!/bin/sh
# Runs once, when the database volume is first created (docker-entrypoint-initdb.d).
# Two roles, so row-level security actually applies to the application:
#   sci_owner  owns the schema and runs migrations
#   sci_app    the API and worker; no SUPERUSER, no BYPASSRLS, only data privileges
set -eu
: "${SCI_OWNER_PASSWORD:?set SCI_OWNER_PASSWORD}"
: "${SCI_APP_PASSWORD:?set SCI_APP_PASSWORD}"
DB="${SCI_DATABASE:-sci}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v owner_pw="$SCI_OWNER_PASSWORD" -v app_pw="$SCI_APP_PASSWORD" -v db="$DB" <<'SQL'
CREATE ROLE sci_owner LOGIN PASSWORD :'owner_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE sci_app   LOGIN PASSWORD :'app_pw'   NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE DATABASE :"db" OWNER sci_owner;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO sci_owner, sci_app;
\connect :"db"
ALTER SCHEMA public OWNER TO sci_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO sci_app;
-- Everything the owner creates later (every migration) is usable by the app, never alterable
ALTER DEFAULT PRIVILEGES FOR ROLE sci_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO sci_app;
ALTER DEFAULT PRIVILEGES FOR ROLE sci_owner IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO sci_app;
SQL
echo "created roles sci_owner, sci_app and database $DB"
