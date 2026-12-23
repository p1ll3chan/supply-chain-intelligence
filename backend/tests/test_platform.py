"""
Tests for the multi-industry procurement platform:
sourcing imports, buyer-perspective ranking, paperwork, messaging, the agent,
live tracking and the disruption decision engine.
"""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.models.component import Component
from app.models.inventory import InventoryProfile
from app.models.procurement_document import AgentRun, CommunicationMessage
from app.models.purchase_order import PurchaseOrder, POStatus
from app.models.quotation import SupplierQuotation
from app.models.rfq import RFQ, RFQStatus
from app.models.supplier import Supplier, SupplierComponent, SupplierListing
from app.models.supply_chain_event import PredictionHistory, SupplyChainEvent
from app.services.agent.agent import ProcurementAgent, ToolCallingLLM
from app.services.sourcing.importers import parse_supplier_records
from app.services.sourcing.normalize import clean_gstin, normalize_name
from app.services.sourcing.providers import SourcingProvider
from app.services.sourcing.service import SourcingService

import pandas as pd

GSTIN_GJ = "24AABCU9603R1ZM"   # well-formed sample GSTIN, Gujarat state code
NOW = datetime.now(timezone.utc)


# ---------------------------------------------------------------- helpers
def make_component(db, name="Cotton Fabric 180 GSM", category="Textiles", industry="Apparel", qty=2000, unit="metre"):
    c = Component(component_name=name, component_category=category, industry=industry,
                  quantity_required=qty, unit=unit, required_date=date.today() + timedelta(days=30),
                  hsn_code="5208", specifications={"GSM": 180, "width": "58 in"})
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def make_supplier(db, name, city, state, lat, lon, certs=None, enterprise_type="small", verified=False, **kw):
    s = Supplier(supplier_name=name, city=city, state=state, location=f"{city}, {state}", latitude=lat,
                 longitude=lon, certifications=certs or [], enterprise_type=enterprise_type,
                 is_verified=verified, **kw)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def link(db, supplier, component, confidence=0.8):
    db.add(SupplierComponent(supplier_id=supplier.id, component_id=component.id, confidence_score=confidence,
                             verification_status="pending"))
    db.commit()


def quote(db, supplier, component, price, lead, quality=8.0, sustain=6.0):
    rfq = RFQ(component_id=component.id, supplier_id=supplier.id, quantity_requested=component.quantity_required,
              status=RFQStatus.SENT)
    db.add(rfq)
    db.commit()
    q = SupplierQuotation(rfq_id=rfq.id, supplier_id=supplier.id, price=price, currency="INR", lead_time_days=lead,
                          quality_score=quality, moq=100, financial_stability_score=7, sustainability_score=sustain,
                          payment_terms="Net 30", capacity_flexibility_score=7)
    db.add(q)
    db.commit()
    db.refresh(q)
    return q


def make_po(db, supplier, component, q, required_in_days=10, status=POStatus.IN_PROGRESS, qty=1000):
    po = PurchaseOrder(po_number=f"PO-TEST-{supplier.id}-{component.id}", component_id=component.id,
                       supplier_id=supplier.id, quotation_id=q.id, quantity=qty, unit_price=q.price,
                       total_value=qty * q.price, required_inventory_date=NOW + timedelta(days=required_in_days),
                       status=status)
    db.add(po)
    db.commit()
    db.refresh(po)
    return po


@pytest.fixture()
def world(db):
    """A textile buyer in Bengaluru, two fabric suppliers (Tiruppur near, Surat far)."""
    comp = make_component(db)
    near = make_supplier(db, "Kaveri Weaves", "Tiruppur", "Tamil Nadu", 11.1085, 77.3411,
                         certs=["OEKO-TEX", "ISO 9001"], verified=True, gstin="33AABCU9603R1ZX")
    far = make_supplier(db, "Tapi Textiles", "Surat", "Gujarat", 21.1702, 72.8311, certs=["ISO 9001"])
    link(db, near, comp, 0.9)
    link(db, far, comp, 0.7)
    q_near = quote(db, near, comp, price=150.0, lead=12, quality=8.5)
    q_far = quote(db, far, comp, price=120.0, lead=20, quality=7.0)
    return {"component": comp, "near": near, "far": far, "q_near": q_near, "q_far": q_far}


