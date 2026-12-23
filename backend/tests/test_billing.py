"""Plans, entitlements, usage limits, subscriptions and payment webhooks."""
import hashlib
import hmac
import io
import json
import threading
import time
from datetime import date

import httpx
import pytest

from app import billing
from app.billing import providers
from app.core.config import get_settings
from app.models.component import Component
from app.models.tenancy import BillingEvent, Organization, Role, Subscription, UsageCounter
from app.tenancy import set_tenant, system_scope
from tests.conftest import TestingSessionLocal, admin_engine
from tests.test_platform_services import bom_xlsx, upload
from tests.test_tenant_isolation import member_client

WEBHOOK_SECRET = "whsec_test_only_not_a_real_secret"


@pytest.fixture()
def on_plan(db, tenant):
    def put(code):
        org = db.get(Organization, tenant["organization_id"])
        org.plan = code
        db.commit()
    return put


@pytest.fixture()
def plans_file(tmp_path, monkeypatch):
    """Use a custom plans file (small limits) for one test."""
    def write(limits, features=("supplier_scoring",)):
        path = tmp_path / "plans.json"
        path.write_text(json.dumps({"default_plan": "tiny", "plans": [
            {"code": "tiny", "name": "Tiny", "features": list(features), "limits": limits},
            {"code": "enterprise", "name": "Enterprise", "features": [], "limits": {}}]}))
        monkeypatch.setattr(get_settings(), "PLANS_FILE", str(path))
        billing._catalog.cache_clear()
    yield write
    billing._catalog.cache_clear()


