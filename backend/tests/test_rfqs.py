import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import date

from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.models.rfq import RFQ, RFQStatus


def create_mock_component(db: Session, name="Microcontroller", category="Semiconductor"):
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


def create_mock_supplier(db: Session, name="Global Semiconductor Supply"):
    supplier = Supplier(
        supplier_name=name,
        website="https://global-semiconductor.example.com",
        contact_email="sales@example.com",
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
        confidence_score=0.95,
        discovery_source="mock_provider",
        verification_status="pending",
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


class TestRFQCreation:
    def test_create_rfq_success(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Supplier Alpha")
        create_mock_supplier_component(db, comp, supplier)

        response = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quantity_requested": 500,
            },
        )
        assert response.status_code == 201

        data = response.json()
        assert data["component_id"] == comp.id
        assert data["supplier_id"] == supplier.id
        assert data["quantity_requested"] == 500
        assert data["status"] == RFQStatus.DRAFT.value
        assert data["sent_at"] is None
        assert "id" in data
        assert "created_at" in data

    def test_create_rfq_invalid_component(self, client: TestClient, db: Session):
        supplier = create_mock_supplier(db, name="Supplier Beta")

        response = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": 9999,
                "supplier_id": supplier.id,
                "quantity_requested": 100,
            },
        )
        assert response.status_code == 400
        assert "Failed to create RFQ" in response.json()["detail"]

    def test_create_rfq_invalid_supplier(self, client: TestClient, db: Session):
        comp = create_mock_component(db)

        response = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": comp.id,
                "supplier_id": 9999,
                "quantity_requested": 100,
            },
        )
        assert response.status_code == 400
        assert "Failed to create RFQ" in response.json()["detail"]


class TestRFQComponentData:
    def test_rfq_contains_correct_component_data(self, client: TestClient, db: Session):
        comp = create_mock_component(db, name="Resistor 10k", category="Passive")
        supplier = create_mock_supplier(db, name="Supplier Gamma")
        create_mock_supplier_component(db, comp, supplier)

        response = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quantity_requested": 2000,
            },
        )
        assert response.status_code == 201

        data = response.json()
        assert data["component_id"] == comp.id
        assert data["quantity_requested"] == 2000


class TestRFQSupplierAssociation:
    def test_rfq_associated_with_correct_supplier(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier1 = create_mock_supplier(db, name="Supplier Delta")
        supplier2 = create_mock_supplier(db, name="Supplier Epsilon")
        create_mock_supplier_component(db, comp, supplier1)
        create_mock_supplier_component(db, comp, supplier2)

        response = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": comp.id,
                "supplier_id": supplier1.id,
                "quantity_requested": 100,
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["supplier_id"] == supplier1.id


class TestRFQSending:
    def test_send_rfq_success(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Reliable Supplier")
        create_mock_supplier_component(db, comp, supplier)

        create_resp = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quantity_requested": 500,
            },
        )
        rfq_id = create_resp.json()["id"]

        send_resp = client.post(f"/api/v1/rfqs/{rfq_id}/send")
        assert send_resp.status_code == 200

        data = send_resp.json()
        assert data["status"] == RFQStatus.SENT.value
        assert data["sent_at"] is not None

    def test_send_rfq_failure(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Fail Corp")
        create_mock_supplier_component(db, comp, supplier)

        create_resp = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quantity_requested": 100,
            },
        )
        rfq_id = create_resp.json()["id"]

        send_resp = client.post(f"/api/v1/rfqs/{rfq_id}/send")
        assert send_resp.status_code == 200

        data = send_resp.json()
        assert data["status"] == RFQStatus.FAILED.value
        assert data["sent_at"] is None

    def test_send_nonexistent_rfq(self, client: TestClient):
        response = client.post("/api/v1/rfqs/9999/send")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()


class TestRFQStatusUpdates:
    def test_status_transitions_draft_to_sent(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Good Supplier")
        create_mock_supplier_component(db, comp, supplier)

        create_resp = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quantity_requested": 100,
            },
        )
        rfq = create_resp.json()
        assert rfq["status"] == RFQStatus.DRAFT.value

        send_resp = client.post(f"/api/v1/rfqs/{rfq['id']}/send")
        assert send_resp.status_code == 200
        assert send_resp.json()["status"] == RFQStatus.SENT.value

    def test_status_transitions_draft_to_failed(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Fail Corp Inc")
        create_mock_supplier_component(db, comp, supplier)

        create_resp = client.post(
            "/api/v1/rfqs",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quantity_requested": 100,
            },
        )
        rfq = create_resp.json()
        assert rfq["status"] == RFQStatus.DRAFT.value

        send_resp = client.post(f"/api/v1/rfqs/{rfq['id']}/send")
        assert send_resp.status_code == 200
        assert send_resp.json()["status"] == RFQStatus.FAILED.value
