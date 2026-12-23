# Deployment

How the platform is built, tested, released and run in staging and production.

**Status:** the images, the production compose file, the smoke test, backups and the deploy
script have been run end to end on a local Docker host. The CI workflow and the GitHub deploy
workflow have **not run on GitHub yet** (nothing has been pushed), and no real server, domain
or TLS certificate has been set up.

## The pieces

```
           internet (TLS ends at your load balancer or host proxy)
                │
         ┌──────▼──────┐  nginx: the web app, security headers, /api proxy
         │     web     │  only container with a published port (127.0.0.1:8080 by default)
         └──────┬──────┘
         ┌──────▼──────┐        ┌──────────┐
         │     api     ├────────►  redis   │ shared rate limits
         └──────┬──────┘        └──────────┘
         ┌──────▼──────┐        ┌──────────┐
         │   worker    │        │  backup  │ pg_dump + files, every 24 h
         └──────┬──────┘        └────┬─────┘
         ┌──────▼────────────────────▼─────┐
         │ db: Postgres 16                 │ roles: sci_owner (migrations), sci_app (app)
         └─────────────────────────────────┘
  migrate: one-shot `alembic upgrade head` as sci_owner before api and worker start
```

| File | Purpose |
|------|---------|
| `backend/Dockerfile` | API and worker image: Python 3.14, exact versions from `requirements.lock`, non-root user, health check, no compiler or tests |
| `frontend/Dockerfile` | Web image: the built app on unprivileged nginx (`frontend/deploy/nginx.conf.template`) |
| `deploy/compose.prod.yml` | The stack above, for staging or production on one server |
| `deploy/.env.production.example` | Deployment values: database passwords, port, image tag, backup settings |
| `deploy/app.env.example` | Application settings (email, storage, AI, payments) |
| `deploy/postgres/10-roles.sh` | Creates the two database roles on first start |
| `deploy/deploy.sh` | Back up, pull, migrate, restart, wait for health |
| `deploy/smoke-test.sh` | Quick check of a running stack, safe on staging |
| `deploy/e2e/` | Two-organization walk-through of the definition of done, with a mail catcher; throwaway stacks only ([VERIFICATION.md](VERIFICATION.md)) |
| `deploy/scripts/` | Backup, restore, compare, restore drill (BACKUP_AND_RECOVERY.md) |
| `.github/workflows/ci.yml` | Tests, image builds, smoke test, two-organization check, restore drill; publishes images from `main` |
| `.github/workflows/deploy.yml` | Manual deploy of a published tag to staging or production |
| `docker-compose.yml` | Development only (source mounted, auto-reload, dev passwords) |

## Database roles

Row-level security only protects data from roles that are subject to it, so the stack uses two:

| Role | Used by | Can |
|------|---------|-----|
| `sci_owner` | `migrate` | Own and change the schema. `FORCE ROW LEVEL SECURITY` applies to it too; migrations set `app.system` to see every row |
| `sci_app` | `api`, `worker` | Read and write rows only, within the workspace the request sets. Not a superuser, cannot bypass RLS, cannot alter or drop tables |
| `postgres` | `backup` only | Superuser, so `pg_dump` sees every workspace's rows |

The API refuses to start in staging or production if it connects as `postgres`. Each container
receives only its own password.

## Configuration safety

With `APP_ENV=staging` or `production`, the API and the worker check their settings when they
start (`app/core/deployment.py`).

They **refuse to start** when:
- the database is SQLite, has an empty or default password, or uses the `postgres` superuser;
- in production, `PUBLIC_APP_URL` is localhost or not https, or `COOKIE_SECURE=false`;
- a payment provider is set without its webhook secret, or the provider name is unknown;
- `STORAGE_BACKEND=s3` has no bucket;
- `CORS_ORIGINS` contains `*`.

They **warn** about:
- local file storage;
- email that only goes to the log;
- no Redis;
- an open metrics endpoint;
- in staging, a localhost URL or insecure cookies.

Migrations never run at API startup outside development: `migrate` runs them once per deploy,
and the API refuses to start if the schema is behind.

## First deployment on a server

You need:
- a Linux server with Docker and the compose plugin;
- a domain;
- TLS in front of port 8080, for example Caddy or nginx on the host, or a cloud load balancer;
- an SMTP provider for account emails.