@pytest.fixture()
def stripe_env(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "BILLING_PROVIDER", "stripe")
    monkeypatch.setattr(s, "STRIPE_SECRET_KEY", "sk_test_not_real")
    monkeypatch.setattr(s, "STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.setenv("STRIPE_PRICE_PROFESSIONAL", "price_pro_test")


# --- catalogue ---------------------------------------------------------------------------

def test_catalogue_has_three_plans_without_prices():
    assert list(billing.plans()) == ["starter", "professional", "enterprise"]
    raw = json.dumps([p.__dict__ for p in billing.plans().values()], default=list)
    assert "price\":" not in raw and "amount" not in raw
    assert billing.get_plan("retired-plan").code == "starter"


# --- features ------------------------------------------------------------------------------

def test_starter_has_no_ai_and_says_how_to_upgrade(client, on_plan):
    on_plan("starter")
    r = client.post("/api/v1/agent/runs", json={"goal": "Find suppliers", "context": {}})
    assert r.status_code == 402
    body = r.json()
    assert body["code"] == "feature_not_in_plan" and body["key"] == "ai_supplier_intelligence"
    assert "Starter plan" in body["detail"] and "owner" in body["detail"]
    assert client.post("/api/v1/suppliers/1/query", json={"query": "risk?"}).status_code == 402


# --- counted limits -------------------------------------------------------------------------

def test_member_seats_include_open_invitations(client, on_plan):
    on_plan("starter")                                    # 3 seats; the owner holds one
    invite = lambda e: client.post("/api/v1/organizations/current/invitations", json={"email": e, "role": "VIEWER"})  # noqa: E731
    assert invite("a@example.com").status_code == 201
    assert invite("b@example.com").status_code == 201
    third = invite("c@example.com")
    assert third.status_code == 402 and "3 team members" in third.json()["detail"]
    assert invite("a@example.com").status_code == 201    # re-inviting doesn't need a new seat


def test_supplier_limit_stops_discovery(client, db, plans_file, on_plan):
    plans_file({"suppliers": 1})
    on_plan("tiny")
    comp = Component(component_name="Gear", component_category="x", quantity_required=1, unit="pcs",
                     required_date=date(2027, 1, 1))
    db.add(comp)
    db.commit()
    r = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
    assert r.status_code == 402 and r.json()["key"] == "suppliers"
    assert client.get("/api/v1/sourcing/suppliers").json() == []     # nothing half-saved


# --- monthly allowances ---------------------------------------------------------------------

def test_bom_import_allowance_and_failed_imports_dont_count(client, db, tenant, plans_file, on_plan, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "STORAGE_LOCAL_PATH", str(tmp_path / "files"))
    from app.storage import get_storage
    get_storage.cache_clear()
    plans_file({"bom_imports_per_month": 1})
    on_plan("tiny")
    assert upload(client, b"not a spreadsheet").status_code in (400, 422)   # rejected: not counted
    assert upload(client, bom_xlsx("A")).status_code == 201
    second = upload(client, bom_xlsx("B"))
    assert second.status_code == 402 and "1 of 1" in second.json()["detail"]
    set_tenant(db, tenant["organization_id"])
    assert billing.usage(db, "bom_imports_per_month") == 1
    get_storage.cache_clear()


def test_predictions_are_counted_only_on_plans_without_them(client, db, tenant, on_plan):
    from tests.test_platform_services import _setup_po
    po = _setup_po(client, db)
    on_plan("starter")
    assert client.get(f"/api/v1/ml/purchase-orders/{po['id']}/prediction").status_code != 402
    on_plan("professional")
    client.get(f"/api/v1/ml/purchase-orders/{po['id']}/prediction")
    set_tenant(db, tenant["organization_id"])
    assert billing.usage(db, "predictions_per_month") == 1


def test_usage_is_per_organization_and_month(db, tenant, plans_file, on_plan):
    plans_file({"ai_requests_per_month": 2})
    on_plan("tiny")
    set_tenant(db, tenant["organization_id"])
    billing.consume(db, "ai_requests_per_month")
    billing.consume(db, "ai_requests_per_month")
    with pytest.raises(billing.PlanLimitReached):
        billing.consume(db, "ai_requests_per_month")
    db.commit()
    db.query(UsageCounter).update({UsageCounter.period: "2020-01"})   # last month's usage
    db.commit()
    billing.consume(db, "ai_requests_per_month")                      # a new month starts at 0


@pytest.mark.skipif(admin_engine is None, reason="real concurrency needs Postgres (TEST_DATABASE_URL)")
def test_concurrent_requests_cannot_exceed_the_allowance(tenant, plans_file):
    plans_file({"ai_requests_per_month": 5})
    s = TestingSessionLocal()
    s.get(Organization, tenant["organization_id"]).plan = "tiny"
    s.commit()
    s.close()
    results = []

    def one():
        w = TestingSessionLocal()
        set_tenant(w, tenant["organization_id"])
        try:
            billing.consume(w, "ai_requests_per_month")
            w.commit()
            results.append(True)
        except billing.PlanLimitReached:
            w.rollback()
            results.append(False)
        finally:
            w.close()

    threads = [threading.Thread(target=one) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 5


def test_overview_shows_plan_usage_and_options(client, on_plan):
    on_plan("starter")
    o = client.get("/api/v1/billing").json()
    assert o["plan"]["code"] == "starter" and o["usage"]["members"] == 1
    assert [p["code"] for p in o["plans"]] == ["starter", "professional", "enterprise"]
    assert o["payments_enabled"] is False and o["subscription"] is None


# --- checkout ----------------------------------------------------------------------------------

def test_checkout_without_a_provider_says_so(client, on_plan):
    on_plan("starter")
    r = client.post("/api/v1/billing/checkout", json={"plan": "professional"})
    assert r.status_code == 503 and "not set up" in r.json()["detail"]


def test_stripe_checkout_sends_the_organization_and_price(client, tenant, on_plan, stripe_env, monkeypatch):
    on_plan("starter")
    seen = {}

    def handler(request: httpx.Request):
        seen["url"], seen["form"] = str(request.url), dict(httpx.QueryParams(request.content.decode()))
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"id": "cs_test_1", "url": "https://checkout.stripe.com/c/pay/cs_test_1"})

    monkeypatch.setattr(providers, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    r = client.post("/api/v1/billing/checkout", json={"plan": "professional"})
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.com/")
    f = seen["form"]
    assert seen["url"] == "https://api.stripe.com/v1/checkout/sessions" and seen["auth"].startswith("Basic ")
    assert f["line_items[0][price]"] == "price_pro_test" and f["mode"] == "subscription"
    assert f["subscription_data[metadata][organization_id]"] == str(tenant["organization_id"])
    assert f["customer_email"] == "owner@tests.example"
    assert "card" not in json.dumps(f)
    # enterprise is sold by contract, not online
    assert client.post("/api/v1/billing/checkout", json={"plan": "enterprise"}).status_code == 503


def test_provider_errors_are_reported_not_hidden(client, on_plan, stripe_env, monkeypatch):
    on_plan("starter")
    monkeypatch.setattr(providers, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(400, json={"error": {"message": "No such price"}}))))
    r = client.post("/api/v1/billing/checkout", json={"plan": "professional"})
    assert r.status_code == 502 and "No such price" in r.json()["detail"]