def buyer_payload(**over):
    body = {"name": "Asha", "company_name": "Asha Garments Pvt Ltd", "industry": "Apparel",
            "delivery_city": "Bengaluru", "delivery_state": "Karnataka",
            "delivery_address": "Peenya Industrial Area, Bengaluru",
            "priorities": {"cost": 0.2, "speed": 0.2, "quality": 0.2, "reliability": 0.2, "proximity": 0.2,
                           "sustainability": 0.0}}
    body.update(over)
    return body


# ---------------------------------------------------------------- sourcing
class TestNormalisation:
    def test_name_normalisation_strips_suffixes(self):
        assert normalize_name("Shree Ram Steels Pvt. Ltd.") == normalize_name("SHREE RAM STEELS PRIVATE LIMITED")

    def test_gstin_validation(self):
        assert clean_gstin(" 24aabcu9603r1zm ") == GSTIN_GJ
        assert clean_gstin("not-a-gstin") is None


class TestImport:
    def _csv(self, rows):
        return pd.DataFrame(rows).to_csv(index=False).encode()

    def test_indiamart_export_creates_suppliers_and_listings(self, client):
        csv = self._csv([
            {"Company Name": "Sabarmati Polymers Pvt Ltd", "City": "Ahmedabad", "GST No": GSTIN_GJ,
             "Product Name": "HDPE Granules", "Price": "Rs 98 / kg", "Unit": "kg", "MOQ": "2000"},
            {"Company Name": "", "City": "Pune"},
        ])
        r = client.post("/api/v1/sourcing/import", data={"source": "indiamart"},
                        files={"file": ("export.csv", csv, "text/csv")})
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["suppliers_created"] == 1 and body["listings_upserted"] == 1
        assert body["errors"][0]["row"] == 3
        s = client.get("/api/v1/sourcing/suppliers", params={"q": "Sabarmati"}).json()[0]
        assert s["state"] == "Gujarat"            # derived from GSTIN state code
        assert s["is_verified"] is True           # has a GSTIN
        assert s["latitude"] is not None          # geocoded from city
        assert s["listings"][0]["price"] == 98.0

    def test_same_company_from_two_sources_is_merged(self, client):
        a = self._csv([{"Company Name": "Sabarmati Polymers Pvt Ltd", "GSTIN": GSTIN_GJ, "City": "Ahmedabad"}])
        b = self._csv([{"Seller Name": "SABARMATI POLYMERS PRIVATE LIMITED", "GSTIN": GSTIN_GJ,
                        "Email": "sales@sabarmati.example.in", "Certifications": "ISO 9001; BIS"}])
        client.post("/api/v1/sourcing/import", data={"source": "indiamart"}, files={"file": ("a.csv", a)})
        r = client.post("/api/v1/sourcing/import", data={"source": "gem"}, files={"file": ("b.csv", b)})
        assert r.json()["suppliers_merged"] == 1
        all_s = client.get("/api/v1/sourcing/suppliers").json()
        assert len(all_s) == 1
        assert all_s[0]["contact_email"] == "sales@sabarmati.example.in"   # blank field filled
        assert set(all_s[0]["certifications"]) == {"ISO 9001", "BIS"}
        assert set(all_s[0]["source"].split(",")) == {"indiamart", "gem"}

    def test_unknown_source_rejected(self, client):
        r = client.post("/api/v1/sourcing/import", data={"source": "alibaba"},
                        files={"file": ("a.csv", b"Company Name\nX\n")})
        assert r.status_code == 400

    def test_file_without_name_column_rejected(self):
        records, errors = parse_supplier_records(pd.DataFrame([{"foo": 1}]), "manual")
        assert records == [] and "name" in errors[0]["error"]


