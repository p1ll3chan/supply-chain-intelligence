# Money, plans and billing

This covers how the platform handles amounts and currencies, regional rules, per-workspace
preferences, plans and their limits, and payments for subscriptions.

**Status:** everything here is built and tested, except the parts that need a payment-provider
account. Stripe and Razorpay checkout and webhook handling follow each provider's published API
and are tested with signed sample events and a mocked HTTP layer. **Neither has been run
against a live provider account.** See [Going live](#going-live).

## Money

| Rule | Where |
|------|-------|
| Amounts are `Decimal` in Python and `NUMERIC(18,4)` in the database. Never `float` | `app/core/money.py` (`MoneyColumn`) |
| Currency codes are ISO 4217 and checked against a list of 155 | `CURRENCIES`, `normalize_currency` |
| Totals are rounded once, at the end, half-up to the currency's minor unit (JPY 0 places, KWD 3, most 2) | `line_total`, `round_money` |
| The API sends amounts as JSON numbers and accepts numbers or strings. Incoming floats are read from their shortest decimal form, so `12.1` stays `12.1` | `Amount` type |
| A purchase order keeps the currency of the quotation it came from | `purchase_orders.currency` |
| Amounts in different currencies are never added or compared without a rate | scoring, recommendations, disruption costs, PO list totals |

### Exchange rates

Workspaces record their own rates (Settings → Exchange rates, admins only). There is no rate
feed yet. A rate is "1 base = rate quote, from this date". The latest rate on or before a date
is used; if only the opposite direction is on file, its inverse is used (10 decimal places).

When an order is created in a currency other than the workspace's, it stores a snapshot:
`org_currency`, `fx_rate`, `fx_rate_date` and `total_value_org`. **Later rate changes never
alter it**, so reports on past orders stay as they were. With no rate on file the snapshot is
left empty and the order shows in its own currency only.

Comparing quotes in different currencies (scoring) converts each to the workspace currency. If a
rate is missing, scoring stops with "Add an exchange rate from X to Y" instead of guessing.

## Regional rules

`app/regional` chooses rules from the workspace's tax jurisdiction (e.g. `IN-KA`) or, failing
that, its country:

- **Generic** (every country): a "Tax ID" field, tax only when a supplier quotes a rate, HS
  codes, neutral contract wording, disputes under the buyer's local law.
- **India:** GSTIN and Udyam numbers, GST rates by HSN heading, MSME types and the MSMED Act's
  45-day payment limit, BIS standards, e-way bills, Indian law and the Arbitration and
  Conciliation Act.

Indian rules are no longer applied to other countries' workspaces. To add a country, subclass
`RegionalRules` and register it in `rules_for`.

## Preferences

Settings → Preferences, stored in `organizations.settings.preferences` and validated on save
(`app/tenancy/preferences.py`):

| Setting | Default | Used by |
|---------|---------|---------|
| Scoring weights (must total 100) | price 30, lead time 20, quality 25, financial stability 15, MOQ 10 | supplier scoring when no weights are given |
| Watch at delay probability | 60% | disruption alerts |
| Days late before action | 0 | disruption alerts |
| AI on/off | on | supplier reports, procurement agent |
| Report and agent model | platform default | must be in `AI_ALLOWED_MODELS` |
| Default payment days | 45 | generated paperwork (Indian micro and small suppliers stay capped at 45) |

Turning AI off means supplier reports and the agent use built-in rules only, and no workspace
data is sent to an AI provider.

## Plans and limits

Plans live in `backend/app/billing/plans.json` (or the file `PLANS_FILE` names). They hold
features and limits, **not prices**: prices live in the payment provider, and the plans file
only names the environment variable that holds each provider's price id.

| | Starter | Professional | Enterprise |
|--|--|--|--|
| Team members (incl. open invitations) | 3 | 25 | unlimited |
| Suppliers | 50 | 1,000 | unlimited |
| BOM imports / month | 5 | 200 | unlimited |
| Delivery predictions / month | 100 | unlimited | unlimited |
| AI requests / month | none | 500 | 10,000 |
| Bought online | — | yes | by contract |

New workspaces start on the plan named by `default_plan` (Starter). Workspaces that existed
before limits were introduced were moved to Professional by migration `0007`, so nobody lost
features. An unknown plan code (for example a retired plan) is treated as the default plan.

**How limits are enforced** (`app/billing/__init__.py`):

- `require_feature` before AI reports and agent runs.
- `check_count` for members (invitations hold a seat; re-inviting the same address does not take
  another) and suppliers (discovery, import, registry).
- `consume` for monthly allowances: one atomic `UPDATE … WHERE count < limit`, so concurrent
  requests can't exceed the limit (tested with 12 threads on Postgres). Counters are per
  workspace and per calendar month (UTC). A BOM import that fails is not counted.
- Over a limit the API answers **402** with `{detail, code, plan, key, limit}`; `detail` says
  what ran out and that the workspace owner can change the plan.

Feature flags that **gate nothing yet**: `roq_automation`, `dedicated_integrations`,
`advanced_analytics`, `custom_permissions`, `advanced_automation`, `priority_support`. Fleetbase
deliveries are not gated by plan.

## Payments

### Choosing a provider

| | Stripe Billing | Razorpay Subscriptions |
|--|--|--|
| Best for | Customers paying in many currencies worldwide | Indian businesses paying in INR |
| Payment methods | Cards, wallets, bank debits in many countries | Cards, UPI AutoPay, Indian net banking and e-mandates |
| Self-service portal (card change, invoices, cancel) | Yes (Customer Portal) | No hosted equivalent; customers use the links in Razorpay's emails |
| India | Check current availability for Indian-registered accounts before choosing | Built for India, including RBI rules for recurring payments |
| Integration here | Checkout Session, Customer Portal, webhooks | Subscription link (`short_url`), webhooks |

**Recommendation:** Razorpay if most customers are Indian companies paying in rupees; Stripe for
an international customer base. Only one provider is active at a time (`BILLING_PROVIDER`).
Supporting both side by side would need provider choice per workspace; it isn't built.

### What happens

1. The owner picks a plan under Settings → Plan and usage. `POST /billing/checkout` asks the
   provider for a hosted checkout page and returns its URL. The workspace id goes into the
   provider's metadata (Stripe) or notes (Razorpay).
2. The customer pays on the provider's page. **Card details never reach this application** and
   nothing card-related is stored.
3. The provider calls `POST /billing/webhooks/stripe` or `/billing/webhooks/razorpay`. These are
   public URLs; the request is rejected unless its signature verifies:
   - Stripe: `Stripe-Signature` (`t=…,v1=…`), HMAC-SHA256 over `timestamp.body`, and the
     timestamp must be within 5 minutes.
   - Razorpay: `X-Razorpay-Signature`, HMAC-SHA256 over the body.
4. Each event is recorded once in `billing_events` (provider + event id); a repeated delivery
   is answered `duplicate` and changes nothing. An event older than the last one applied to the
   subscription is ignored, so late retries can't undo newer changes.
5. The subscription status decides the plan:
   - `active`, `trialing`, `past_due` (while the provider retries payment): the plan bought.
   - `canceled`, `unpaid`, `incomplete_expired`, `halted`, `completed`, `expired`: back to the
     default plan.
   - An unknown price id leaves the plan unchanged and is noted on the event.
   Every plan change is written to the audit log.

A workspace id in an event is used only if that workspace exists; otherwise the event is matched
by the provider's subscription id, or ignored.

### Changing plans by hand

For contracts, invoices and trials outside the provider:

```bash
python scripts/set_plan.py --list
python scripts/set_plan.py <workspace-slug> enterprise
```

A workspace that pays online is overwritten by the provider's next event.

### Going live

Before taking real payments:

1. Create the account in **test mode** and the Professional price (Stripe) or plan (Razorpay).
2. Set `BILLING_PROVIDER`, the API keys, the webhook secret and the price/plan id variable named
   in `plans.json`.
3. Point the provider's webhook at `https://<your-api>/api/v1/billing/webhooks/<provider>`.
   Stripe events used: `checkout.session.completed`, `customer.subscription.created|updated|deleted`.
   Razorpay events used: `subscription.activated|charged|pending|halted|cancelled|completed`.
4. Run a test purchase, a failed payment and a cancellation, and check the plan changes under
   Settings → Plan and usage and in the audit log.
5. Only then switch to live keys.

## AI usage log

Every AI request (supplier report or agent run) writes a row to `ai_usage_events`: who, which
feature and model, outcome (`ok`, `error`, `offline`), time taken and tokens when the provider
reports them. Prompts and answers are not stored there. Settings → Plan and usage shows the last
30 days (`GET /billing/ai-usage`).
