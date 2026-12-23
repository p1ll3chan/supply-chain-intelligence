"""
Cross-tenant isolation through the real API: two organizations build the same workflow, then
each tries to read, change, link to or delete the other's data by id.
"""
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth.permissions import Perm
from app.auth.tokens import hash_token, new_token, utcnow
from app.core.config import get_settings
from app.database.session import get_db
from app.integrations.fleetbase import sign
from app.main import app
from app.models.component import Component
from app.models.purchase_order import PurchaseOrder
from app.models.shipment import Shipment
from app.models.supplier import Supplier
from app.models.tenancy import Organization, OrganizationMembership, Role, User, UserSession
from app.services.agent.agent import ProcurementAgent
from app.services.embedding import MockEmbeddingProvider
from app.services.fleetbase_sync import open_fleetbase_po_ids
from app.services.vector_search import search_similar_chunks
from app.tenancy import TenantContextMissing, set_tenant, system_scope
from tests.conftest import TestingSessionLocal, override_get_db

QUOTE = {"price": 5.0, "currency": "USD", "lead_time_days": 7, "quality_score": 9.0, "moq": 500,
         "financial_stability_score": 8.5, "sustainability_score": 8.0, "payment_terms": "Net 30",
         "capacity_flexibility_score": 7.5}


def member_client(org_id: int, email: str, role: str = Role.OWNER) -> TestClient:
    s = TestingSessionLocal()
    user = User(email=email, email_verified_at=utcnow())
    s.add(user)
    s.flush()
    s.add(OrganizationMembership(user_id=user.id, organization_id=org_id, role=role))
    token = new_token()
    s.add(UserSession(user_id=user.id, token_hash=hash_token(token), active_organization_id=org_id,
                      expires_at=utcnow() + timedelta(days=1)))
    s.commit()
    s.close()
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def new_org(name: str) -> int:
    s = TestingSessionLocal()
    org = Organization(name=name, slug=name.lower().replace(" ", "-"), default_currency="USD", timezone="UTC",
                       settings={}, plan="enterprise")    # every feature; plan limits are tested in test_billing
    s.add(org)
    s.commit()
    org_id = org.id
    s.close()
    return org_id


def build_workflow(c: TestClient, org_id: int, label: str) -> dict:
    """Component -> suppliers -> RFQ -> quote -> scores -> PO -> shipment -> ping, plus a
    supplier document, a buyer profile, paperwork and an agent run."""
    s = TestingSessionLocal()
    set_tenant(s, org_id)
    comp = Component(component_name=f"Cotton Fabric {label}", component_category="Textiles",
                     quantity_required=5000, unit="m", required_date=date(2027, 2, 1))
    s.add(comp)
    s.commit()
    cid = comp.id
    s.close()
    found = c.post(f"/api/v1/components/{cid}/discover-suppliers")
    assert found.status_code == 201, found.text
    sid = found.json()[0]["supplier_id"]
    rfq = c.post("/api/v1/rfqs", json={"component_id": cid, "supplier_id": sid, "quantity_requested": 1000}).json()
    c.post(f"/api/v1/rfqs/{rfq['id']}/send")
    quote = c.post(f"/api/v1/rfqs/{rfq['id']}/response", json=QUOTE).json()
    assert c.post(f"/api/v1/components/{cid}/score-suppliers",
                  json={"weights": {"price": 50, "quality_score": 50}}).status_code in (200, 201)
    po = c.post("/api/v1/purchase-orders", json={
        "component_id": cid, "supplier_id": sid, "quotation_id": quote["id"], "quantity": 1000,
        "unit_price": 5.0, "required_inventory_date": "2027-02-01T00:00:00Z"})
    assert po.status_code == 201, po.text
    po = po.json()
    ship = c.post(f"/api/v1/purchase-orders/{po['id']}/shipment", json={
        "destination_name": f"{label} plant", "destination_latitude": 12.97, "destination_longitude": 77.59,
        "origin_latitude": 11.10, "origin_longitude": 77.34})
    assert ship.status_code == 201, ship.text
    c.post(f"/api/v1/shipments/{ship.json()['shipment_id']}/pings", json={"latitude": 12.5, "longitude": 77.5})
    doc = c.post("/api/v1/suppliers/documents", json={
        "supplier_id": sid, "title": f"{label} audit", "source_type": "news",
        "content": f"Confidential {label} audit: the mill had a strike and a fire last month."})
    assert doc.status_code in (200, 201), doc.text
    buyer = c.post("/api/v1/buyers", json={"name": label, "company_name": f"{label} Ltd",
                                          "priorities": {"cost": 0.5, "quality": 0.5}}).json()
    paper = c.post("/api/v1/paperwork", json={"doc_type": "NDA", "supplier_id": sid}).json()
    run = c.post("/api/v1/agent/runs", json={"goal": "Find suppliers", "context": {"component_id": cid}}).json()
    return {"component": cid, "supplier": sid, "rfq": rfq["id"], "quotation": quote["id"], "po": po["id"],
            "po_number": po["po_number"], "shipment": ship.json()["shipment_id"], "document": doc.json()["id"],
            "buyer": buyer["id"], "paperwork": paper["id"], "run": run["id"]}


