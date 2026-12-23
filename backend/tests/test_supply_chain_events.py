import pytest
import uuid
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import date, datetime, timezone, timedelta

from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.models.rfq import RFQ, RFQStatus
from app.models.quotation import SupplierQuotation
from app.models.purchase_order import PurchaseOrder, POStatus
from app.models.supply_chain_event import SupplyChainEvent, PredictionHistory


def _uid():
    return uuid.uuid4().hex[:8]


def create_mock_component(db: Session, name="Event Component", category="Semiconductor"):
    comp = Component(
        component_name=name,
        component_category=category,
        quantity_required=1000,
        unit="pcs",
        required_date=date(2024, 12, 1),
    )
    db.add(comp)
    db.commit()
    db.refresh(comp)
    return comp


def create_mock_supplier(db: Session, name="Event Supplier"):
    supplier = Supplier(
        supplier_name=name,
        website=f"https://{name.lower().replace(' ', '')}.example.com",
        contact_email=f"sales@{name.lower().replace(' ', '')}.example.com",
        contact_phone="+1-800-555-0199",
        location="Shenzhen, China",
    )
    db.add(supplier)
    db.commit()
    db.refresh(supplier)
    return supplier


def create_mock_supplier_component(db: Session, component: Component, supplier: Supplier):
    link = SupplierComponent(
        supplier_id=supplier.id,
        component_id=component.id,
        confidence_score=0.85,
        discovery_source="mock_provider",
        verification_status="verified",
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


def create_mock_rfq(db: Session, component: Component, supplier: Supplier):
    rfq = RFQ(
        component_id=component.id,
        supplier_id=supplier.id,
        quantity_requested=500,
        status=RFQStatus.SENT,
    )
    db.add(rfq)
    db.commit()
    db.refresh(rfq)
    return rfq


def create_mock_quotation(db: Session, rfq: RFQ, supplier: Supplier):
    quotation = SupplierQuotation(
        rfq_id=rfq.id,
        supplier_id=supplier.id,
        price=12.50,
        currency="USD",
        lead_time_days=14,
        quality_score=8.5,
        moq=100,
        financial_stability_score=9.0,
        sustainability_score=7.5,
        payment_terms="Net 30",
        capacity_flexibility_score=8.0,
    )
    db.add(quotation)
    db.commit()
    db.refresh(quotation)
    return quotation


def create_mock_po(db: Session, component, supplier, quotation, status=POStatus.PLACED):
    po = PurchaseOrder(
        po_number=f"PO-EVT{_uid()}",
        component_id=component.id,
        supplier_id=supplier.id,
        quotation_id=quotation.id,
        quantity=500,
        unit_price=12.50,
        total_value=6250.00,
        required_inventory_date=datetime.now(timezone.utc) + timedelta(days=30),
        status=status,
    )
    db.add(po)
    db.commit()
    db.refresh(po)
    return po


def setup_full_po(client: TestClient, db: Session, po_status=POStatus.PLACED):
    """Helper to create a full PO chain and train models. Returns (comp, supplier, quotation, po)."""
    client.post("/api/v1/ml/train?n_samples=200")
    uid = _uid()
    comp = create_mock_component(db, name=f"Event Comp {uid}")
    supplier = create_mock_supplier(db, name=f"Event Supplier {uid}")
    create_mock_supplier_component(db, comp, supplier)
    rfq = create_mock_rfq(db, comp, supplier)
    quotation = create_mock_quotation(db, rfq, supplier)
    po = create_mock_po(db, comp, supplier, quotation, status=po_status)
    return comp, supplier, quotation, po


class TestEventValidation:
    def test_invalid_payload_missing_delay_days(self, client: TestClient, db: Session):
        """SUPPLIER_DELAY without delay_days should be rejected."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "SUPPLIER_DELAY", "payload": {"reason": "Late"}},
        )
        assert response.status_code == 422

    def test_invalid_payload_wrong_type(self, client: TestClient, db: Session):
        """delay_days as string should be rejected."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "SUPPLIER_DELAY", "payload": {"delay_days": "five"}},
        )
        assert response.status_code == 422

    def test_invalid_payload_out_of_range(self, client: TestClient, db: Session):
        """progress_percentage > 100 should be rejected."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "PRODUCTION_PROGRESS_UPDATED", "payload": {"progress_percentage": 150}},
        )
        assert response.status_code == 422

    def test_event_nonexistent_po(self, client: TestClient, db: Session):
        """Event on nonexistent PO should return 404."""
        client.post("/api/v1/ml/train?n_samples=100")
        response = client.post(
            "/api/v1/purchase-orders/9999/events",
            json={"event_type": "SUPPLIER_DELAY", "payload": {"delay_days": 5}},
        )
        assert response.status_code == 404

    def test_event_on_delivered_po(self, client: TestClient, db: Session):
        """Event on DELIVERED PO should return 400."""
        _, _, _, po = setup_full_po(client, db, po_status=POStatus.DELIVERED)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "SUPPLIER_DELAY", "payload": {"delay_days": 5}},
        )
        assert response.status_code == 400

    def test_event_on_cancelled_po(self, client: TestClient, db: Session):
        """Event on CANCELLED PO should return 400."""
        _, _, _, po = setup_full_po(client, db, po_status=POStatus.CANCELLED)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "SUPPLIER_DELAY", "payload": {"delay_days": 5}},
        )
        assert response.status_code == 400


class TestEventAcceptance:
    def test_production_progress_event(self, client: TestClient, db: Session):
        """Valid PRODUCTION_PROGRESS_UPDATED payload should be accepted."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "PRODUCTION_PROGRESS_UPDATED", "payload": {"progress_percentage": 50}},
        )
        assert response.status_code == 201
        assert response.json()["status"] == "processed"

    def test_supplier_delay_event(self, client: TestClient, db: Session):
        """Valid SUPPLIER_DELAY payload should be accepted."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "SUPPLIER_DELAY", "payload": {"delay_days": 5, "reason": "Material shortage"}},
        )
        assert response.status_code == 201

    def test_quality_failure_event(self, client: TestClient, db: Session):
        """Valid QUALITY_FAILURE payload should be accepted."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "QUALITY_FAILURE", "payload": {"rejected_quantity": 50, "failure_reason": "Defective batch"}},
        )
        assert response.status_code == 201

    def test_shipment_dispatched_event(self, client: TestClient, db: Session):
        """Valid SHIPMENT_DISPATCHED payload should be accepted."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "SHIPMENT_DISPATCHED", "payload": {}},
        )
        assert response.status_code == 201

    def test_transit_delay_event(self, client: TestClient, db: Session):
        """Valid TRANSIT_DELAY payload should be accepted."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "TRANSIT_DELAY", "payload": {"delay_days": 3}},
        )
        assert response.status_code == 201

    def test_warehouse_delay_event(self, client: TestClient, db: Session):
        """Valid WAREHOUSE_DELAY payload should be accepted."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "WAREHOUSE_DELAY", "payload": {"delay_days": 2}},
        )
        assert response.status_code == 201


class TestTimestampHandling:
    def test_event_without_timestamp_defaults_to_utc_now(self, client: TestClient, db: Session):
        """Event without timestamp should default to current UTC time."""
        _, _, _, po = setup_full_po(client, db)
        before = datetime.now(timezone.utc)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "SHIPMENT_DISPATCHED", "payload": {}},
        )
        after = datetime.now(timezone.utc)
        assert response.status_code == 201

        event_ts = datetime.fromisoformat(response.json()["event_id"].__class__.__name__ if False else "2000-01-01T00:00:00+00:00")
        # Verify event was stored with a timestamp
        events_resp = client.get(f"/api/v1/purchase-orders/{po.id}/events")
        assert len(events_resp.json()) == 1
        stored_ts = datetime.fromisoformat(events_resp.json()[0]["event_timestamp"])
        # SQLite returns naive UTC, Postgres returns an aware value; compare both as UTC
        if stored_ts.tzinfo is None:
            stored_ts = stored_ts.replace(tzinfo=timezone.utc)
        assert before.replace(microsecond=0) <= stored_ts <= after

    def test_event_with_aware_timestamp_stored_correctly(self, client: TestClient, db: Session):
        """Event with timezone-aware timestamp should be stored in UTC."""
        _, _, _, po = setup_full_po(client, db)
        test_ts = "2026-06-15T10:30:00+05:00"

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={
                "event_type": "SUPPLIER_DELAY",
                "event_timestamp": test_ts,
                "payload": {"delay_days": 2},
            },
        )
        assert response.status_code == 201

        events_resp = client.get(f"/api/v1/purchase-orders/{po.id}/events")
        stored_ts = datetime.fromisoformat(events_resp.json()[0]["event_timestamp"])
        # The stored timestamp should represent the same instant (05:30 UTC)
        assert stored_ts.hour == 5
        assert stored_ts.minute == 30


class TestPredictionTriggering:
    def test_event_triggers_new_prediction(self, client: TestClient, db: Session):
        """Full workflow: create PO → get initial prediction → send delay event → verify history."""
        _, _, _, po = setup_full_po(client, db)

        # 1. Get initial prediction
        initial_pred = client.get(f"/api/v1/ml/purchase-orders/{po.id}/prediction")
        assert initial_pred.status_code == 200
        initial_risk = initial_pred.json()["risk_level"]

        # 2. Send SUPPLIER_DELAY event
        event_resp = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "SUPPLIER_DELAY", "payload": {"delay_days": 10, "reason": "Factory shutdown"}},
        )
        assert event_resp.status_code == 201

        # 3. Verify event was stored
        events = client.get(f"/api/v1/purchase-orders/{po.id}/events")
        assert len(events.json()) == 1
        assert events.json()[0]["event_type"] == "SUPPLIER_DELAY"

        # 4. Verify prediction history contains the entry
        history = client.get(f"/api/v1/purchase-orders/{po.id}/prediction-history")
        assert history.status_code == 200
        entries = history.json()
        assert len(entries) >= 1
        assert entries[0]["triggering_event_id"] is not None

    def test_event_response_includes_updated_prediction(self, client: TestClient, db: Session):
        """Event POST response should include the updated prediction."""
        _, _, _, po = setup_full_po(client, db)

        response = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "QUALITY_FAILURE", "payload": {"rejected_quantity": 100}},
        )
        assert response.status_code == 201

        data = response.json()
        assert "updated_prediction" in data
        pred = data["updated_prediction"]
        assert "predicted_arrival_date" in pred
        assert "delay_probability" in pred
        assert "risk_level" in pred
        assert "is_predicted_late" in pred
        assert data["status"] == "processed"

    def test_multiple_events_update_prediction(self, client: TestClient, db: Session):
        """Multiple events should each trigger a prediction update."""
        _, _, _, po = setup_full_po(client, db)

        # First event
        resp1 = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "SUPPLIER_DELAY", "payload": {"delay_days": 3}},
        )
        assert resp1.status_code == 201

        # Second event
        resp2 = client.post(
            f"/api/v1/purchase-orders/{po.id}/events",
            json={"event_type": "TRANSIT_DELAY", "payload": {"delay_days": 2}},
        )
        assert resp2.status_code == 201

        # Verify both events stored
        events = client.get(f"/api/v1/purchase-orders/{po.id}/events")
        assert len(events.json()) == 2

        # Verify prediction history has entries for both events
        history = client.get(f"/api/v1/purchase-orders/{po.id}/prediction-history")
        entries = history.json()
        assert len(entries) >= 2
        assert entries[0]["triggering_event_id"] is not None
        assert entries[1]["triggering_event_id"] is not None

    def test_events_nonexistent_po_history(self, client: TestClient, db: Session):
        """Getting history for nonexistent PO should return 404."""
        response = client.get("/api/v1/purchase-orders/9999/prediction-history")
        assert response.status_code == 404

    def test_events_nonexistent_po_list(self, client: TestClient, db: Session):
        """Getting events for nonexistent PO should return 404."""
        response = client.get("/api/v1/purchase-orders/9999/events")
        assert response.status_code == 404
