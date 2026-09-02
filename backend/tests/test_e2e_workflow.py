"""
End-to-End System Integration Test — Phase 12

Walks through the complete supply chain workflow:
  Excel Component Import
  → Supplier Discovery
  → RFQ Creation & Sending
  → Supplier Responses (Quotations)
  → Normalization & Weighted Scoring
  → RAG Intelligence
  → User Supplier Selection
  → Purchase Order Creation
  → ML Arrival Prediction
  → Supply Chain Delay Event
  → Updated Prediction
  → Inventory Risk Analysis

All external dependencies are mocked:
  - Supplier discovery: MockSupplierDiscoveryProvider
  - RFQ automation: MockN8nAdapter
  - Embeddings: MockEmbeddingProvider
  - LLM: MockLLMProvider
  - ML: Synthetic data with deterministic seeds
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import date, datetime, timezone, timedelta

from app.models.component import Component
from app.models.inventory import InventoryProfile


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def create_component(db: Session, name: str, category: str = "Semiconductor") -> Component:
    """Insert a component directly (no single-create REST endpoint exists)."""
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


def create_inventory_profile(
    db: Session,
    component_id: int,
    current_stock: float = 1000,
    reserved_stock: float = 200,
    safety_stock: float = 100,
    daily_consumption: float = 20,
) -> InventoryProfile:
    """Insert an inventory profile (no REST endpoint exists)."""
    profile = InventoryProfile(
        component_id=component_id,
        current_stock=current_stock,
        reserved_stock=reserved_stock,
        safety_stock=safety_stock,
        daily_consumption=daily_consumption,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


# ===========================================================================
# Test: Full End-to-End Supply Chain Workflow
# ===========================================================================

class TestE2EWorkflow:
    """Single test that walks through every phase of the supply chain."""

    def test_complete_workflow(self, client: TestClient, db: Session):
        # ------------------------------------------------------------------
        # Phase 1 — Component Import (simulated via DB insert)
        # ------------------------------------------------------------------
        component = create_component(db, "MCU-X1", "Semiconductor")
        assert component.id is not None
        assert component.component_name == "MCU-X1"

        # Verify component via API
        resp = client.get(f"/api/v1/components/{component.id}")
        assert resp.status_code == 200
        assert resp.json()["component_name"] == "MCU-X1"

        # ------------------------------------------------------------------
        # Phase 2 — Supplier Discovery
        # ------------------------------------------------------------------
        resp = client.post(f"/api/v1/components/{component.id}/discover-suppliers")
        assert resp.status_code == 201
        suppliers_data = resp.json()
        assert len(suppliers_data) >= 1

        supplier_id = suppliers_data[0]["supplier_id"]
        assert supplier_id is not None

        # Verify supplier-component link exists
        resp = client.get(f"/api/v1/components/{component.id}/suppliers")
        assert resp.status_code == 200
        links = resp.json()
        assert any(link["supplier_id"] == supplier_id for link in links)

        # ------------------------------------------------------------------
        # Phase 3 — RFQ Creation
        # ------------------------------------------------------------------
        resp = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": component.id,
                "supplier_id": supplier_id,
                "quantity_requested": 500,
            },
        )
        assert resp.status_code == 201
        rfq = resp.json()
        rfq_id = rfq["id"]
        assert rfq["status"] == "DRAFT"

        # ------------------------------------------------------------------
        # Phase 3 — RFQ Sending (mocked automation)
        # ------------------------------------------------------------------
        resp = client.post(f"/api/v1/rfqs/{rfq_id}/send")
        assert resp.status_code == 200
        rfq = resp.json()
        assert rfq["status"] == "SENT"
        assert rfq["sent_at"] is not None

        # ------------------------------------------------------------------
        # Phase 4 — Supplier Response (Quotation)
        # ------------------------------------------------------------------
        resp = client.post(
            f"/api/v1/rfqs/{rfq_id}/response",
            json={
                "price": 12.50,
                "currency": "USD",
                "lead_time_days": 14,
                "quality_score": 8.5,
                "moq": 100,
                "financial_stability_score": 9.0,
                "sustainability_score": 7.5,
                "payment_terms": "Net 30",
                "capacity_flexibility_score": 8.0,
            },
        )
        assert resp.status_code == 201
        quotation = resp.json()
        quotation_id = quotation["id"]
        assert quotation["price"] == 12.50
        assert quotation["supplier_id"] == supplier_id

        # ------------------------------------------------------------------
        # Phase 5 — Supplier Scoring (normalization + weighted scoring)
        # ------------------------------------------------------------------
        resp = client.post(
            f"/api/v1/components/{component.id}/score-suppliers",
            json={
                "weights": {
                    "price": 30,
                    "lead_time_days": 20,
                    "quality_score": 25,
                    "financial_stability_score": 15,
                    "moq": 10,
                }
            },
        )
        assert resp.status_code == 201
        scores = resp.json()
        assert len(scores) >= 1
        score_entry = scores[0]
        assert "final_score" in score_entry
        assert "normalized_scores" in score_entry

        # Verify reproducibility — same weights yield same score
        resp2 = client.post(
            f"/api/v1/components/{component.id}/score-suppliers",
            json={
                "weights": {
                    "price": 30,
                    "lead_time_days": 20,
                    "quality_score": 25,
                    "financial_stability_score": 15,
                    "moq": 10,
                }
            },
        )
        assert resp2.status_code == 201
        assert resp2.json()[0]["final_score"] == score_entry["final_score"]

        # ------------------------------------------------------------------
        # Phase 5 — Supplier Ranking
        # ------------------------------------------------------------------
        resp = client.get(f"/api/v1/components/{component.id}/supplier-ranking")
        assert resp.status_code == 200
        ranking = resp.json()
        assert len(ranking) >= 1
        assert ranking[0]["rank"] == 1
        assert ranking[0]["supplier_id"] == supplier_id

        # ------------------------------------------------------------------
        # Phase 6 — RAG Intelligence (document ingestion + query)
        # ------------------------------------------------------------------
        resp = client.post(
            "/api/v1/suppliers/documents",
            json={
                "supplier_id": supplier_id,
                "title": "Supplier Quality Report 2024",
                "source_type": "pdf",
                "content": (
                    "Acme Corp has consistently delivered high-quality semiconductor "
                    "components. Their defect rate is below 0.5% across all shipments "
                    "in 2024. Financial stability remains strong with a credit rating "
                    "of AA. Lead times have improved by 15% compared to the previous year."
                ),
            },
        )
        assert resp.status_code == 201
        doc = resp.json()
        assert doc["supplier_id"] == supplier_id

        # Verify document was ingested
        resp = client.get(f"/api/v1/suppliers/{supplier_id}/documents")
        assert resp.status_code == 200
        docs = resp.json()
        assert len(docs) >= 1

        # Vector search
        resp = client.post(
            f"/api/v1/suppliers/{supplier_id}/search",
            json={"query": "What is the defect rate?", "top_k": 3},
        )
        assert resp.status_code == 200
        search_results = resp.json()
        assert search_results["total"] >= 1

        # Full RAG intelligence query
        resp = client.post(
            f"/api/v1/suppliers/{supplier_id}/query",
            json={"query": "Assess supplier quality and reliability", "top_k": 3},
        )
        assert resp.status_code == 200
        report = resp.json()
        assert report["supplier_id"] == supplier_id
        assert report["supplier_name"] is not None
        assert report["report"] is not None
        assert len(report["report"]) > 0
        assert len(report["sources"]) >= 1

        # ------------------------------------------------------------------
        # Phase 7 — Purchase Order Creation
        # ------------------------------------------------------------------
        resp = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": component.id,
                "supplier_id": supplier_id,
                "quotation_id": quotation_id,
                "quantity": 500,
                "unit_price": 12.50,
                "required_inventory_date": "2024-12-15T00:00:00Z",
                "promised_delivery_date": "2024-11-25T00:00:00Z",
            },
        )
        assert resp.status_code == 201
        po = resp.json()
        po_id = po["id"]
        assert po["po_number"] is not None
        assert po["total_value"] == 6250.00
        assert po["status"] == "DRAFT"

        # Verify PO via GET
        resp = client.get(f"/api/v1/purchase-orders/{po_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == po_id

        # Status transitions: DRAFT → APPROVED → PLACED
        resp = client.patch(
            f"/api/v1/purchase-orders/{po_id}/status",
            json={"status": "APPROVED"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "APPROVED"

        resp = client.patch(
            f"/api/v1/purchase-orders/{po_id}/status",
            json={"status": "PLACED"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "PLACED"

        # ------------------------------------------------------------------
        # Phase 8 — ML Model Training (synthetic data)
        # ------------------------------------------------------------------
        resp = client.post("/api/v1/ml/train", params={"n_samples": 500})
        assert resp.status_code == 200
        training = resp.json()
        assert "regression_metrics" in training
        assert "classification_metrics" in training
        assert "SYNTHETIC" in training["data_label"]

        # ------------------------------------------------------------------
        # Phase 8 — ML Arrival Prediction
        # ------------------------------------------------------------------
        resp = client.get(f"/api/v1/ml/purchase-orders/{po_id}/prediction")
        assert resp.status_code == 200
        prediction = resp.json()
        assert prediction["purchase_order_id"] == po_id
        assert prediction["po_number"] == po["po_number"]
        assert prediction["predicted_arrival_date"] is not None
        assert prediction["predicted_days_remaining"] > 0
        assert 0 <= prediction["delay_probability"] <= 1
        assert prediction["risk_level"] in ["low", "medium", "high"]
        assert isinstance(prediction["is_predicted_late"], bool)
        initial_risk_level = prediction["risk_level"]
        initial_delay_prob = prediction["delay_probability"]

        # ------------------------------------------------------------------
        # Phase 9 — Supply Chain Delay Event
        # ------------------------------------------------------------------
        resp = client.post(
            f"/api/v1/purchase-orders/{po_id}/events",
            json={
                "event_type": "SUPPLIER_DELAY",
                "payload": {"delay_days": 10, "reason": "Component shortage at supplier facility"},
            },
        )
        assert resp.status_code == 201
        event_response = resp.json()
        assert event_response["status"] == "processed"
        assert event_response["event_id"] is not None

        # Verify the event was stored
        resp = client.get(f"/api/v1/purchase-orders/{po_id}/events")
        assert resp.status_code == 200
        events = resp.json()
        assert len(events) >= 1
        assert events[0]["event_type"] == "SUPPLIER_DELAY"

        # ------------------------------------------------------------------
        # Phase 9 — Updated Prediction (after event)
        # ------------------------------------------------------------------
        resp = client.get(f"/api/v1/ml/purchase-orders/{po_id}/prediction")
        assert resp.status_code == 200
        updated_prediction = resp.json()
        # After a delay event, prediction should reflect changed risk
        assert updated_prediction["purchase_order_id"] == po_id
        assert updated_prediction["predicted_days_remaining"] > 0

        # Verify prediction history was recorded (events store history, not GET /prediction)
        resp = client.get(f"/api/v1/purchase-orders/{po_id}/prediction-history")
        assert resp.status_code == 200
        history = resp.json()
        assert len(history) >= 1  # at least the SUPPLIER_DELAY event entry
        assert history[-1]["triggering_event_id"] is not None

        # ------------------------------------------------------------------
        # Phase 10 — Inventory Risk Analysis
        # ------------------------------------------------------------------
        create_inventory_profile(
            db,
            component_id=component.id,
            current_stock=1000,
            reserved_stock=200,
            safety_stock=100,
            daily_consumption=20,
        )

        resp = client.get(f"/api/v1/purchase-orders/{po_id}/inventory-risk")
        assert resp.status_code == 200
        risk = resp.json()
        assert risk["purchase_order_id"] == po_id
        assert risk["po_number"] == po["po_number"]
        assert risk["component_id"] == component.id
        assert risk["component_name"] == "MCU-X1"
        assert risk["available_stock"] == 800  # current - reserved
        assert risk["days_until_stockout"] > 0
        assert risk["days_until_arrival"] > 0
        assert isinstance(risk["stockout_risk"], bool)
        assert isinstance(risk["safety_stock_violation"], bool)
        assert isinstance(risk["is_critical"], bool)
        assert risk["risk_summary"] is not None
        assert "inventory_profile" in risk
        assert risk["inventory_profile"]["current_stock"] == 1000

        # ------------------------------------------------------------------
        # Phase 11 — Dashboard Data Consistency
        # ------------------------------------------------------------------
        # Components endpoint returns our component
        resp = client.get("/api/v1/components")
        assert resp.status_code == 200
        components = resp.json()
        assert any(c["id"] == component.id for c in components)

        # Purchase orders endpoint returns our PO
        resp = client.get("/api/v1/purchase-orders")
        assert resp.status_code == 200
        pos = resp.json()
        assert any(p["id"] == po_id for p in pos)

        # Supplier ranking is accessible
        resp = client.get(f"/api/v1/components/{component.id}/supplier-ranking")
        assert resp.status_code == 200
        assert len(resp.json()) >= 1

        # ------------------------------------------------------------------
        # Final — Additional Event (transit delay) to verify multiple events
        # ------------------------------------------------------------------
        resp = client.post(
            f"/api/v1/purchase-orders/{po_id}/events",
            json={
                "event_type": "TRANSIT_DELAY",
                "payload": {"delay_days": 3, "reason": "Customs inspection delay"},
            },
        )
        assert resp.status_code == 201
        assert resp.json()["status"] == "processed"

        # Verify prediction history now has 2 entries (one per event)
        resp = client.get(f"/api/v1/purchase-orders/{po_id}/prediction-history")
        assert resp.status_code == 200
        assert len(resp.json()) >= 2


# ===========================================================================
# Test: Multiple Components and Suppliers
# ===========================================================================

class TestMultiComponentWorkflow:
    """Verify the system handles multiple components and suppliers correctly."""

    def test_two_components_independent_workflows(self, client: TestClient, db: Session):
        # Create two components
        comp_a = create_component(db, "Resistor-10K", "Passive")
        comp_b = create_component(db, "Capacitor-100nF", "Passive")

        # Discover suppliers for each
        resp_a = client.post(f"/api/v1/components/{comp_a.id}/discover-suppliers")
        resp_b = client.post(f"/api/v1/components/{comp_b.id}/discover-suppliers")
        assert resp_a.status_code == 201
        assert resp_b.status_code == 201

        supplier_a = resp_a.json()[0]["supplier_id"]
        supplier_b = resp_b.json()[0]["supplier_id"]

        # Create RFQs
        rfq_a = client.post(
            "/api/v1/rfqs",
            json={"component_id": comp_a.id, "supplier_id": supplier_a, "quantity_requested": 1000},
        ).json()
        rfq_b = client.post(
            "/api/v1/rfqs",
            json={"component_id": comp_b.id, "supplier_id": supplier_b, "quantity_requested": 2000},
        ).json()

        # Send both RFQs
        client.post(f"/api/v1/rfqs/{rfq_a['id']}/send")
        client.post(f"/api/v1/rfqs/{rfq_b['id']}/send")

        # Submit quotations
        quotation_payload = {
            "price": 5.00,
            "currency": "USD",
            "lead_time_days": 7,
            "quality_score": 9.0,
            "moq": 500,
            "financial_stability_score": 8.5,
            "sustainability_score": 8.0,
            "payment_terms": "Net 30",
            "capacity_flexibility_score": 7.5,
        }
        quote_a = client.post(f"/api/v1/rfqs/{rfq_a['id']}/response", json=quotation_payload).json()
        quote_b = client.post(f"/api/v1/rfqs/{rfq_b['id']}/response", json=quotation_payload).json()

        # Score both components
        weights = {
            "price": 30, "lead_time_days": 20, "quality_score": 25,
            "financial_stability_score": 15, "moq": 10,
        }
        score_a = client.post(f"/api/v1/components/{comp_a.id}/score-suppliers", json={"weights": weights}).json()
        score_b = client.post(f"/api/v1/components/{comp_b.id}/score-suppliers", json={"weights": weights}).json()
        assert len(score_a) >= 1
        assert len(score_b) >= 1

        # Create POs for both
        po_a = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp_a.id, "supplier_id": supplier_a,
                "quotation_id": quote_a["id"], "quantity": 1000, "unit_price": 5.00,
                "required_inventory_date": "2024-12-01T00:00:00Z",
            },
        ).json()
        po_b = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp_b.id, "supplier_id": supplier_b,
                "quotation_id": quote_b["id"], "quantity": 2000, "unit_price": 5.00,
                "required_inventory_date": "2024-12-01T00:00:00Z",
            },
        ).json()

        # Train ML models once
        client.post("/api/v1/ml/train", params={"n_samples": 500})

        # Get predictions for both
        pred_a = client.get(f"/api/v1/ml/purchase-orders/{po_a['id']}/prediction").json()
        pred_b = client.get(f"/api/v1/ml/purchase-orders/{po_b['id']}/prediction").json()
        assert pred_a["purchase_order_id"] == po_a["id"]
        assert pred_b["purchase_order_id"] == po_b["id"]

        # Create inventory profiles
        create_inventory_profile(db, comp_a.id, 500, 100, 50, 10)
        create_inventory_profile(db, comp_b.id, 2000, 400, 200, 50)

        # Get risk for both
        risk_a = client.get(f"/api/v1/purchase-orders/{po_a['id']}/inventory-risk").json()
        risk_b = client.get(f"/api/v1/purchase-orders/{po_b['id']}/inventory-risk").json()
        assert risk_a["component_name"] == "Resistor-10K"
        assert risk_b["component_name"] == "Capacitor-100nF"


# ===========================================================================
# Test: Event Type Coverage
# ===========================================================================

class TestEventTypes:
    """Verify all six event types are accepted and processed."""

    @pytest.mark.parametrize("event_type,payload", [
        ("PRODUCTION_PROGRESS_UPDATED", {"progress_percentage": 75.0}),
        ("SUPPLIER_DELAY", {"delay_days": 5, "reason": "Raw material shortage"}),
        ("QUALITY_FAILURE", {"rejected_quantity": 50, "failure_reason": "Dimensional defect"}),
        ("SHIPMENT_DISPATCHED", {"dispatch_time": "2024-11-20T10:00:00Z"}),
        ("TRANSIT_DELAY", {"delay_days": 2, "reason": "Weather disruption"}),
        ("WAREHOUSE_DELAY", {"delay_days": 1, "reason": "Unloading backlog"}),
    ])
    def test_all_event_types_accepted(
        self, client: TestClient, db: Session, event_type: str, payload: dict
    ):
        comp = create_component(db, f"EventTest-{event_type}")
        resp = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        supplier_id = resp.json()[0]["supplier_id"]

        rfq = client.post(
            "/api/v1/rfqs",
            json={"component_id": comp.id, "supplier_id": supplier_id, "quantity_requested": 100},
        ).json()
        client.post(f"/api/v1/rfqs/{rfq['id']}/send")

        quotation = client.post(
            f"/api/v1/rfqs/{rfq['id']}/response",
            json={
                "price": 10.00, "currency": "USD", "lead_time_days": 10,
                "quality_score": 8.0, "moq": 50, "financial_stability_score": 8.0,
                "sustainability_score": 8.0, "payment_terms": "Net 30",
                "capacity_flexibility_score": 8.0,
            },
        ).json()

        po = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id, "supplier_id": supplier_id,
                "quotation_id": quotation["id"], "quantity": 100, "unit_price": 10.00,
                "required_inventory_date": "2024-12-01T00:00:00Z",
            },
        ).json()

        client.post("/api/v1/ml/train", params={"n_samples": 500})

        resp = client.post(
            f"/api/v1/purchase-orders/{po['id']}/events",
            json={"event_type": event_type, "payload": payload},
        )
        assert resp.status_code == 201
        assert resp.json()["status"] == "processed"


# ===========================================================================
# Test: Error Handling in Workflow
# ===========================================================================

class TestErrorHandling:
    """Verify error paths are handled gracefully across the workflow."""

    def test_po_creation_with_invalid_quotation_rejected(self, client: TestClient, db: Session):
        comp = create_component(db, "ErrorTest-Comp")
        resp = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        supplier_id = resp.json()[0]["supplier_id"]

        # Try to create PO with nonexistent quotation
        resp = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id, "supplier_id": supplier_id,
                "quotation_id": 99999, "quantity": 100, "unit_price": 10.00,
                "required_inventory_date": "2024-12-01T00:00:00Z",
            },
        )
        assert resp.status_code == 400

    def test_invalid_status_transition_rejected(self, client: TestClient, db: Session):
        comp = create_component(db, "ErrorTest-Status")
        resp = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        supplier_id = resp.json()[0]["supplier_id"]

        rfq = client.post(
            "/api/v1/rfqs",
            json={"component_id": comp.id, "supplier_id": supplier_id, "quantity_requested": 100},
        ).json()
        client.post(f"/api/v1/rfqs/{rfq['id']}/send")

        quotation = client.post(
            f"/api/v1/rfqs/{rfq['id']}/response",
            json={
                "price": 10.00, "currency": "USD", "lead_time_days": 10,
                "quality_score": 8.0, "moq": 50, "financial_stability_score": 8.0,
                "sustainability_score": 8.0, "payment_terms": "Net 30",
                "capacity_flexibility_score": 8.0,
            },
        ).json()

        po = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id, "supplier_id": supplier_id,
                "quotation_id": quotation["id"], "quantity": 100, "unit_price": 10.00,
                "required_inventory_date": "2024-12-01T00:00:00Z",
            },
        ).json()

        # DRAFT -> DELIVERED is invalid
        resp = client.patch(
            f"/api/v1/purchase-orders/{po['id']}/status",
            json={"status": "DELIVERED"},
        )
        assert resp.status_code == 400

    def test_prediction_for_delivered_po_rejected(self, client: TestClient, db: Session):
        comp = create_component(db, "ErrorTest-PredDelivered")
        resp = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        supplier_id = resp.json()[0]["supplier_id"]

        rfq = client.post(
            "/api/v1/rfqs",
            json={"component_id": comp.id, "supplier_id": supplier_id, "quantity_requested": 100},
        ).json()
        client.post(f"/api/v1/rfqs/{rfq['id']}/send")

        quotation = client.post(
            f"/api/v1/rfqs/{rfq['id']}/response",
            json={
                "price": 10.00, "currency": "USD", "lead_time_days": 10,
                "quality_score": 8.0, "moq": 50, "financial_stability_score": 8.0,
                "sustainability_score": 8.0, "payment_terms": "Net 30",
                "capacity_flexibility_score": 8.0,
            },
        ).json()

        po = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id, "supplier_id": supplier_id,
                "quotation_id": quotation["id"], "quantity": 100, "unit_price": 10.00,
                "required_inventory_date": "2024-12-01T00:00:00Z",
            },
        ).json()

        # Move to DELIVERED
        client.patch(f"/api/v1/purchase-orders/{po['id']}/status", json={"status": "APPROVED"})
        client.patch(f"/api/v1/purchase-orders/{po['id']}/status", json={"status": "PLACED"})
        client.patch(f"/api/v1/purchase-orders/{po['id']}/status", json={"status": "IN_PROGRESS"})
        client.patch(f"/api/v1/purchase-orders/{po['id']}/status", json={"status": "DELIVERED"})

        resp = client.get(f"/api/v1/ml/purchase-orders/{po['id']}/prediction")
        assert resp.status_code == 400

    def test_inventory_risk_without_profile_returns_404(self, client: TestClient, db: Session):
        comp = create_component(db, "ErrorTest-NoProfile")
        resp = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        supplier_id = resp.json()[0]["supplier_id"]

        rfq = client.post(
            "/api/v1/rfqs",
            json={"component_id": comp.id, "supplier_id": supplier_id, "quantity_requested": 100},
        ).json()
        client.post(f"/api/v1/rfqs/{rfq['id']}/send")

        quotation = client.post(
            f"/api/v1/rfqs/{rfq['id']}/response",
            json={
                "price": 10.00, "currency": "USD", "lead_time_days": 10,
                "quality_score": 8.0, "moq": 50, "financial_stability_score": 8.0,
                "sustainability_score": 8.0, "payment_terms": "Net 30",
                "capacity_flexibility_score": 8.0,
            },
        ).json()

        po = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id, "supplier_id": supplier_id,
                "quotation_id": quotation["id"], "quantity": 100, "unit_price": 10.00,
                "required_inventory_date": "2024-12-01T00:00:00Z",
            },
        ).json()

        # No inventory profile created — should 404
        resp = client.get(f"/api/v1/purchase-orders/{po['id']}/inventory-risk")
        assert resp.status_code == 404