@pytest.fixture()
def two_orgs(client):          # `client` installs the test database override
    a_id, b_id = new_org("Org A"), new_org("Org B")
    a, b = member_client(a_id, "a@example.com"), member_client(b_id, "b@example.com")
    data_a, data_b = build_workflow(a, a_id, "A"), build_workflow(b, b_id, "B")
    yield {"a": a, "b": b, "a_id": a_id, "b_id": b_id, "A": data_a, "B": data_b}
    a.close()
    b.close()


# --- reading another organization's data -----------------------------------------------------

def test_same_workflow_in_two_organizations_keeps_separate_numbering(two_orgs):
    # Both are the first PO of their organization; supplier names may repeat across organizations.
    assert two_orgs["A"]["po_number"] == two_orgs["B"]["po_number"] == "PO-000001"


LIST_ENDPOINTS = ["/api/v1/components", "/api/v1/purchase-orders", "/api/v1/sourcing/suppliers",
                  "/api/v1/buyers", "/api/v1/agent/runs", "/api/v1/paperwork", "/api/v1/messages",
                  "/api/v1/deliveries"]


@pytest.mark.parametrize("path", LIST_ENDPOINTS)
def test_lists_show_only_your_organization(two_orgs, path):
    body_a = json.dumps(two_orgs["a"].get(path).json())
    body_b = json.dumps(two_orgs["b"].get(path).json())
    assert "Org B" not in body_a and "B audit" not in body_a and "B plant" not in body_a
    assert "Cotton Fabric B" not in body_a and "Cotton Fabric A" not in body_b


