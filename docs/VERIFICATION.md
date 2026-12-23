# Verification: two organizations, end to end

The SaaS transformation's definition of done, checked item by item on the production images
(`deploy/compose.prod.yml`) with real PostgreSQL, Redis, the worker and nginx. Nothing in the
walk-through talks to the database directly; everything goes through the public web address as
a browser would.

Last run: 23 Dec 2026, on the branch `feat/multi-tenant-saas`.

## How to run it

```bash
SP=deploy/.env.production   # or any env file for a throwaway stack
docker compose -p sci-e2e -f deploy/compose.prod.yml -f deploy/e2e/compose.e2e.yml --env-file $SP up -d --build --wait
python deploy/e2e/two_orgs.py --base http://127.0.0.1:8080 --mail http://127.0.0.1:18025 \
  --exec "docker compose -p sci-e2e -f deploy/compose.prod.yml -f deploy/e2e/compose.e2e.yml --env-file $SP exec -T api"
docker compose -p sci-e2e -f deploy/compose.prod.yml -f deploy/e2e/compose.e2e.yml --env-file $SP down -v
```

`deploy/e2e/compose.e2e.yml` adds Mailpit as the SMTP server, so verification and invitation
emails are really sent by the app and worker, and the script follows the links in them. Use
it on throwaway stacks only. CI runs the same check on every push (`stack` job).

The script creates four people with fresh addresses each run:

| Person | Org A: Indian company, INR | Org B: German company, EUR |
|--------|----------------------------|----------------------------|
| Alice | Owner | |
| Bob | | Owner |
| Carol | Procurement officer | Inventory manager |
| Dave | Viewer | |

## Results

82 checks passed, 0 failed, 1 gap (ROQ, below). Postgres and SQLite test suites, frontend
tests and the build all pass (numbers at the end).

| Definition of done | Result | How it was checked |
|--------------------|--------|--------------------|
| A new user can register | ✅ | Four sign-ups; each follows the emailed link, then signs in. Browser: sign-up, email link, sign-in |
| The user can create an organization | ✅ | Two orgs in different countries and currencies; both start on the starter plan; staff script moves one to professional |
| Another user can be invited | ✅ | Three invitations sent by email, accepted from the emailed links. Browser: accept page |
| Roles enforce the correct permissions | ✅ | Viewer can read but not import or invite; officer creates POs but can't approve them or change stock; owner approves; inventory manager sets stock |
| The same user can belong to several organizations | ✅ | Carol has a different role in each org and switches between them. Browser: workspace switcher, each workspace shows its own data and settings |
| Two organizations can't reach each other's data | ✅ | Every id from org A (component, supplier, ranking, PO, prediction, shipment, documents, messages) returns 404 for org B; org B's lists contain none of A's rows; a forged `X-Organization-Id` header changes nothing |
| BOM and supplier data stay separate | ✅ | Both orgs import BOMs and discover suppliers; lists and direct links are isolated |
| Supplier ranking still works | ✅ | RFQ → send → quotation (in INR) → scoring with the org's default weights → ranking |
| Procurement assistant still works | ✅ | Drafts the PO document and supplier email; unapproved email can't be sent; approved one is recorded as sent; a starter-plan org gets a clear 402 |
| Purchase orders still work | ✅ | Draft → approved → placed; total exact (5,000 × 138.40 = 692,000 INR) |
| ROQ recommendations still work | ⚠️ Gap | **No ROQ (reorder quantity) feature exists in the product, before or after this work.** Only a permission name and a plan flag mention it. Buyer-aware supplier recommendations were checked instead |
| Delivery tracking still works | ✅ | Shipment created, location ping, progress and ETA; org B can't post pings to A's shipment |
| Arrival and inventory predictions still work | ✅ | Delay prediction for the PO; stock levels recorded, stock-out forecast returned |
| Documents stay tenant-isolated | ✅ | Org B can't list, search or read org A's supplier documents or messages; B's own search never returns A's text |
| PostgreSQL migrations work | ✅ | The `migrate` service builds the schema from empty on every stack start; migration tests on Postgres |
| Background jobs keep tenant context | ✅ | The worker sends "PO needs approval" emails built inside org A's scope, only to org A's approver; org B's owner gets no org A notifications |
| The application runs through Docker | ✅ | The whole check runs on the production images; smoke test and restore drill pass on the same stack |
| Production configuration is documented | ✅ | [DEPLOYMENT.md](DEPLOYMENT.md), [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md), [SECURITY.md](SECURITY.md), `deploy/*.example` |
| All existing and new tests pass | ✅ | See below |

## What the check found and what was fixed

| Problem | Effect | Fix |
|---------|--------|-----|
| No way to enter stock levels | Inventory-risk predictions only worked for seed data; a real user saw "No inventory profile found" | `GET`/`PUT /components/{id}/inventory` (roles with `inventory.manage`, audited), and a Stock levels card on the Inventory Risk page; others see the levels read-only |
| Browsers report some time zones under old names (Chrome: `Asia/Calcutta`); the production image has no such names | **Every new user in India was stopped on the first screen** ("Use an IANA time zone"), and in Vietnam, Nepal, Myanmar, Ukraine, Argentina and others | The server accepts the 18 old names and stores the current one; the form shows current names |
| Errors that explain themselves showed as "Request failed: 422" | A weak password was refused without saying why | The app shows the message and the reasons ("Choose a stronger password. Don't include your email address.") |

Only the stack check found the time zone problem: the developer machine has the old names, the
slim production image does not.

## Not covered, and known gaps

- **The operational pages show every button to every role.** The server refuses what a role
  may not do ("Your role (VIEWER) does not allow this."), so nothing is exposed, but a viewer
  still sees Import, Approve and similar buttons. Workspace pages (Team, Settings) already
  hide what a role can't change.
- **No ROQ feature** (see above).
- **Real providers are not exercised:** email went to a local mail catcher, not a real mail
  service; supplier emails are recorded, never sent; AI calls used no live key (the assistant
  works without one); Stripe and Razorpay have not been run live; Fleetbase was not connected.
- **The CI and deploy workflows have not run on GitHub yet.** Everything above ran on this
  machine with the same commands.
- Gaps listed in [SECURITY.md](SECURITY.md) still apply (no two-factor sign-in, no prompt
  injection defence, PO actions not audited, and others).

## Test suites

| Suite | Result |
|-------|--------|
| Backend on SQLite | 464 passed, 9 skipped (need Postgres or Redis) |
| Backend on PostgreSQL, Redis and S3-compatible storage | 481 passed, 0 skipped |
| Frontend (vitest) | 51 passed; lint has warnings only; build OK |
| Two-organization check | 82 passed, 0 failed, 1 gap |
| Smoke test and restore drill on the same stack | passed |
