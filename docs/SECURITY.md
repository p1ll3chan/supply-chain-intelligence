# Security

What protects the platform and its customers' data, where it lives in the code, and what is
still missing. Report a vulnerability privately to the maintainers, not in a public issue.

## Tenant isolation

Customers' data is separated by workspace in four layers (MULTI_TENANCY.md):

1. Every business table carries `organization_id`, and the ORM adds the current workspace to
   every query. A query without a workspace fails instead of returning everything.
2. The workspace comes from the signed-in session, never from the request body or URL. A user
   only gets a workspace they are an active member of.
3. Every route needs a permission from the role table (`app/tenancy/guard.py`). A route without
   a rule is refused, and a test checks every route has one.
4. On Postgres, row-level security enforces the same rule in the database, for an application
   role that can't bypass it (DEPLOYMENT.md, "Database roles").

Background jobs, files and notifications carry their workspace and run inside it. The
isolation tests use two workspaces and try every route with the other's ids.

## Accounts and sessions

| Control | Setting |
|---------|---------|
| Passwords | scrypt with a per-password salt; at least 12 characters |
| Brute force | account locked for 15 minutes after 5 failures; 20 auth requests per minute per IP (shared through Redis) |
| Sessions | random token, stored hashed; HttpOnly, SameSite=Lax cookie, Secure outside development; 14-day maximum, 72 hours idle; sign out everywhere |
| CSRF | double-submit token required on every state-changing request made with the session cookie |
| Email links | verification 48 h, reset 60 min, invitations 7 days; single use, stored hashed |
| Email enumeration | registration and password reset give the same answer whether or not the address exists |

## Application

- **Uploads:** size limit (`MAX_UPLOAD_MB`) is checked before reading. Files are stored under
  generated names, per workspace.
- **Webhooks:** payment and Fleetbase webhooks are public URLs that verify an HMAC signature.
  Payment events are applied once.
- **Payments:** card details are entered on the provider's page and never reach the platform.
- **AI:**
  - supplier emails and purchase orders drafted by the agent need human approval before anything
    is sent;
  - the agent's tools follow the user's permissions;
  - workspaces can turn AI off, and every AI request is logged.
- **Audit log:** sign-ins, membership, settings, preferences, plan and exchange-rate changes
  record who did what and when. Purchase-order actions are not in the audit log yet.

## Deployment

- **Configuration:** staging and production refuse to start with development settings
  (`app/core/deployment.py`, DEPLOYMENT.md).
- **Containers:**
  - run as non-root users;
  - only the web server publishes a port, on 127.0.0.1 by default;
  - the database, Redis and API are on an internal network.
- **Secrets:**
  - live in `deploy/.env.production` and `deploy/app.env` (git-ignored, mode 600);
  - each container gets only the database password it needs;
  - the API never gets the superuser's.
- **Web server:**
  - sends a Content-Security-Policy and the nosniff, frame-deny, referrer and permissions headers;
  - hides its version;
  - blocks `/api/v1/metrics` from outside.
- **Dependencies:** exact versions in `requirements.lock`, the same ones CI tests.
- **Backups:** private file mode; copying them off the server is your responsibility
  (BACKUP_AND_RECOVERY.md).

## Known gaps

| Gap | Risk | Plan |
|-----|------|------|
| No defense against prompt injection in supplier documents and web search results passed to the AI | A document could steer a report's wording. The agent can't send or buy anything without approval, which limits the damage | Mark retrieved text as untrusted in prompts, filter instructions, test with hostile documents |
| No two-factor authentication or single sign-on | Password-only accounts | TOTP, then Google/Microsoft sign-in |
| Email not delivered until SMTP is configured | Verification and reset links appear only in the log | Configure an email provider before inviting real users |
| No automated dependency or image vulnerability scanning | Known CVEs can go unnoticed | Add Dependabot and an image scanner (e.g. Trivy) to CI |
| No web application firewall or DDoS protection | Only the per-IP auth limit | Use the hosting provider's or Cloudflare's |
| Backups are not encrypted by the platform | Anyone with the files reads everything | Encrypt the off-server copy (bucket encryption, or age/GPG before upload) |
| The arrival-forecast model is shared by all workspaces | Training data from one workspace influences others' predictions | Per-workspace models (MULTI_TENANCY.md) |