def _probe(other: dict) -> list:
    """(method, path, json) calls that name the OTHER organization's ids."""
    return [
        ("GET", f"/api/v1/components/{other['component']}", None),
        ("GET", f"/api/v1/components/{other['component']}/suppliers", None),
        ("GET", f"/api/v1/components/{other['component']}/supplier-ranking", None),
        ("GET", f"/api/v1/components/{other['component']}/recommendations", None),
        ("POST", f"/api/v1/components/{other['component']}/score-suppliers", {"weights": {"price": 100}}),
        ("POST", f"/api/v1/components/{other['component']}/discover-suppliers", None),
        ("GET", f"/api/v1/purchase-orders/{other['po']}", None),
        ("PATCH", f"/api/v1/purchase-orders/{other['po']}/status", {"status": "APPROVED"}),
        ("DELETE", f"/api/v1/purchase-orders/{other['po']}", None),
        ("GET", f"/api/v1/ml/purchase-orders/{other['po']}/prediction", None),
        ("GET", f"/api/v1/purchase-orders/{other['po']}/events", None),
        ("POST", f"/api/v1/purchase-orders/{other['po']}/events",
         {"event_type": "SUPPLIER_DELAY", "event_data": {"delay_days": 3}}),
        ("GET", f"/api/v1/purchase-orders/{other['po']}/prediction-history", None),
        ("GET", f"/api/v1/purchase-orders/{other['po']}/inventory-risk", None),
        ("GET", f"/api/v1/purchase-orders/{other['po']}/tracking", None),
        ("GET", f"/api/v1/purchase-orders/{other['po']}/disruption", None),
        ("POST", f"/api/v1/purchase-orders/{other['po']}/shipment",
         {"destination_name": "x", "destination_latitude": 1, "destination_longitude": 1}),
        ("POST", f"/api/v1/shipments/{other['shipment']}/pings", {"latitude": 1, "longitude": 1}),
        ("GET", f"/api/v1/suppliers/{other['supplier']}/documents", None),
        ("POST", f"/api/v1/suppliers/{other['supplier']}/search", {"query": "strike", "top_k": 5}),
        ("POST", f"/api/v1/suppliers/{other['supplier']}/query", {"query": "What are the risks?"}),
        ("GET", f"/api/v1/sourcing/suppliers/{other['supplier']}", None),
        ("GET", f"/api/v1/buyers/{other['buyer']}", None),
        ("PATCH", f"/api/v1/buyers/{other['buyer']}", {"name": "Hijacked"}),
        ("GET", f"/api/v1/agent/runs/{other['run']}", None),
        ("GET", f"/api/v1/paperwork/{other['paperwork']}", None),
        ("PATCH", f"/api/v1/paperwork/{other['paperwork']}/status", {"status": "SENT"}),
        ("POST", f"/api/v1/rfqs/{other['rfq']}/send", None),
        ("POST", f"/api/v1/rfqs/{other['rfq']}/response", QUOTE),
        ("GET", f"/api/v1/purchase-orders/quotations/by-supplier/{other['component']}/{other['supplier']}", None),
    ]


@pytest.mark.parametrize("who,other", [("a", "B"), ("b", "A")])
def test_ids_of_another_organization_lead_nowhere(two_orgs, who, other):
    c, target = two_orgs[who], two_orgs[other]
    leaks = []
    for method, path, body in _probe(target):
        r = c.request(method, path, json=body)
        text = r.text
        if r.status_code < 400 and (f"{other} audit" in text or f"Cotton Fabric {other}" in text
                                    or f"{other} plant" in text or f"{other} Ltd" in text):
            leaks.append(f"{method} {path} -> {r.status_code}")
        elif r.status_code < 400 and method != "GET":
            leaks.append(f"{method} {path} changed data -> {r.status_code}")
        elif r.status_code < 400 and r.json() not in ([], {}, None) and "recommendations" not in r.json() \
                and "suppliers" not in path and "documents" not in path and "events" not in path \
                and "history" not in path:
            leaks.append(f"{method} {path} -> {r.status_code}: {text[:120]}")
    assert leaks == []


def test_other_organization_data_is_untouched_after_attempts(two_orgs):
    for method, path, body in _probe(two_orgs["B"]):
        two_orgs["a"].request(method, path, json=body)
    b = two_orgs["b"]
    po = b.get(f"/api/v1/purchase-orders/{two_orgs['B']['po']}")
    assert po.status_code == 200 and po.json()["status"] == "DRAFT"
    assert b.get(f"/api/v1/buyers/{two_orgs['B']['buyer']}").json()["name"] == "B"
    assert b.get(f"/api/v1/paperwork/{two_orgs['B']['paperwork']}").json()["status"] == "DRAFT"


