import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import date, datetime, timezone

from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.models.rfq import RFQ, RFQStatus
from app.models.quotation import SupplierQuotation
from app.models.purchase_order import PurchaseOrder, POStatus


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


def create_mock_supplier(db: Session, name="Supplier"):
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
        confidence_score=0.95,
        discovery_source="mock_provider",
        verification_status="pending",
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


class TestValidSupplierSelection:
    def test_create_purchase_order_success(self, client: TestClient, db: Session):
        """Test successful purchase order creation."""
        comp = create_mock_component(db, name="PO Test Component")
        supplier = create_mock_supplier(db, name="PO Test Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        response = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 500,
                "unit_price": 12.50,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        assert response.status_code == 201

        data = response.json()
        assert data["component_id"] == comp.id
        assert data["supplier_id"] == supplier.id
        assert data["quotation_id"] == quotation.id
        assert data["quantity"] == 500
        assert data["unit_price"] == 12.50
        assert data["total_value"] == 6250.00
        assert data["status"] == POStatus.DRAFT.value
        assert "po_number" in data
        assert "order_date" in data


class TestQuotationLinkage:
    def test_correct_quotation_linkage(self, client: TestClient, db: Session):
        """Test that purchase order links to correct quotation."""
        comp = create_mock_component(db, name="Linkage Component")
        supplier = create_mock_supplier(db, name="Linkage Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        response = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 100,
                "unit_price": 12.50,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        assert response.status_code == 201
        assert response.json()["quotation_id"] == quotation.id

    def test_wrong_supplier_quotation_rejected(self, client: TestClient, db: Session):
        """Test that quotation from wrong supplier is rejected."""
        comp = create_mock_component(db, name="Wrong Supplier Component")
        supplier1 = create_mock_supplier(db, name="Wrong Supplier One")
        supplier2 = create_mock_supplier(db, name="Wrong Supplier Two")
        create_mock_supplier_component(db, comp, supplier1)
        create_mock_supplier_component(db, comp, supplier2)

        rfq1 = create_mock_rfq(db, comp, supplier1)
        quotation1 = create_mock_quotation(db, rfq1, supplier1)

        response = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier2.id,
                "quotation_id": quotation1.id,
                "quantity": 100,
                "unit_price": 12.50,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        assert response.status_code == 400


class TestTotalValueCalculation:
    def test_correct_total_value(self, client: TestClient, db: Session):
        """Test that total value is correctly calculated."""
        comp = create_mock_component(db, name="Calc Component")
        supplier = create_mock_supplier(db, name="Calc Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        response = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 1000,
                "unit_price": 25.75,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        assert response.status_code == 201
        assert response.json()["total_value"] == 25750.00


class TestInvalidSupplierComponent:
    def test_invalid_supplier_component_relationship(self, client: TestClient, db: Session):
        """Test that PO creation fails without supplier-component link."""
        comp = create_mock_component(db, name="No Link Component")
        supplier = create_mock_supplier(db, name="No Link Supplier")
        # No create_mock_supplier_component call

        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        response = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 100,
                "unit_price": 10.00,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        assert response.status_code == 400

    def test_nonexistent_component(self, client: TestClient, db: Session):
        """Test PO creation with nonexistent component."""
        supplier = create_mock_supplier(db, name="NC Supplier")

        response = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": 9999,
                "supplier_id": supplier.id,
                "quotation_id": 1,
                "quantity": 100,
                "unit_price": 10.00,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        assert response.status_code == 400


class TestStatusTransitions:
    def test_draft_to_approved(self, client: TestClient, db: Session):
        """Test valid status transition from DRAFT to APPROVED."""
        comp = create_mock_component(db, name="Status Component")
        supplier = create_mock_supplier(db, name="Status Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        create_resp = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 100,
                "unit_price": 10.00,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        po_id = create_resp.json()["id"]

        response = client.patch(
            f"/api/v1/purchase-orders/{po_id}/status",
            json={"status": "APPROVED"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == POStatus.APPROVED.value

    def test_approved_to_placed(self, client: TestClient, db: Session):
        """Test valid status transition from APPROVED to PLACED."""
        comp = create_mock_component(db, name="AP Component")
        supplier = create_mock_supplier(db, name="AP Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        create_resp = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 100,
                "unit_price": 10.00,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        po_id = create_resp.json()["id"]

        # DRAFT -> APPROVED
        client.patch(f"/api/v1/purchase-orders/{po_id}/status", json={"status": "APPROVED"})

        # APPROVED -> PLACED
        response = client.patch(f"/api/v1/purchase-orders/{po_id}/status", json={"status": "PLACED"})
        assert response.status_code == 200
        assert response.json()["status"] == POStatus.PLACED.value

    def test_invalid_status_transition(self, client: TestClient, db: Session):
        """Test invalid status transition is rejected."""
        comp = create_mock_component(db, name="Invalid Status Component")
        supplier = create_mock_supplier(db, name="Invalid Status Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        create_resp = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 100,
                "unit_price": 10.00,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        po_id = create_resp.json()["id"]

        # DRAFT -> DELIVERED (invalid)
        response = client.patch(f"/api/v1/purchase-orders/{po_id}/status", json={"status": "DELIVERED"})
        assert response.status_code == 400

    def test_cancel_from_any_valid_state(self, client: TestClient, db: Session):
        """Test that CANCELLED can be reached from valid states."""
        comp = create_mock_component(db, name="Cancel Component")
        supplier = create_mock_supplier(db, name="Cancel Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        create_resp = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 100,
                "unit_price": 10.00,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        po_id = create_resp.json()["id"]

        # DRAFT -> CANCELLED
        response = client.patch(f"/api/v1/purchase-orders/{po_id}/status", json={"status": "CANCELLED"})
        assert response.status_code == 200
        assert response.json()["status"] == POStatus.CANCELLED.value


class TestRetrieval:
    def test_get_purchase_order(self, client: TestClient, db: Session):
        """Test retrieving a specific purchase order."""
        comp = create_mock_component(db, name="Get Component")
        supplier = create_mock_supplier(db, name="Get Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        create_resp = client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 100,
                "unit_price": 10.00,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )
        po_id = create_resp.json()["id"]

        response = client.get(f"/api/v1/purchase-orders/{po_id}")
        assert response.status_code == 200
        assert response.json()["id"] == po_id
        assert response.json()["supplier_name"] == "Get Supplier"

    def test_list_purchase_orders(self, client: TestClient, db: Session):
        """Test listing all purchase orders."""
        comp = create_mock_component(db, name="List Component")
        supplier = create_mock_supplier(db, name="List Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        client.post(
            "/api/v1/purchase-orders",
            json={
                "component_id": comp.id,
                "supplier_id": supplier.id,
                "quotation_id": quotation.id,
                "quantity": 100,
                "unit_price": 10.00,
                "required_inventory_date": "2024-12-15T00:00:00Z",
            },
        )

        response = client.get("/api/v1/purchase-orders")
        assert response.status_code == 200
        assert len(response.json()) > 0

    def test_get_nonexistent_po(self, client: TestClient):
        """Test retrieving nonexistent purchase order."""
        response = client.get("/api/v1/purchase-orders/9999")
        assert response.status_code == 404
