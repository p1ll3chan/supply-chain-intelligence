import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import date

from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.models.rfq import RFQ, RFQStatus
from app.models.quotation import SupplierQuotation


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


VALID_QUOTATION = {
    "price": 12.50,
    "currency": "USD",
    "lead_time_days": 14,
    "quality_score": 8.5,
    "moq": 100,
    "financial_stability_score": 9.0,
    "sustainability_score": 7.5,
    "payment_terms": "Net 30",
    "capacity_flexibility_score": 8.0,
}


class TestQuotationValidSubmission:
    def test_complete_valid_quotation(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Quotation Supplier Alpha")
        rfq = create_mock_rfq(db, comp, supplier)

        response = client.post(
            f"/api/v1/rfqs/{rfq.id}/response",
            json=VALID_QUOTATION,
        )
        assert response.status_code == 201

        data = response.json()
        assert data["rfq_id"] == rfq.id
        assert data["supplier_id"] == supplier.id
        assert data["price"] == 12.50
        assert data["currency"] == "USD"
        assert data["lead_time_days"] == 14
        assert data["quality_score"] == 8.5
        assert data["moq"] == 100
        assert data["financial_stability_score"] == 9.0
        assert data["sustainability_score"] == 7.5
        assert data["payment_terms"] == "Net 30"
        assert data["capacity_flexibility_score"] == 8.0
        assert "id" in data
        assert "received_at" in data


class TestQuotationMissingFields:
    def test_missing_price(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Missing Price Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {k: v for k, v in VALID_QUOTATION.items() if k != "price"}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_missing_lead_time(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Missing Lead Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {k: v for k, v in VALID_QUOTATION.items() if k != "lead_time_days"}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_missing_quality_score(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Missing Quality Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {k: v for k, v in VALID_QUOTATION.items() if k != "quality_score"}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_missing_payment_terms(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Missing Payment Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {k: v for k, v in VALID_QUOTATION.items() if k != "payment_terms"}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422


class TestQuotationInvalidValues:
    def test_negative_price(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Negative Price Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {**VALID_QUOTATION, "price": -10.0}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_zero_price(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Zero Price Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {**VALID_QUOTATION, "price": 0}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_negative_lead_time(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Negative Lead Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {**VALID_QUOTATION, "lead_time_days": -5}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_zero_lead_time(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Zero Lead Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {**VALID_QUOTATION, "lead_time_days": 0}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_quality_score_above_range(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="High Quality Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {**VALID_QUOTATION, "quality_score": 11.0}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_quality_score_below_range(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Low Quality Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {**VALID_QUOTATION, "quality_score": -1.0}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_financial_stability_above_range(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="High Finance Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {**VALID_QUOTATION, "financial_stability_score": 15.0}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_sustainability_below_range(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Low Sustain Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {**VALID_QUOTATION, "sustainability_score": -5.0}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422

    def test_capacity_flexibility_above_range(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="High Capacity Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        payload = {**VALID_QUOTATION, "capacity_flexibility_score": 12.0}
        response = client.post(f"/api/v1/rfqs/{rfq.id}/response", json=payload)
        assert response.status_code == 422


class TestQuotationDatabaseStorage:
    def test_quotation_stored_in_database(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        supplier = create_mock_supplier(db, name="Stored Quotation Supplier")
        rfq = create_mock_rfq(db, comp, supplier)

        response = client.post(
            f"/api/v1/rfqs/{rfq.id}/response",
            json=VALID_QUOTATION,
        )
        assert response.status_code == 201

        quotation_id = response.json()["id"]
        db_quotation = db.query(SupplierQuotation).filter(SupplierQuotation.id == quotation_id).first()

        assert db_quotation is not None
        assert db_quotation.rfq_id == rfq.id
        assert db_quotation.supplier_id == supplier.id
        assert db_quotation.price == 12.50
        assert db_quotation.currency == "USD"
        assert db_quotation.lead_time_days == 14
        assert db_quotation.quality_score == 8.5
        assert db_quotation.moq == 100
        assert db_quotation.financial_stability_score == 9.0
        assert db_quotation.sustainability_score == 7.5
        assert db_quotation.payment_terms == "Net 30"
        assert db_quotation.capacity_flexibility_score == 8.0
        assert db_quotation.received_at is not None

    def test_quotation_nonexistent_rfq(self, client: TestClient):
        response = client.post(
            "/api/v1/rfqs/9999/response",
            json=VALID_QUOTATION,
        )
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