def test_cannot_build_on_another_organizations_records(two_orgs):
    a, B = two_orgs["a"], two_orgs["B"]
    attempts = [
        ("/api/v1/purchase-orders", {"component_id": B["component"], "supplier_id": B["supplier"],
                                     "quotation_id": B["quotation"], "quantity": 10, "unit_price": 1,
                                     "required_inventory_date": "2027-02-01T00:00:00Z"}),
        ("/api/v1/rfqs", {"component_id": B["component"], "supplier_id": B["supplier"], "quantity_requested": 5}),
        ("/api/v1/suppliers/documents", {"supplier_id": B["supplier"], "title": "x", "source_type": "news",
                                          "content": "planted"}),
        ("/api/v1/paperwork", {"doc_type": "NDA", "supplier_id": B["supplier"]}),
    ]
    for path, body in attempts:
        r = a.post(path, json=body)
        assert r.status_code >= 400, f"{path} accepted another organization's ids: {r.text[:200]}"
    s = TestingSessionLocal()
    with system_scope(s):
        assert s.query(PurchaseOrder).filter(PurchaseOrder.organization_id == two_orgs["a_id"]).count() == 1
    s.close()


# --- AI retrieval ----------------------------------------------------------------------------

def test_vector_search_never_returns_another_organizations_documents(two_orgs):
    s = TestingSessionLocal()
    set_tenant(s, two_orgs["a_id"])
    hits = search_similar_chunks(s, "strike fire audit", MockEmbeddingProvider(), supplier_id=None, top_k=50)
    s.close()
    assert hits and all("B audit" not in h["content"] and "Confidential B" not in h["content"] for h in hits)


# --- roles on business endpoints -------------------------------------------------------------

def test_roles_limit_business_actions(two_orgs):
    org, A = two_orgs["a_id"], two_orgs["A"]
    viewer = member_client(org, "viewer@example.com", Role.VIEWER)
    officer = member_client(org, "officer@example.com", Role.PROCUREMENT_OFFICER)
    logistics = member_client(org, "logi@example.com", Role.LOGISTICS_MANAGER)
    new_po = {"component_id": A["component"], "supplier_id": A["supplier"], "quotation_id": A["quotation"],
              "quantity": 10, "unit_price": 5.0, "required_inventory_date": "2027-02-01T00:00:00Z"}
    assert viewer.get(f"/api/v1/purchase-orders/{A['po']}").status_code == 200       # can read
    assert viewer.post("/api/v1/purchase-orders", json=new_po).status_code == 403    # cannot create
    assert viewer.post("/api/v1/agent/runs", json={"goal": "x"}).status_code == 403
    assert officer.post("/api/v1/purchase-orders", json=new_po).status_code == 201   # officer creates...
    assert officer.patch(f"/api/v1/purchase-orders/{A['po']}/status",
                         json={"status": "APPROVED"}).status_code == 403            # ...but cannot approve
    assert logistics.post(f"/api/v1/shipments/{A['shipment']}/pings",
                          json={"latitude": 12.6, "longitude": 77.6}).status_code in (200, 201)
    assert logistics.post("/api/v1/purchase-orders", json=new_po).status_code == 403
    for c in (viewer, officer, logistics):
        c.close()


def test_agent_cannot_do_more_than_the_member(two_orgs):
    s = TestingSessionLocal()
    set_tenant(s, two_orgs["a_id"])
    run = ProcurementAgent(s, llm=None, permissions=frozenset({Perm.DATA_VIEW, Perm.AI_USE})).run(
        "Find suppliers and send RFQs", {"component_id": two_orgs["A"]["component"]})
    steps = run.steps
    s.close()
    blocked = [st for st in steps if st["tool"] in ("discover_suppliers", "create_rfqs")]
    assert blocked and all(not st["ok"] and "does not allow" in st["result"]["error"] for st in blocked)


# --- integrations and background work --------------------------------------------------------