def test_only_the_owner_can_change_the_plan(client, tenant, on_plan):
    on_plan("starter")
    admin = member_client(tenant["organization_id"], "admin@example.com", Role.ADMIN)
    assert admin.get("/api/v1/billing").status_code == 200
    assert admin.post("/api/v1/billing/checkout", json={"plan": "professional"}).status_code == 403
    admin.close()


# --- webhooks ------------------------------------------------------------------------------------

def _stripe(client, event, secret=WEBHOOK_SECRET, ts=None):
    raw = json.dumps(event).encode()
    t = int(ts or time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return client.post("/api/v1/billing/webhooks/stripe", content=raw,
                       headers={"Stripe-Signature": f"t={t},v1={sig}", "Content-Type": "application/json"})


def _sub_event(event_id, org_id, status="active", price="price_pro_test", kind="updated", created=None):
    return {"id": event_id, "type": f"customer.subscription.{kind}", "created": created or int(time.time()),
            "data": {"object": {"id": "sub_test_1", "customer": "cus_test_1", "status": status,
                                "metadata": {"organization_id": str(org_id)}, "cancel_at_period_end": False,
                                "items": {"data": [{"price": {"id": price}, "current_period_end": 1900000000}]}}}}


def _plan_of(org_id):
    s = TestingSessionLocal()
    plan = s.get(Organization, org_id).plan
    s.close()
    return plan


def test_stripe_subscription_lifecycle(anon_client, tenant, on_plan, stripe_env):
    org = tenant["organization_id"]
    on_plan("starter")
    assert _stripe(anon_client, _sub_event("evt_1", org, kind="created")).json() == {"result": "processed"}
    assert _plan_of(org) == "professional"
    assert _stripe(anon_client, _sub_event("evt_1", org, kind="created")).json() == {"result": "duplicate"}
    _stripe(anon_client, _sub_event("evt_2", org, status="past_due"))
    assert _plan_of(org) == "professional"                 # grace while the provider retries payment
    _stripe(anon_client, _sub_event("evt_3", org, status="canceled", kind="deleted"))
    assert _plan_of(org) == "starter"
    s = TestingSessionLocal()
    with system_scope(s):
        sub = s.query(Subscription).filter_by(organization_id=org).one()
        assert (sub.status, sub.provider_customer_id, sub.plan) == ("canceled", "cus_test_1", "starter")
        assert s.query(BillingEvent).count() == 3
    s.close()


def test_late_old_event_does_not_undo_a_newer_one(anon_client, tenant, on_plan, stripe_env):
    org = tenant["organization_id"]
    on_plan("starter")
    now = int(time.time())
    _stripe(anon_client, _sub_event("evt_new", org, status="canceled", kind="deleted", created=now))
    late = _stripe(anon_client, _sub_event("evt_old", org, status="active", created=now - 60))
    assert late.json() == {"result": "ignored"} and _plan_of(org) == "starter"


@pytest.mark.parametrize("tamper", ["secret", "body", "old"])
def test_stripe_webhook_signature_is_required(anon_client, tenant, on_plan, stripe_env, tamper):
    on_plan("starter")
    event = _sub_event("evt_x", tenant["organization_id"])
    if tamper == "secret":
        r = _stripe(anon_client, event, secret="whsec_wrong")
    elif tamper == "old":
        r = _stripe(anon_client, event, ts=time.time() - 3600)
    else:
        raw = json.dumps(event).encode()
        t = int(time.time())
        sig = hmac.new(WEBHOOK_SECRET.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
        r = anon_client.post("/api/v1/billing/webhooks/stripe", content=raw.replace(b"active", b"trialing"),
                             headers={"Stripe-Signature": f"t={t},v1={sig}"})
    assert r.status_code == 400 and _plan_of(tenant["organization_id"]) == "starter"


def test_events_for_unknown_organizations_or_prices_change_nothing(anon_client, tenant, on_plan, stripe_env):
    org = tenant["organization_id"]
    on_plan("starter")
    assert _stripe(anon_client, _sub_event("evt_a", 999999)).json() == {"result": "ignored"}
    _stripe(anon_client, _sub_event("evt_b", org, price="price_unknown"))
    assert _plan_of(org) == "starter"


def test_razorpay_subscription_lifecycle(anon_client, tenant, on_plan, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "RAZORPAY_WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.setenv("RAZORPAY_PLAN_PROFESSIONAL", "plan_pro_test")
    org = tenant["organization_id"]
    on_plan("starter")

    def send(event_id, event, status):
        body = {"event": event, "created_at": int(time.time()), "payload": {"subscription": {"entity": {
            "id": "sub_rzp_1", "plan_id": "plan_pro_test", "status": status, "customer_id": "cust_1",
            "current_end": 1900000000, "notes": {"organization_id": str(org)}}}}}
        raw = json.dumps(body).encode()
        sig = hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
        return anon_client.post("/api/v1/billing/webhooks/razorpay", content=raw,
                                headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": event_id})

    assert send("rzp_1", "subscription.activated", "active").json() == {"result": "processed"}
    assert _plan_of(org) == "professional"
    assert send("rzp_2", "subscription.cancelled", "cancelled").json() == {"result": "processed"}
    assert _plan_of(org) == "starter"
    bad = anon_client.post("/api/v1/billing/webhooks/razorpay", content=b"{}",
                           headers={"X-Razorpay-Signature": "00", "X-Razorpay-Event-Id": "rzp_3"})
    assert bad.status_code == 400


def test_staff_can_set_a_plan_by_hand(db, tenant):
    from app.billing.events import set_plan_manually
    set_plan_manually(db, tenant["organization_id"], "professional", actor="test")
    assert _plan_of(tenant["organization_id"]) == "professional"
    with pytest.raises(ValueError):
        set_plan_manually(db, tenant["organization_id"], "platinum", actor="test")


# --- AI execution log ------------------------------------------------------------------------------

class _FakeLLM:
    """Stands in for the agent model: one summary step, with token counts like OpenAI reports."""
    model = "vendor/test-model"

    def step(self, messages, tools):
        self.tokens_in = (getattr(self, "tokens_in", 0) or 0) + 120
        self.tokens_out = (getattr(self, "tokens_out", 0) or 0) + 30
        return {"content": "Nothing to do.", "tool_calls": []}


def test_ai_requests_are_logged_and_summarised(client, db, tenant):
    from app.api.routes.agent import get_agent_llm
    from app.main import app
    from app.models.tenancy import AIUsageEvent
    fake = _FakeLLM()
    fake.tokens_in = 1000                     # earlier requests on a shared provider object
    app.dependency_overrides[get_agent_llm] = lambda: fake
    try:
        r = client.post("/api/v1/agent/runs", json={"goal": "Check my orders", "context": {}})
    finally:
        app.dependency_overrides.pop(get_agent_llm, None)
    assert r.status_code == 201, r.text
    ev = db.query(AIUsageEvent).one()
    assert (ev.feature, ev.status, ev.model, ev.user_id) == ("agent", "ok", "vendor/test-model", tenant["user_id"])
    assert (ev.input_tokens, ev.output_tokens) == (120, 30)        # this request only
    summary = client.get("/api/v1/billing/ai-usage").json()["by_feature"]
    assert summary == [{"feature": "agent", "status": "ok", "requests": 1, "input_tokens": 120,
                        "output_tokens": 30, "avg_latency_ms": summary[0]["avg_latency_ms"]}]
    from tests.test_platform_services import second_org_client
    other, _ = second_org_client()
    assert other.get("/api/v1/billing/ai-usage").json()["by_feature"] == []
    other.close()


def test_failed_ai_request_is_logged_and_answered_normally(client, db, monkeypatch):
    from app.api.routes import rag
    from app.models.tenancy import AIUsageEvent

    class Model:
        model_label = "vendor/report-model"

        def generate_response(self, prompt):
            raise AssertionError("not reached")

    monkeypatch.setattr(rag, "_report_llm", lambda db: Model())
    r = client.post("/api/v1/suppliers/999999/query", json={"query": "risk?"})
    assert r.status_code == 404                               # missing supplier, not a 500
    ev = db.query(AIUsageEvent).one()
    assert (ev.feature, ev.status, ev.model) == ("supplier_report", "error", "vendor/report-model")
