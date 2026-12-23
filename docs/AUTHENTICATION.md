# Authentication and access control

Accounts, sessions and roles are built into the API (decision D2 in `ARCHITECTURE.md`): no
outside identity provider, so it runs the same locally, in CI and in production.

## Accounts

| Endpoint (`/api/v1`) | What it does |
|----------------------|--------------|
| `POST /auth/register` | Creates an account and emails a confirmation link. Answers the same whether or not the address already has an account; the real owner gets a notice instead |
| `POST /auth/verify-email` · `POST /auth/resend-verification` | Confirm the address (single-use link, 48 h) |
| `POST /auth/login` | Signs in; sets the session and CSRF cookies; returns the user, memberships and `csrf_token` |
| `POST /auth/logout` · `POST /auth/logout-all` | Ends this session, or every session of the account |
| `GET\|PATCH /auth/me` | Profile, memberships and active organization |
| `POST /auth/change-password` | Needs the current password; ends the account's other sessions |
| `POST /auth/forgot-password` · `POST /auth/reset-password` | Emailed single-use link (60 min); a reset ends every session and clears a lockout |
| `GET /auth/sessions` · `DELETE /auth/sessions/{id}` | See and end sessions on other devices |
| `POST /auth/active-organization` | Switch organization (membership checked) |
| `DELETE /auth/me` | Delete the account (password required; refused while the user is an organization's only owner) |

Deleting an account removes the email, name and password and ends memberships and sessions. The
row is kept, anonymised, so audit history still points at it; the address can register again.

## Passwords

- **scrypt** (Python standard library) with OWASP parameters N=2^14, r=8, p=5 (~16 MiB, ~170 ms).
  Argon2id was the first choice, but it needs a native dependency; OWASP lists scrypt as the
  alternative. Hashes record their parameters; logins upgrade old hashes automatically.
- Policy follows NIST SP 800-63B: at least 12 characters (`PASSWORD_MIN_LENGTH`), up to 256, no
  composition rules; passwords containing the email name or with fewer than 4 distinct
  characters are refused.
- Signing in with an unknown email costs the same time as a wrong password, and both give the
  same message.

## Sessions

- A session is a random 256-bit token. The browser holds it in an `HttpOnly`, `SameSite=Lax`
  cookie (`Secure` everywhere except `APP_ENV` development/testing; override with
  `COOKIE_SECURE`). The database stores only its SHA-256 hash.
- Lifetime 14 days (`SESSION_TTL_HOURS`), ended after 72 h unused (`SESSION_IDLE_HOURS`).
  Revocation takes effect on the next request.
- API clients can send the same token as `Authorization: Bearer <token>`.
- Sessions were chosen over JWTs because they can be revoked instantly and carry no claims that
  go stale (for example, a role that was just removed).

## CSRF

Cookie-authenticated `POST`, `PUT`, `PATCH` and `DELETE` requests must send `X-CSRF-Token`
equal to the `sci_csrf` cookie (double submit). Login returns the token. Bearer requests are
exempt, because browsers never attach that header automatically. `SameSite=Lax` adds a second
layer.

## Abuse protection

- Per-IP rate limit on register, login, verification, reset and password change: 20 a minute
  (`AUTH_RATE_LIMIT_PER_MINUTE`). In memory for now: correct for one API process; Phase 5 moves
  it to Redis so it holds across instances.
- Per-account lockout after 5 failures for 15 minutes (`LOGIN_MAX_FAILURES`,
  `LOGIN_LOCK_MINUTES`), stored in the database so it holds across instances.

## Email

`EMAIL_BACKEND=log` (default) records account emails in the log instead of sending them; links
appear in the log only in development and testing. For real delivery set `EMAIL_BACKEND=smtp`
with `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `EMAIL_FROM`; any SMTP
provider works (Amazon SES, Postmark, SendGrid, Mailgun). Links in emails start with
`PUBLIC_APP_URL`. **Not tested against a real SMTP provider yet**; no account is configured.

## Organizations and roles

The active organization comes from the session, and the membership is re-checked on every
request. An organization id sent by the client is used only to switch, after the membership
check, and switching answers "not found" for both "doesn't exist" and "not yours".

| Endpoint (`/api/v1`) | Permission |
|----------------------|------------|
| `POST /organizations` | any signed-in user with a confirmed email; becomes OWNER |
| `GET /organizations/current` | `org.view`; includes your role and permissions |
| `PATCH /organizations/current` | `org.manage` (name, country, currency, time zone, units, tax jurisdiction) |
| `GET /organizations/current/members` | `members.view` |
| `PATCH\|DELETE /organizations/current/members/{id}` | `members.manage`; anyone may remove themselves |
| `POST\|GET /organizations/current/invitations`, `DELETE …/{id}` | `members.manage` |
| `POST /invitations/accept` | signed in as the invited address, confirmed |
| `GET /organizations/current/audit-log` | `audit.view` |

Endpoints ask for a **permission**, never a role; `app/auth/permissions.py` maps roles to
permissions in one table:

| Role | Permissions |
|------|-------------|
| OWNER | everything |
| ADMIN | everything except `org.billing` and `org.delete` |
| PROCUREMENT_MANAGER | view + BOM, suppliers, sourcing, RFQs, create and approve POs, documents, AI, send supplier messages |
| PROCUREMENT_OFFICER | view + sourcing, RFQs, create POs (not approve), AI |
| INVENTORY_MANAGER | view + BOM, inventory, ROQ |
| LOGISTICS_MANAGER | view + logistics |
| VIEWER | view only (`org.view`, `members.view`, `data.view`) |

Rules:
- Only an owner can grant ownership, change an owner's role or remove an owner.
- An organization always keeps at least one active owner: the last owner cannot step down,
  leave or delete their account.
- Invitations expire after 7 days (`INVITATION_TTL_DAYS`), are single use, work only for the
  invited address, and re-inviting replaces the pending one.
- A removed member loses access on their next request.
- Suspension is a platform-operator action, not an API endpoint:
  `python scripts/set_organization_status.py <slug> suspended|active`. Members of a suspended
  organization can sign in but get 403 inside it.
- Membership, role, invitation, login, password and session events go to `audit_logs`.
- **First member of an organization with no members** (the one migration 0002 created from
  existing data, or the seeded demo organization): a platform operator runs
  `python scripts/invite_member.py <slug> <email> [ROLE]` (default `OWNER`). It prints an
  invitation link; the person signs up or signs in with that address and accepts.

## Web app

The React app (`frontend/src/auth/`) uses the same cookies as any browser client:

- Every request is same-origin (Vite proxies `/api` in development; serve both behind one
  origin in production) with `credentials: 'same-origin'`. The session cookie is HttpOnly
  and never touched by JavaScript.
- Unsafe methods echo the `sci_csrf` cookie in `X-CSRF-Token` (`api/client.ts`).
- A 401 from any call fires `sci:session-expired`; the app returns to sign-in with a notice.
- Hash routes match the links in emails: `#sign-in`, `#register`, `#forgot-password`,
  `#reset-password?token=`, `#verify-email?token=`, `#accept-invitation?token=`. Email links work
  signed in or out; an invitation asks the person to sign in first.
- Signed in with no active organization: onboarding creates one (country, currency, time zone,
  units and tax region default from the browser). With several, a workspace switcher in the
  sidebar changes the session's active organization and reloads every page.
- Team, Settings and Your account pages cover members and roles, invitations, organization
  details, the audit log, profile, password and active sessions. Buttons a role cannot use are
  hidden (the server still enforces every permission).

## Not done yet

- Google and Microsoft sign-in (OAuth) and TOTP MFA: `users.mfa_secret` and the session model
  are ready for them; not implemented.
- The invitation page does not show which organization the link is for before accepting
  (there is no public endpoint that reveals it for a token).