def test_signed_webhook_updates_only_the_owning_organization(two_orgs, monkeypatch):
    monkeypatch.setattr(get_settings(), "FLEETBASE_WEBHOOK_SECRET", "whsec_test")
    s = TestingSessionLocal()
    with system_scope(s):
        for key, order in (("A", "order_A"), ("B", "order_B")):
            sh = s.get(Shipment, two_orgs[key]["shipment"])
            sh.external_provider, sh.external_order_id = "fleetbase", order
        s.commit()
    s.close()
    payload = {"id": "evt_b1", "api_version": "v1", "event": "order.dispatched", "created_at": "2027-01-05T09:00:00Z",
               "data": {"id": "order_B", "status": "dispatched"}}
    raw = json.dumps(payload).encode()
    anon = TestClient(app)
    r = anon.post("/api/v1/integrations/fleetbase/webhook", content=raw,
                  headers={"Content-Type": "application/json", "X-Fleetbase-Signature": sign(raw, "whsec_test")})
    assert r.status_code == 200 and r.json()["status"] == "processed", r.text
    events_b = two_orgs["b"].get(f"/api/v1/purchase-orders/{two_orgs['B']['po']}/events").json()
    events_a = two_orgs["a"].get(f"/api/v1/purchase-orders/{two_orgs['A']['po']}/events").json()
    assert any(e["event_type"] == "SHIPMENT_DISPATCHED" for e in events_b)
    assert not any(e["event_type"] == "SHIPMENT_DISPATCHED" for e in events_a)


def test_ambiguous_po_number_in_webhook_is_ignored(two_orgs, monkeypatch):
    """Both organizations have PO-000001; a webhook naming only that number must not guess."""
    monkeypatch.setattr(get_settings(), "FLEETBASE_WEBHOOK_SECRET", "whsec_test")
    payload = {"id": "evt_x", "event": "order.dispatched", "created_at": "2027-01-05T09:00:00Z",
               "data": {"id": "unknown_order", "internal_id": "PO-000001", "status": "dispatched"}}
    raw = json.dumps(payload).encode()
    r = TestClient(app).post("/api/v1/integrations/fleetbase/webhook", content=raw,
                             headers={"Content-Type": "application/json",
                                      "X-Fleetbase-Signature": sign(raw, "whsec_test")})
    assert r.json()["status"] == "ignored"


def test_background_sync_lists_jobs_with_their_organization(two_orgs):
    s = TestingSessionLocal()
    with system_scope(s):
        for key in ("A", "B"):
            sh = s.get(Shipment, two_orgs[key]["shipment"])
            sh.external_provider, sh.external_order_id = "fleetbase", f"order_{key}"
        s.commit()
    jobs = open_fleetbase_po_ids(s)
    s.close()
    assert set(jobs) == {(two_orgs["a_id"], two_orgs["A"]["po"]), (two_orgs["b_id"], two_orgs["B"]["po"])}


# --- fail closed -----------------------------------------------------------------------------

def test_code_without_an_organization_cannot_touch_tenant_data(two_orgs):
    s = TestingSessionLocal()
    with pytest.raises(TenantContextMissing):
        s.query(Supplier).all()
    s.close()


def test_every_route_that_changes_data_has_a_permission_rule():
    from app.tenancy.guard import required_permission
    missing = []
    for path, ops in app.openapi()["paths"].items():
        if any(x in path for x in ("/auth/", "/organizations", "/invitations", "/health")) or path == "/":
            continue
        for method in ops:
            if required_permission(method, path) is None:
                missing.append(f"{method.upper()} {path}")
    assert missing == []


def test_every_business_route_requires_sign_in(client):
    import re
    anon = TestClient(app)
    app.dependency_overrides[get_db] = override_get_db
    open_routes = []
    for path, ops in app.openapi()["paths"].items():
        if any(x in path for x in ("/auth/", "/invitations", "/health", "/fleetbase/webhook", "/billing/webhooks",
                                   "/metrics")) or path == "/":
            continue
        for method in ops:
            r = anon.request(method.upper(), re.sub(r"\{[^}]+\}", "1", path), json={})
            if r.status_code != 401:
                open_routes.append(f"{method.upper()} {path} -> {r.status_code}")
    assert open_routes == []


