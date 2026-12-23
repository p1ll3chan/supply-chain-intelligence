"""Payment providers: Stripe Billing and Razorpay Subscriptions.

What this module does:
- Starts a hosted checkout (Stripe Checkout / Razorpay subscription link). Card details are
  entered on the provider's page and never reach this application.
- Verifies webhook signatures (Stripe: HMAC-SHA256 over "timestamp.body" with a 5-minute
  tolerance; Razorpay: HMAC-SHA256 over the raw body) before anything is trusted.
- Turns provider events into a plan for an organization (see apply_event in billing/events.py).

Tested against signed sample payloads and a mocked HTTP layer, following each provider's
published API. It has not been run against live Stripe or Razorpay accounts: do that in the
providers' test modes before taking payments (docs/SAAS_BILLING.md, "Going live").
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional

import httpx

from app.billing import Plan, plans
from app.core.config import get_settings

STRIPE_API = "https://api.stripe.com/v1"
RAZORPAY_API = "https://api.razorpay.com/v1"
STRIPE_TOLERANCE_SECONDS = 300

# Swapped in tests for an httpx.MockTransport client
http_client: Callable[[], httpx.Client] = lambda: httpx.Client(timeout=20)  # noqa: E731


class ProviderNotConfigured(Exception):
    pass


class ProviderError(Exception):
    pass


class BadSignature(Exception):
    pass


# --- plan <-> provider price ids ---------------------------------------------------------------

def provider_price_id(plan: Plan, provider: str) -> Optional[str]:
    """The provider's id for this plan's price, read from the env var the plans file names."""
    cfg = plan.providers.get(provider) or {}
    env = cfg.get("price_id_env") or cfg.get("plan_id_env")
    return (os.environ.get(env) or None) if env else None


def plan_for_price(provider: str, price_id: Optional[str]) -> Optional[Plan]:
    for plan in plans().values():
        if price_id and provider_price_id(plan, provider) == price_id:
            return plan
    return None


def configured_provider() -> Optional[str]:
    s = get_settings()
    if s.BILLING_PROVIDER == "stripe" and s.STRIPE_SECRET_KEY:
        return "stripe"
    if s.BILLING_PROVIDER == "razorpay" and s.RAZORPAY_KEY_ID and s.RAZORPAY_KEY_SECRET:
        return "razorpay"
    return None


# --- checkout ----------------------------------------------------------------------------------

@dataclass
class CheckoutLink:
    provider: str
    url: str
    reference: str


def start_checkout(plan: Plan, organization_id: int, email: str, customer_id: Optional[str]) -> CheckoutLink:
    provider = configured_provider()
    if provider is None:
        raise ProviderNotConfigured("Online payments are not set up on this platform yet. Contact support to change plans.")
    price = provider_price_id(plan, provider)
    if not plan.self_serve or not price:
        raise ProviderNotConfigured(f"The {plan.name} plan can't be bought online. Contact sales.")
    return _stripe_checkout(plan, price, organization_id, email, customer_id) if provider == "stripe" \
        else _razorpay_checkout(plan, price, organization_id)


def _stripe_checkout(plan, price, org_id, email, customer_id) -> CheckoutLink:
    s = get_settings()
    base = s.PUBLIC_APP_URL.rstrip("/")
    form = {
        "mode": "subscription",
        "line_items[0][price]": price,
        "line_items[0][quantity]": "1",
        "success_url": f"{base}/#settings?billing=success",
        "cancel_url": f"{base}/#settings?billing=cancelled",
        "client_reference_id": str(org_id),
        "metadata[organization_id]": str(org_id),
        "subscription_data[metadata][organization_id]": str(org_id),
        "subscription_data[metadata][plan]": plan.code,
    }
    if customer_id:
        form["customer"] = customer_id
    else:
        form["customer_email"] = email
    data = _call("POST", f"{STRIPE_API}/checkout/sessions", auth=(s.STRIPE_SECRET_KEY, ""), data=form)
    return CheckoutLink("stripe", data["url"], data["id"])


def _razorpay_checkout(plan, plan_id, org_id) -> CheckoutLink:
    s = get_settings()
    body = {"plan_id": plan_id, "total_count": 120, "customer_notify": 1,
            "notes": {"organization_id": str(org_id), "plan": plan.code}}
    data = _call("POST", f"{RAZORPAY_API}/subscriptions", auth=(s.RAZORPAY_KEY_ID, s.RAZORPAY_KEY_SECRET), json=body)
    return CheckoutLink("razorpay", data["short_url"], data["id"])


def billing_portal(customer_id: str) -> str:
    """Stripe's customer portal (update card, invoices, cancel). Razorpay has no equivalent."""
    s = get_settings()
    if configured_provider() != "stripe":
        raise ProviderNotConfigured("Manage this subscription from the link in your payment emails, or contact support.")
    data = _call("POST", f"{STRIPE_API}/billing_portal/sessions", auth=(s.STRIPE_SECRET_KEY, ""),
                 data={"customer": customer_id, "return_url": f"{s.PUBLIC_APP_URL.rstrip('/')}/#settings"})
    return data["url"]


def _call(method: str, url: str, **kwargs) -> Dict:
    try:
        with http_client() as client:
            r = client.request(method, url, **kwargs)
    except httpx.HTTPError as e:
        raise ProviderError(f"Couldn't reach the payment provider: {type(e).__name__}") from e
    if r.status_code >= 400:
        try:
            message = r.json().get("error", {}).get("message") or r.json().get("error", {}).get("description")
        except ValueError:
            message = None
        raise ProviderError(f"The payment provider refused the request ({r.status_code}): {message or 'no details'}")
    return r.json()


# --- webhook signatures --------------------------------------------------------------------------

def verify_stripe(raw_body: bytes, header: Optional[str], secret: str, now: Optional[float] = None) -> None:
    if not secret:
        raise BadSignature("Stripe webhooks are not configured")
    parts: Dict[str, list] = {}
    for item in (header or "").split(","):
        k, _, v = item.strip().partition("=")
        parts.setdefault(k, []).append(v)
    try:
        timestamp = int(parts["t"][0])
    except (KeyError, ValueError, IndexError):
        raise BadSignature("missing timestamp")
    if abs((now or time.time()) - timestamp) > STRIPE_TOLERANCE_SECONDS:
        raise BadSignature("timestamp outside tolerance")
    expected = hmac.new(secret.encode(), f"{timestamp}.".encode() + raw_body, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, sig) for sig in parts.get("v1", [])):
        raise BadSignature("signature mismatch")


def verify_razorpay(raw_body: bytes, header: Optional[str], secret: str) -> None:
    if not secret:
        raise BadSignature("Razorpay webhooks are not configured")
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not header or not hmac.compare_digest(expected, header.strip()):
        raise BadSignature("signature mismatch")