class TestDiscovery:
    def test_non_electronic_material_finds_matching_industry(self, client, db):
        comp = make_component(db)
        r = client.post(f"/api/v1/sourcing/components/{comp.id}/discover")
        assert r.status_code == 201
        names = [l["supplier"]["supplier_name"] for l in r.json()]
        assert "Demo Fabrics Tiruppur" in names
        assert "Demo Electronics Noida" not in names

    def test_catalog_listing_is_found(self, db):
        comp = make_component(db, name="HDPE Granules", category="Plastics", industry="Packaging", unit="kg")
        s = make_supplier(db, "Narmada Plastics", "Vadodara", "Gujarat", 22.3, 73.18)
        db.add(SupplierListing(supplier_id=s.id, product_name="HDPE Granules Blow Moulding Grade",
                               category="Plastics", price=101, source="tradeindia"))
        db.commit()
        links = SourcingService().discover_for_component(db, comp.id)["links"]
        catalog = [l for l in links if l.supplier_id == s.id]
        assert catalog and catalog[0].discovery_source == "catalog"

    def test_failing_provider_does_not_block_others(self, db):
        class Broken(SourcingProvider):
            name = "broken"

            def search(self, *a, **k):
                raise RuntimeError("source down")
        from app.services.sourcing.providers import DemoIndiaProvider
        comp = make_component(db)
        out = SourcingService([Broken(), DemoIndiaProvider()]).discover_for_component(db, comp.id)
        assert out["links"]
        assert out["provider_errors"] == [{"provider": "broken", "error": "source down"}]


# ---------------------------------------------------------------- recommendations
class TestRecommendations:
    def test_buyer_profile_geocodes_delivery_city(self, client):
        r = client.post("/api/v1/buyers", json=buyer_payload())
        assert r.status_code == 201
        assert r.json()["delivery_latitude"] == pytest.approx(12.9716)

    def test_priorities_change_the_ranking(self, client, world):
        cost_first = client.post("/api/v1/buyers", json=buyer_payload(
            priorities={"cost": 1, "speed": 0, "quality": 0, "reliability": 0, "proximity": 0, "sustainability": 0})).json()
        near_first = client.post("/api/v1/buyers", json=buyer_payload(
            priorities={"cost": 0, "speed": 0.5, "quality": 0, "reliability": 0, "proximity": 0.5, "sustainability": 0})).json()
        cid = world["component"].id
        top_cost = client.get(f"/api/v1/components/{cid}/recommendations",
                              params={"buyer_profile_id": cost_first["id"]}).json()["recommendations"][0]
        top_near = client.get(f"/api/v1/components/{cid}/recommendations",
                              params={"buyer_profile_id": near_first["id"]}).json()["recommendations"][0]
        assert top_cost["supplier_name"] == "Tapi Textiles"     # cheaper
        assert top_near["supplier_name"] == "Kaveri Weaves"     # closer and faster
        assert "explanation" in top_near and top_near["explanation"]

    def test_hard_constraints_exclude_with_reasons(self, client, world):
        b = client.post("/api/v1/buyers", json=buyer_payload(max_distance_km=600,
                                                             required_certifications=["OEKO-TEX"])).json()
        res = client.get(f"/api/v1/components/{world['component'].id}/recommendations",
                         params={"buyer_profile_id": b["id"]}).json()
        assert [r["supplier_name"] for r in res["recommendations"]] == ["Kaveri Weaves"]
        reasons = res["excluded"][0]["reasons"]
        assert any("km away" in x for x in reasons) and any("OEKO-TEX" in x for x in reasons)

    def test_risk_in_supplier_documents_lowers_score(self, client, world):
        cid = world["component"].id
        before = {r["supplier_name"]: r["final_score"] for r in
                  client.get(f"/api/v1/components/{cid}/recommendations").json()["recommendations"]}
        client.post("/api/v1/suppliers/documents", json={
            "supplier_id": world["near"].id, "title": "Local news", "source_type": "news",
            "content": "Workers at the Tiruppur mill went on strike last month, causing a shutdown of two looms."})
        after = client.get(f"/api/v1/components/{cid}/recommendations").json()["recommendations"]
        kaveri = next(r for r in after if r["supplier_name"] == "Kaveri Weaves")
        assert {"strike", "shutdown"} <= set(kaveri["risk_flags"])
        assert kaveri["final_score"] < before["Kaveri Weaves"]
        assert kaveri["evidence"] and kaveri["evidence"][0]["title"] == "Local news"

    def test_listing_only_supplier_is_marked_estimated(self, client, db, world):
        s = make_supplier(db, "Listing Only Mills", "Coimbatore", "Tamil Nadu", 11.0, 76.95)
        link(db, s, world["component"], 0.6)
        db.add(SupplierListing(supplier_id=s.id, product_name="Cotton Fabric 180 GSM", price=140, source="indiamart"))
        db.commit()
        recs = client.get(f"/api/v1/components/{world['component'].id}/recommendations").json()["recommendations"]
        r = next(x for x in recs if x["supplier_name"] == "Listing Only Mills")
        assert r["has_quotation"] is False
        assert any("price" in e for e in r["estimated_metrics"])

    def test_unknown_buyer_404(self, client, world):
        r = client.get(f"/api/v1/components/{world['component'].id}/recommendations",
                       params={"buyer_profile_id": 999})
        assert r.status_code == 404


