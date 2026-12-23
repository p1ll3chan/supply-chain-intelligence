#!/usr/bin/env bash
# Deploy a released image tag on the server (run from the repository checkout on the server).
#   deploy/deploy.sh <image-tag> [env-file]      env-file defaults to deploy/.env.production
#   COMPOSE_PROJECT_NAME selects the compose project if it isn't the default.
# 1. back up the database   2. pull the images   3. migrate, restart, wait until healthy.
# If the new version doesn't become healthy, it prints how to go back. Migrations only add
# (docs/DATABASE_MIGRATIONS.md), so the previous version keeps working on the new schema.
set -euo pipefail
TAG="${1:?usage: deploy.sh <image-tag> [env-file]}"
ENV_FILE="${2:-$(dirname "$0")/.env.production}"
DC=(docker compose -f "$(dirname "$0")/compose.prod.yml" --env-file "$ENV_FILE")
PREVIOUS=$(grep -E '^IMAGE_TAG=' "$ENV_FILE" | cut -d= -f2 || true)

if "${DC[@]}" ps --status running --services | grep -qx db; then
  echo "== backup before deploying"
  "${DC[@]}" exec -T backup /scripts/backup.sh
fi
export IMAGE_TAG="$TAG"
if [ "${SKIP_PULL:-0}" != 1 ]; then          # SKIP_PULL=1: images built on this host
  echo "== pulling $TAG"
  "${DC[@]}" pull api worker web migrate
fi
echo "== migrating and restarting"
"${DC[@]}" up -d --no-build --wait --wait-timeout 180 || {
  echo "!! $TAG did not become healthy. To go back:  deploy/deploy.sh ${PREVIOUS:-<previous-tag>} $ENV_FILE" >&2
  "${DC[@]}" logs --tail 50 migrate api >&2 || true
  exit 1
}
sed -i "s/^IMAGE_TAG=.*/IMAGE_TAG=$TAG/" "$ENV_FILE"
echo "== deployed $TAG (was ${PREVIOUS:-unknown})"
