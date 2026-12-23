#!/usr/bin/env bash
# End-to-end check of a running production stack (deploy/compose.prod.yml).
#   deploy/smoke-test.sh [base-url]           default http://127.0.0.1:${HTTP_PORT:-8080}
# Needs the same environment as `docker compose` (COMPOSE_FILE / --env-file values exported),
# because it checks the database roles from inside the db container.
# Creates one throwaway account and workspace; run it against staging, not production.
set -euo pipefail
BASE="${1:-http://127.0.0.1:${HTTP_PORT:-8080}}"
API="$BASE/api/v1"
DC=(docker compose -f "$(dirname "$0")/compose.prod.yml")
JAR="$(mktemp)"; trap 'rm -f "$JAR"' EXIT
pass() { printf '  ok   %s\n' "$1"; }
fail() { printf '  FAIL %s\n' "$1" >&2; exit 1; }
code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }

echo "smoke test against $BASE"
[ "$(code "$BASE/healthz")" = 200 ] && pass "web is up" || fail "web /healthz"
ready=$(curl -s "$API/health/ready")
grep -q '"status":"ready"' <<<"$ready" && pass "API ready: $ready" || fail "API not ready: $ready"

headers=$(curl -sI "$BASE/")
for h in content-security-policy x-content-type-options x-frame-options referrer-policy; do
  grep -qi "^$h:" <<<"$headers" && pass "header $h" || fail "missing header $h"
done
grep -qi '^server: nginx/' <<<"$headers" && fail "nginx version exposed" || pass "server version hidden"
[ "$(code "$API/metrics")" = 404 ] && pass "metrics not reachable through the web server" || fail "metrics exposed"
[ "$(code -X POST "$API/billing/webhooks/stripe" -d '{}')" = 400 ] && pass "unsigned webhook rejected" || fail "webhook accepted without signature"

EMAIL="smoke-$(date +%s)-$RANDOM@smoke.test"
PW="Smoke-$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
[ "$(code -X POST "$API/auth/register" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PW\",\"full_name\":\"Smoke Test\"}")" = 202 ] \
  && pass "register" || fail "register"
# No mailbox in a smoke test: mark this one account verified directly
"${DC[@]}" exec -T db psql -qtA -U postgres -d "${SCI_DATABASE:-sci}" \
  -c "UPDATE users SET email_verified_at = now() WHERE email = '$EMAIL'" >/dev/null
[ "$(code -c "$JAR" -X POST "$API/auth/login" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PW\"}")" = 200 ] && pass "sign in" || fail "sign in"
CSRF=$(awk '$6 ~ /csrf/ {print $7}' "$JAR")
[ -n "$CSRF" ] && pass "session and CSRF cookies set" || fail "no CSRF cookie (Secure cookie over plain http?)"
H=(-b "$JAR" -c "$JAR" -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF")
[ "$(code "${H[@]}" -X POST "$API/organizations" \
  -d '{"name":"Smoke Test Ltd","country":"DE","default_currency":"EUR","timezone":"Europe/Berlin"}')" = 201 ] \
  && pass "workspace created" || fail "create workspace"
plan=$(curl -s "${H[@]}" "$API/billing")
grep -q '"code":"starter"' <<<"$plan" && pass "new workspace on the starter plan" || fail "billing: $plan"
[ "$(code "${H[@]}" -X POST "$API/exchange-rates" \
  -d '{"base_currency":"USD","quote_currency":"EUR","rate":"0.92","effective_date":"2026-01-01"}')" = 201 ] \
  && pass "exchange rate saved" || fail "exchange rate"

# Row-level security with the real roles: the app role sees nothing without a workspace set
app_rows=$("${DC[@]}" exec -T db sh -c 'PGPASSWORD="$SCI_APP_PASSWORD" psql -qtA -h 127.0.0.1 -U sci_app -d "${SCI_DATABASE:-sci}" -c "SELECT count(*) FROM exchange_rates"')
all_rows=$("${DC[@]}" exec -T db psql -qtA -U postgres -d "${SCI_DATABASE:-sci}" -c "SELECT count(*) FROM exchange_rates")
[ "$app_rows" = 0 ] && [ "$all_rows" -ge 1 ] && pass "RLS: app role sees 0 of $all_rows rows without a workspace" \
  || fail "RLS: app role saw $app_rows rows"
attrs=$("${DC[@]}" exec -T db psql -qtA -U postgres -c "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname IN ('sci_app','sci_owner')" | sort -u)
[ "$attrs" = f ] && pass "app and owner roles are not superusers and can't bypass RLS" || fail "role attributes"
echo "smoke test passed"