# ---------------------------------------------------------------- paperwork & messages
@pytest.mark.usefixtures("india")   # Indian paperwork: GST, MSMED Act
class TestPaperwork:
    def test_supply_agreement_caps_payment_for_msme(self, client, world):
        r = client.post("/api/v1/paperwork", json={"doc_type": "SUPPLY_AGREEMENT", "supplier_id": world["near"].id,
                                                  "component_id": world["component"].id,
                                                  "terms": {"payment_days": 90, "unit_price": 150}})
        assert r.status_code == 201, r.text
        text = r.json()["content"]
        assert "45 days" in text and "MSMED Act" in text
        assert "Arbitration and Conciliation Act, 1996" in text
        assert "DRAFT" in text and "Cotton Fabric 180 GSM" in text

    def test_purchase_order_document_requires_po(self, client, world):
        r = client.post("/api/v1/paperwork", json={"doc_type": "PURCHASE_ORDER", "supplier_id": world["near"].id,
                                                  "component_id": world["component"].id})
        assert r.status_code == 400

    def test_po_document_contents(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"])
        r = client.post("/api/v1/paperwork", json={"doc_type": "PURCHASE_ORDER", "supplier_id": world["near"].id,
                                                  "purchase_order_id": po.id})
        assert po.po_number in r.json()["content"] and "GST" in r.json()["content"]

    def test_po_from_another_supplier_rejected(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"])
        r = client.post("/api/v1/paperwork", json={"doc_type": "PURCHASE_ORDER", "supplier_id": world["far"].id,
                                                  "purchase_order_id": po.id})
        assert r.status_code == 400

    def test_document_status_transitions(self, client, world):
        d = client.post("/api/v1/paperwork", json={"doc_type": "NDA", "supplier_id": world["near"].id}).json()
        assert client.patch(f"/api/v1/paperwork/{d['id']}/status", json={"status": "SIGNED"}).status_code == 400
        assert client.patch(f"/api/v1/paperwork/{d['id']}/status", json={"status": "SENT"}).json()["status"] == "SENT"
        assert client.patch(f"/api/v1/paperwork/{d['id']}/status", json={"status": "SIGNED"}).json()["status"] == "SIGNED"


class TestMessaging:
    def test_message_needs_approval_before_sending(self, client, db, world):
        from app.services.agent.messaging import draft_message
        m = draft_message(db, world["near"].id, body="Hello", subject="Hi")
        assert client.post(f"/api/v1/messages/{m.id}/send").status_code == 400
        approved = client.post(f"/api/v1/messages/{m.id}/approve", json={"body": "Hello, edited"}).json()
        assert approved["status"] == "APPROVED" and approved["body"] == "Hello, edited"
        sent = client.post(f"/api/v1/messages/{m.id}/send").json()
        assert sent["status"] == "SENT" and sent["sent_at"]

    def test_inbound_reply_logged(self, client, world):
        r = client.post("/api/v1/messages/inbound", json={"supplier_id": world["near"].id, "body": "Quote attached"})
        assert r.status_code == 201 and r.json()["direction"] == "INBOUND"
        assert client.post(f"/api/v1/messages/{r.json()['id']}/approve").status_code == 400


# ---------------------------------------------------------------- agent
class TestAgentPlaybooks:
    def test_rfq_goal_drafts_rfqs_documents_and_messages(self, client, db):
        comp = make_component(db)
        buyer = client.post("/api/v1/buyers", json=buyer_payload()).json()
        r = client.post("/api/v1/agent/runs", json={"goal": "Find fabric suppliers and send RFQs",
                                                   "context": {"component_id": comp.id, "buyer_profile_id": buyer["id"],
                                                               "rfq_count": 2}})
        assert r.status_code == 201, r.text
        run = r.json()
        assert run["mode"] == "playbook" and run["status"] == "completed", run["summary"]
        assert [s["tool"] for s in run["steps"]] == ["discover_suppliers", "recommend_suppliers", "create_rfqs"]
        msgs = db.query(CommunicationMessage).all()
        assert msgs and all(m.status.value == "DRAFT" and m.agent_run_id == run["id"] for m in msgs)
        assert "REQUEST FOR QUOTATION" in msgs[0].body
        assert db.query(RFQ).count() == len(msgs)

    def test_paperwork_goal(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"])
        run = client.post("/api/v1/agent/runs", json={"goal": "Prepare all the paperwork for this supplier",
                                                     "context": {"supplier_id": world["near"].id,
                                                                 "component_id": world["component"].id,
                                                                 "purchase_order_id": po.id}}).json()
        assert run["status"] == "completed", run["summary"]
        types = [s["result"].get("doc_type") for s in run["steps"] if s["tool"] == "draft_document"]
        assert types == ["NDA", "SUPPLY_AGREEMENT", "PURCHASE_ORDER"]

    def test_missing_context_fails_cleanly(self, client):
        run = client.post("/api/v1/agent/runs", json={"goal": "Send RFQs", "context": {}}).json()
        assert run["status"] == "failed" and "component_id" in run["summary"]

    def test_unclear_goal_fails_cleanly(self, client):
        run = client.post("/api/v1/agent/runs", json={"goal": "hello there"}).json()
        assert run["status"] == "failed"


class FakeLLM(ToolCallingLLM):
    """Scripted model: calls recommend_suppliers, then drafts a message, then answers."""

    def __init__(self, component_id, supplier_id):
        self.turn = 0
        self.cid, self.sid = component_id, supplier_id
        self.seen_tool_results = []

    def step(self, messages, tools):
        self.turn += 1
        self.seen_tool_results += [m for m in messages if m["role"] == "tool"]
        if self.turn == 1:
            return {"content": None, "tool_calls": [{"id": "c1", "name": "recommend_suppliers",
                                                     "arguments": {"component_id": self.cid}}]}
        if self.turn == 2:
            return {"content": None, "tool_calls": [{"id": "c2", "name": "draft_message", "arguments": {
                "supplier_id": self.sid, "subject": "Intro", "body": "We'd like to work with you."}}]}
        return {"content": "Drafted an intro to the top supplier.", "tool_calls": []}


class TestAgentLLM:
    def test_tool_calling_loop(self, db, world):
        llm = FakeLLM(world["component"].id, world["near"].id)
        run = ProcurementAgent(db, llm=llm).run("Pick a supplier and introduce us", {"component_id": world["component"].id})
        assert run.mode == "llm" and run.status == "completed"
        assert [s["tool"] for s in run.steps] == ["recommend_suppliers", "draft_message"]
        assert run.summary == "Drafted an intro to the top supplier."
        assert len(llm.seen_tool_results) >= 1    # tool output was fed back to the model
        assert db.query(CommunicationMessage).filter_by(agent_run_id=run.id).count() == 1

    def test_step_limit(self, db, world):
        class Loopy(ToolCallingLLM):
            def step(self, messages, tools):
                return {"content": None, "tool_calls": [{"id": "x", "name": "get_tracking",
                                                         "arguments": {"purchase_order_id": 1}}]}
        run = ProcurementAgent(db, llm=Loopy(), max_steps=3).run("loop", {})
        assert run.status == "completed" and "3-step limit" in run.summary and len(run.steps) == 3

    def test_unknown_tool_is_recorded_not_fatal(self, db):
        class Bad(ToolCallingLLM):
            n = 0

            def step(self, messages, tools):
                self.n += 1
                if self.n == 1:
                    return {"content": None, "tool_calls": [{"id": "b", "name": "wire_money", "arguments": {}}]}
                return {"content": "ok", "tool_calls": []}
        run = ProcurementAgent(db, llm=Bad()).run("x", {})
        assert run.steps[0]["ok"] is False and "Unknown tool" in run.steps[0]["result"]["error"]


# ---------------------------------------------------------------- tracking
BENGALURU = (12.9716, 77.5946)


class TestTracking:
    def _shipment(self, client, po, **over):
        body = {"destination_latitude": BENGALURU[0], "destination_longitude": BENGALURU[1],
                "destination_name": "Bengaluru plant", "vehicle_number": "TN39AB1234"}
        body.update(over)
        return client.post(f"/api/v1/purchase-orders/{po.id}/shipment", json=body)

    def test_shipment_origin_defaults_to_supplier(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"])
        r = self._shipment(client, po)
        assert r.status_code == 201, r.text
        t = r.json()
        assert t["origin"]["latitude"] == pytest.approx(11.1085)
        assert 250 < t["total_distance_km"] < 400       # Tiruppur -> Bengaluru by road
        assert self._shipment(client, po).status_code == 400   # only one shipment per PO

    def test_pings_progress_and_arrival(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"])
        sid = self._shipment(client, po).json()["shipment_id"]
        t0 = NOW - timedelta(hours=4)
        r1 = client.post(f"/api/v1/shipments/{sid}/pings", json={"latitude": 11.1085, "longitude": 77.3411,
                                                                 "recorded_at": t0.isoformat()}).json()
        r2 = client.post(f"/api/v1/shipments/{sid}/pings", json={"latitude": 12.0, "longitude": 77.5,
                                                                 "recorded_at": (t0 + timedelta(hours=2)).isoformat()}).json()
        assert r2["status"] == "IN_TRANSIT"
        assert r2["tracking"]["remaining_distance_km"] < r1["tracking"]["remaining_distance_km"]
        assert r2["tracking"]["progress_pct"] > 0 and r2["tracking"]["eta"]
        r3 = client.post(f"/api/v1/shipments/{sid}/pings", json={"latitude": 12.97, "longitude": 77.594}).json()
        assert r3["status"] == "ARRIVED" and r3["tracking"]["remaining_distance_km"] == 0
        assert client.post(f"/api/v1/shipments/{sid}/pings", json={"latitude": 12.97, "longitude": 77.59}).status_code == 400

    def test_stall_raises_transit_delay_and_updates_prediction(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"])
        sid = self._shipment(client, po).json()["shipment_id"]
        base = NOW - timedelta(hours=10)
        for h in (0, 3, 7):
            r = client.post(f"/api/v1/shipments/{sid}/pings", json={
                "latitude": 11.60 + h * 0.0001, "longitude": 77.45, "recorded_at": (base + timedelta(hours=h)).isoformat()})
        body = r.json()
        assert body["status"] == "STALLED"
        assert body["raised_event"]["event_type"] == "TRANSIT_DELAY"
        assert db.query(SupplyChainEvent).filter_by(purchase_order_id=po.id).count() == 1
        assert db.query(PredictionHistory).filter_by(purchase_order_id=po.id).count() == 1
        # still stalled: no duplicate event
        client.post(f"/api/v1/shipments/{sid}/pings", json={"latitude": 11.6, "longitude": 77.45,
                                                            "recorded_at": (base + timedelta(hours=9)).isoformat()})
        assert db.query(SupplyChainEvent).filter_by(purchase_order_id=po.id).count() == 1

    def test_destination_from_buyer_profile(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"])
        b = client.post("/api/v1/buyers", json=buyer_payload()).json()
        r = client.post(f"/api/v1/purchase-orders/{po.id}/shipment", json={"buyer_profile_id": b["id"]})
        assert r.status_code == 201 and r.json()["destination"]["name"] == "Bengaluru"

    def test_tracking_404_without_shipment(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"])
        assert client.get(f"/api/v1/purchase-orders/{po.id}/tracking").status_code == 404


# ---------------------------------------------------------------- disruption
class TestDisruption:
    def _late(self, db, po, days_late):
        db.add(PredictionHistory(purchase_order_id=po.id,
                                 predicted_arrival_date=po.required_inventory_date + timedelta(days=days_late),
                                 predicted_days_remaining=10, delay_probability=0.8, risk_level="high",
                                 is_predicted_late=True, model_info={}))
        db.commit()

    def test_on_track_needs_no_action(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"])
        self._late(db, po, -3)
        db.query(PredictionHistory).update({"delay_probability": 0.1})
        db.commit()
        r = client.get(f"/api/v1/purchase-orders/{po.id}/disruption").json()
        assert r["severity"] == "none" and r["options"] == []

    def test_late_with_stock_shortfall_is_critical_with_options(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"], required_in_days=5)
        self._late(db, po, 6)
        db.add(InventoryProfile(component_id=world["component"].id, current_stock=400, reserved_stock=0,
                                safety_stock=100, daily_consumption=50))
        db.commit()
        r = client.get(f"/api/v1/purchase-orders/{po.id}/disruption").json()
        assert r["severity"] == "critical"
        assert r["expected_delay_days"] == pytest.approx(6, abs=0.1)
        assert r["stock_position"]["units_short"] > 0
        actions = {o["action"] for o in r["options"]}
        assert {"SPLIT_ORDER_EMERGENCY_BUY", "SWITCH_SUPPLIER", "RESCHEDULE_PRODUCTION",
                "ESCALATE_TO_SUPPLIER", "EXPEDITE_AIR"} <= actions
        assert sum(o["recommended"] for o in r["options"]) == 1
        assert r["options"][0]["recommended"] is True
        assert r["recommended_option"] == r["options"][0]["action"]

    def test_prefers_emergency_buy_over_switching_whole_order(self, client, db, world):
        # a cheaper, faster alternate exists, but only 150 units are short: don't cancel the main order
        quote(db, world["far"], world["component"], price=120.0, lead=4)
        po = make_po(db, world["near"], world["component"], world["q_near"], required_in_days=5)
        self._late(db, po, 6)
        db.add(InventoryProfile(component_id=world["component"].id, current_stock=400, reserved_stock=0,
                                safety_stock=100, daily_consumption=50))
        db.commit()
        r = client.get(f"/api/v1/purchase-orders/{po.id}/disruption").json()
        assert r["recommended_option"] == "SPLIT_ORDER_EMERGENCY_BUY"
        switch = next(o for o in r["options"] if o["action"] == "SWITCH_SUPPLIER")
        assert switch["effort"] == "high" and "lower" in switch["detail"]

    def test_delay_covered_by_safety_stock(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"], required_in_days=5)
        self._late(db, po, 2)
        db.add(InventoryProfile(component_id=world["component"].id, current_stock=330, reserved_stock=0,
                                safety_stock=300, daily_consumption=50))
        db.commit()
        r = client.get(f"/api/v1/purchase-orders/{po.id}/disruption").json()
        assert r["recommended_option"] == "DRAW_SAFETY_STOCK"

    def test_stalled_shipment_near_destination_does_not_hide_predicted_delay(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"], required_in_days=3)
        self._late(db, po, 4)
        sid = client.post(f"/api/v1/purchase-orders/{po.id}/shipment", json={
            "destination_latitude": BENGALURU[0], "destination_longitude": BENGALURU[1]}).json()["shipment_id"]
        for h in (9, 1):   # parked ~80 km out for 8 hours
            client.post(f"/api/v1/shipments/{sid}/pings", json={
                "latitude": 12.30, "longitude": 77.85, "recorded_at": (NOW - timedelta(hours=h)).isoformat()})
        r = client.get(f"/api/v1/purchase-orders/{po.id}/disruption").json()
        assert r["tracking"]["status"] == "STALLED"
        assert r["expected_arrival_basis"] == "ml_prediction (vehicle stalled)"
        assert r["severity"] in ("act", "critical") and r["options"]
        assert "SWITCH_SUPPLIER" not in {o["action"] for o in r["options"]}   # goods already dispatched

    def test_delivered_po_rejected(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"], status=POStatus.DELIVERED)
        assert client.get(f"/api/v1/purchase-orders/{po.id}/disruption").status_code == 400

    def test_agent_disruption_playbook_drafts_escalation(self, client, db, world):
        po = make_po(db, world["near"], world["component"], world["q_near"], required_in_days=5)
        self._late(db, po, 4)
        run = client.post("/api/v1/agent/runs", json={"goal": "This order is late, what do we do?",
                                                     "context": {"purchase_order_id": po.id}}).json()
        assert run["status"] == "completed", run["summary"]
        assert "Severity: act" in run["summary"]
        msg = db.query(CommunicationMessage).filter_by(purchase_order_id=po.id).one()
        assert po.po_number in msg.subject and msg.status.value == "DRAFT"


class TestMaterialsImport:
    def test_excel_with_industry_columns(self, client):
        from io import BytesIO
        df = pd.DataFrame([{"component_name": "MS Steel Sheet 2mm", "component_category": "Metals",
                            "quantity_required": 5000, "unit": "kg", "required_date": "2027-01-15",
                            "industry": "Automotive", "hsn_code": 7208}])
        buf = BytesIO()
        df.to_excel(buf, index=False)
        r = client.post("/api/v1/components/import",
                        files={"file": ("bom.xlsx", buf.getvalue(),
                                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        assert r.status_code == 201, r.text
        assert r.json()[0]["industry"] == "Automotive" and r.json()[0]["hsn_code"] == "7208"