def test_saving_a_reference_to_another_organizations_row_is_refused(two_orgs):
    """Second layer: even code that stores an id without loading it cannot link across tenants."""
    from app.models.supplier import SupplierComponent
    from app.tenancy import CrossTenantWrite
    s = TestingSessionLocal()
    set_tenant(s, two_orgs["a_id"])
    s.add(SupplierComponent(component_id=two_orgs["A"]["component"], supplier_id=two_orgs["B"]["supplier"],
                            confidence_score=1.0, verification_status="pending"))
    with pytest.raises(CrossTenantWrite):
        s.flush()
    s.rollback()
    comp = s.get(Component, two_orgs["A"]["component"])
    with pytest.raises(CrossTenantWrite):                 # moving a row to another tenant
        comp.organization_id = two_orgs["b_id"]
        s.flush()
    s.close()


# --- Postgres row-level security (runs only with TEST_DATABASE_URL) --------------------------

from tests.conftest import admin_engine  # noqa: E402
from app.database.session import Base  # noqa: E402

needs_pg = pytest.mark.skipif(admin_engine is None, reason="row-level security needs Postgres (TEST_DATABASE_URL)")


@needs_pg
def test_raw_sql_sees_only_the_current_organization(two_orgs):
    from sqlalchemy import text
    from tests.conftest import test_engine
    with test_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.current_org', :o, true)"), {"o": str(two_orgs["a_id"])})
        orgs = {r[0] for r in conn.execute(text("SELECT organization_id FROM purchase_orders"))}
    assert orgs == {two_orgs["a_id"]}


@needs_pg
def test_raw_sql_without_an_organization_sees_nothing(two_orgs):
    from sqlalchemy import text
    from tests.conftest import test_engine
    with test_engine.begin() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM suppliers")).scalar() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM documents")).scalar() == 0


@needs_pg
def test_raw_sql_cannot_write_into_another_organization(two_orgs):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    from tests.conftest import test_engine
    with pytest.raises(DBAPIError, match="row-level security"):
        with test_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.current_org', :o, true)"), {"o": str(two_orgs["a_id"])})
            conn.execute(text("UPDATE suppliers SET organization_id = :b"), {"b": two_orgs["b_id"]})
    with test_engine.begin() as conn:    # and an UPDATE aimed at B's rows touches nothing
        conn.execute(text("SELECT set_config('app.current_org', :o, true)"), {"o": str(two_orgs["a_id"])})
        changed = conn.execute(text("UPDATE suppliers SET location = 'x' WHERE organization_id = :b"),
                               {"b": two_orgs["b_id"]}).rowcount
    assert changed == 0


@needs_pg
def test_tenant_setting_does_not_outlive_its_transaction(two_orgs):
    """Pooled connections must not carry one request's organization into the next."""
    from sqlalchemy import text
    from tests.conftest import test_engine
    with test_engine.connect() as conn:
        with conn.begin():
            conn.execute(text("SELECT set_config('app.current_org', :o, true)"), {"o": str(two_orgs["a_id"])})
        with conn.begin():
            assert conn.execute(text("SELECT current_setting('app.current_org', true)")).scalar() in ("", None)
            assert conn.execute(text("SELECT COUNT(*) FROM purchase_orders")).scalar() == 0


@needs_pg
def test_every_tenant_table_has_row_level_security():
    """A new TenantOwned table must get the RLS policy in its migration."""
    from sqlalchemy import text
    from app.models.tenancy import TenantOwned
    tenant_tables = {m.local_table.name for m in Base.registry.mappers if issubclass(m.class_, TenantOwned)}
    with admin_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT c.relname FROM pg_class c JOIN pg_policy p ON p.polrelid = c.oid "
            "WHERE c.relrowsecurity AND c.relforcerowsecurity AND p.polname = 'tenant_isolation'")).all()
    assert tenant_tables - {r[0] for r in rows} == set()