```bash
git clone https://github.com/<owner>/supply-chain-intelligence.git /srv/sci && cd /srv/sci
cp deploy/.env.production.example deploy/.env.production   # fill in; passwords: openssl rand -hex 24
cp deploy/app.env.example deploy/app.env                   # email, storage, keys
chmod 600 deploy/.env.production deploy/app.env
docker compose -f deploy/compose.prod.yml --env-file deploy/.env.production up -d --build --wait
```

Then:

1. Point the TLS proxy at `127.0.0.1:8080`. It must set `X-Forwarded-Proto` and `X-Forwarded-For`.
2. Run the smoke test against staging (it creates a throwaway account):
   ```bash
   set -a; . deploy/.env.production; set +a; deploy/smoke-test.sh https://staging.example.com
   ```
3. Create the first workspace by signing up in the browser. For an existing organization, use
   `docker compose … exec api python scripts/invite_member.py <slug> <email>`.
4. Copy backups off the server (see BACKUP_AND_RECOVERY.md).

## Releases

Every push and pull request runs CI (`.github/workflows/ci.yml`):

1. Backend tests on SQLite, then on Postgres 16 with row-level security and Redis.
2. Frontend lint, tests and production build.
3. Both production images are built and the whole stack is started. Then the smoke test and a
   backup restore drill run against it.
4. On `main`, after all of the above pass, the images are pushed to GitHub Container Registry:
   - `ghcr.io/<owner>/supply-chain-intelligence/backend:sha-<commit>` (and `:main`);
   - the same names for `frontend`.

To deploy, run the **Deploy** workflow (Actions → Deploy → Run workflow) with the environment
and the tag (`sha-abc1234`). It connects over SSH and runs `deploy/deploy.sh <tag>` on the
server, which:

1. takes a backup;
2. pulls the images (`IMAGE_PREFIX` in `.env.production` must be the GHCR name);
3. runs migrations, restarts the API, worker and web, and waits until every health check passes;
4. records the tag in `.env.production`.

If the new version doesn't become healthy, the old containers keep running and the script
prints the command to go back. Migrations only add to the schema, so the previous version runs
on the new schema (DATABASE_MIGRATIONS.md).

**GitHub setup it needs (not done yet):**
- Environments `staging` and `production`, each with these secrets:
  - `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_PATH`;
  - `DEPLOY_SSH_KEY`: a key that may only run the deploy;
  - `DEPLOY_KNOWN_HOSTS`: the output of `ssh-keyscan <host>`.
- Required reviewers on `production`, so production deploys need approval.
- The server must be able to pull from GHCR: make the packages public, or run `docker login ghcr.io`
  on the server with a read-only token.

## Staging

Staging is the same stack on a separate server (or a separate compose project and port on one
server: `COMPOSE_PROJECT_NAME=sci-staging`, its own `.env.staging` and `app.staging.env`), with
`APP_ENV=staging`, a separate database and bucket, payment providers in test mode, and the
same images. Deploy a tag to staging, run the smoke test, then deploy the same tag to production.

## Updating dependencies

Images and CI install `backend/requirements.lock` / `requirements-dev.lock`, the exact versions
the tests passed with. To upgrade:
1. install the new versions in your environment;
2. run the full test suite;
3. run `python scripts/lock_requirements.py`;
4. commit both lock files.

The lock files are generated on Linux and Python 3.14, so they include Linux-only packages
such as `uvloop`.

## Known limits

- **One server.**
  - Local file storage and the single Postgres container suit one server.
  - For more, use `STORAGE_BACKEND=s3`, a managed Postgres (point `DATABASE_URL` at it, create
    the two roles with `10-roles.sh` as a guide), and run several API containers behind the
    load balancer.
- **Retrained models are lost on redeploy.** The arrival-forecast model retrained through
  `POST /ml/train` is written inside the API container, and a redeploy restores the model
  shipped in the image. The model is shared by every workspace (MULTI_TENANCY.md).
- **Large backend image (about 970 MB).** Most of it is pandas, scikit-learn, SciPy and boto3.
- **Email must be configured for real users.** Without SMTP, sign-up verification and password
  reset links only appear in the API log.
