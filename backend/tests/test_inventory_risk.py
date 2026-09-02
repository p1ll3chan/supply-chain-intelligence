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
from app.models.inventory import InventoryProfile
from app.services.inventory_risk import calculate_inventory_risk


def _uid():
    return uuid.uuid4().hex[:8]


def create_mock_component(db: Session, name=None, category="Semiconductor"):
    comp = Component(
        component_name=name or f"Risk Comp {_uid()}",
        component_category=category,
        quantity_required=1000,
        unit="pcs",
        required_date=date(2024, 12, 1),
    )
    db.add(comp)
    db.commit()
    db.refresh(comp)
    return comp


def create_mock_supplier(db: Session, name=None):
    uid = _uid()
    supplier = Supplier(
        supplier_name=name or f"Risk Supplier {uid}",
        website=f"https://risk{uid}.example.com",
        contact_email=f"sales@risk{uid}.example.com",
        contact_phone="+1-800-555-0199",
        location="Shenzhen, China",
    )
    db.add(supplier)
    db.commit()
    db.refresh(supplier)
    return supplier


def create_mock_supplier_component(db: Session, component, supplier):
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


def create_mock_rfq(db: Session, component, supplier):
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


def create_mock_quotation(db: Session, rfq, supplier):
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


def create_mock_po(db: Session, component, supplier, quotation, arrival_days=10, status=POStatus.PLACED):
    now = datetime.now(timezone.utc)
    po = PurchaseOrder(
        po_number=f"PO-RISK{_uid()}",
        component_id=component.id,
        supplier_id=supplier.id,
        quotation_id=quotation.id,
        quantity=500,
        unit_price=12.50,
        total_value=6250.00,
        order_date=now - timedelta(days=2),
        required_inventory_date=now + timedelta(days=arrival_days),
        promised_delivery_date=now + timedelta(days=arrival_days),
        status=status,
    )
    db.add(po)
    db.commit()
    db.refresh(po)
    return po


def create_inventory_profile(db: Session, component, current_stock, reserved_stock, safety_stock, daily_consumption):
    profile = InventoryProfile(
        component_id=component.id,
        current_stock=current_stock,
        reserved_stock=reserved_stock,
        safety_stock=safety_stock,
        daily_consumption=daily_consumption,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


# =============================================================================
# Unit tests for the risk calculation engine (deterministic, no DB needed)
# =============================================================================

class TestRiskCalculationEngine:
    def test_inventory_sufficient(self):
        """Scenario 1: Inventory sufficient to cover consumption until arrival."""
        result = calculate_inventory_risk(
            current_stock=1000,
            reserved_stock=100,
            safety_stock=200,
            daily_consumption=10,
            days_until_arrival=5,
            order_quantity=500,
            required_production_quantity=500,
        )
        # available = 900, consumption = 50, projected = 850
        assert result["projected_stock_at_arrival"] == 850.0
        assert result["available_stock"] == 900.0
        assert result["stockout_risk"] is False
        assert result["safety_stock_violation"] is False
        assert result["production_units_at_risk"] == 0
        assert result["is_critical"] is False

    def test_safety_stock_violation(self):
        """Scenario 2: Safety stock violated but no stockout."""
        result = calculate_inventory_risk(
            current_stock=300,
            reserved_stock=50,
            safety_stock=200,
            daily_consumption=20,
            days_until_arrival=10,
            order_quantity=200,
            required_production_quantity=200,
        )
        # available = 250, consumption = 200, projected = 50
        assert result["projected_stock_at_arrival"] == 50.0
        assert result["available_stock"] == 250.0
        assert result["stockout_risk"] is False
        assert result["safety_stock_violation"] is True
        assert result["is_critical"] is False
        # After arrival: 50 + 200 = 250 >= 200 required
        assert result["production_units_at_risk"] == 0

    def test_guaranteed_stockout(self):
        """Scenario 3: Stockout guaranteed before arrival."""
        result = calculate_inventory_risk(
            current_stock=100,
            reserved_stock=0,
            safety_stock=50,
            daily_consumption=20,
            days_until_arrival=10,
            order_quantity=100,
            required_production_quantity=100,
        )
        # available = 100, consumption = 200, projected = -100
        assert result["projected_stock_at_arrival"] == -100.0
        assert result["available_stock"] == 100.0
        assert result["stockout_risk"] is True
        assert result["safety_stock_violation"] is True
        assert result["is_critical"] is True
        # Units at risk: 100 (stockout) + max(0, 100 - (-100+100)) = 100 + 100 = 200
        assert result["production_units_at_risk"] == 200

    def test_delayed_supply_causing_stockout(self):
        """Scenario 4: Supply delayed, stockout occurs mid-wait."""
        result = calculate_inventory_risk(
            current_stock=500,
            reserved_stock=0,
            safety_stock=100,
            daily_consumption=50,
            days_until_arrival=20,
            order_quantity=300,
            required_production_quantity=300,
        )
        # available = 500, consumption = 1000, projected = -500
        assert result["projected_stock_at_arrival"] == -500.0
        assert result["available_stock"] == 500.0
        assert result["stockout_risk"] is True
        assert result["safety_stock_violation"] is True
        assert result["is_critical"] is True
        # days_until_stockout = 500/50 = 10
        assert result["days_until_stockout"] == 10.0
        # Units at risk: 500 (stockout) + max(0, 300 - (-500+300)) = 500 + 500 = 1000
        assert result["production_units_at_risk"] == 1000

    def test_multiple_component_bottleneck(self):
        """Scenario 5: Component with high consumption creates bottleneck risk."""
        # High daily consumption relative to stock
        result = calculate_inventory_risk(
            current_stock=200,
            reserved_stock=50,
            safety_stock=100,
            daily_consumption=30,
            days_until_arrival=7,
            order_quantity=500,
            required_production_quantity=500,
        )
        # available = 150, consumption = 210, projected = -60
        assert result["projected_stock_at_arrival"] == -60.0
        assert result["available_stock"] == 150.0
        assert result["stockout_risk"] is True
        assert result["safety_stock_violation"] is True
        assert result["is_critical"] is True
        # days_until_stockout = 150/30 = 5
        assert result["days_until_stockout"] == 5.0
        # Units at risk: 60 (stockout) + max(0, 500 - (-60+500)) = 60 + 60 = 120
        assert result["production_units_at_risk"] == 120

    def test_days_until_stockout_infinite_when_no_consumption(self):
        """When daily consumption is 0, days_until_stockout is infinite."""
        result = calculate_inventory_risk(
            current_stock=500,
            reserved_stock=0,
            safety_stock=100,
            daily_consumption=0,
            days_until_arrival=10,
            order_quantity=200,
            required_production_quantity=200,
        )
        assert result["days_until_stockout"] == float("inf")
        assert result["stockout_risk"] is False

    def test_days_until_stockout_zero_when_no_stock(self):
        """When current stock is 0, days_until_stockout is 0."""
        result = calculate_inventory_risk(
            current_stock=0,
            reserved_stock=0,
            safety_stock=100,
            daily_consumption=10,
            days_until_arrival=5,
            order_quantity=200,
            required_production_quantity=200,
        )
        assert result["days_until_stockout"] == 0.0
        assert result["stockout_risk"] is True

    def test_risk_summary_messages(self):
        """Verify risk summary messages for different risk levels."""
        # LOW risk
        low = calculate_inventory_risk(1000, 0, 100, 10, 5, 500, 500)
        assert low["risk_summary"].startswith("LOW")

        # MEDIUM - safety stock violation only (no stockout)
        med_safety = calculate_inventory_risk(300, 50, 200, 20, 10, 200, 200)
        assert med_safety["risk_summary"].startswith("MEDIUM")

        # MEDIUM - production units at risk (no stockout, no safety violation)
        med_production = calculate_inventory_risk(400, 0, 50, 20, 10, 200, 500)
        assert med_production["risk_summary"].startswith("MEDIUM")

        # CRITICAL risk - stockout (always implies safety stock violation)
        crit = calculate_inventory_risk(100, 0, 50, 20, 10, 100, 100)
        assert crit["risk_summary"].startswith("CRITICAL")


# =============================================================================
# API integration tests
# =============================================================================

class TestInventoryRiskAPI:
    def test_inventory_sufficient_endpoint(self, client: TestClient, db: Session):
        """API test: inventory sufficient scenario."""
        comp = create_mock_component(db, name=f"Suff Comp {_uid()}")
        supplier = create_mock_supplier(db)
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)
        po = create_mock_po(db, comp, supplier, quotation, arrival_days=5)
        create_inventory_profile(db, comp, current_stock=1000, reserved_stock=100, safety_stock=200, daily_consumption=10)

        response = client.get(f"/api/v1/purchase-orders/{po.id}/inventory-risk")
        assert response.status_code == 200

        data = response.json()
        assert data["purchase_order_id"] == po.id
        assert data["component_id"] == comp.id
        assert data["stockout_risk"] is False
        assert data["safety_stock_violation"] is False
        assert data["is_critical"] is False
        assert data["production_units_at_risk"] == 0

    def test_safety_stock_violation_endpoint(self, client: TestClient, db: Session):
        """API test: safety stock violation scenario."""
        comp = create_mock_component(db, name=f"Safe Comp {_uid()}")
        supplier = create_mock_supplier(db)
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)
        po = create_mock_po(db, comp, supplier, quotation, arrival_days=10)
        create_inventory_profile(db, comp, current_stock=300, reserved_stock=50, safety_stock=200, daily_consumption=20)

        response = client.get(f"/api/v1/purchase-orders/{po.id}/inventory-risk")
        assert response.status_code == 200

        data = response.json()
        assert data["stockout_risk"] is False
        assert data["safety_stock_violation"] is True

    def test_guaranteed_stockout_endpoint(self, client: TestClient, db: Session):
        """API test: guaranteed stockout scenario."""
        comp = create_mock_component(db, name=f"Out Comp {_uid()}")
        supplier = create_mock_supplier(db)
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)
        po = create_mock_po(db, comp, supplier, quotation, arrival_days=10)
        create_inventory_profile(db, comp, current_stock=100, reserved_stock=0, safety_stock=50, daily_consumption=20)

        response = client.get(f"/api/v1/purchase-orders/{po.id}/inventory-risk")
        assert response.status_code == 200

        data = response.json()
        assert data["stockout_risk"] is True
        assert data["is_critical"] is True

    def test_nonexistent_po_returns_404(self, client: TestClient):
        """API test: nonexistent PO returns 404."""
        response = client.get("/api/v1/purchase-orders/9999/inventory-risk")
        assert response.status_code == 404

    def test_delivered_po_returns_400(self, client: TestClient, db: Session):
        """API test: delivered PO returns 400."""
        comp = create_mock_component(db, name=f"Del Comp {_uid()}")
        supplier = create_mock_supplier(db)
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)
        po = create_mock_po(db, comp, supplier, quotation, status=POStatus.DELIVERED)
        create_inventory_profile(db, comp, current_stock=100, reserved_stock=0, safety_stock=50, daily_consumption=10)

        response = client.get(f"/api/v1/purchase-orders/{po.id}/inventory-risk")
        assert response.status_code == 400

    def test_no_inventory_profile_returns_404(self, client: TestClient, db: Session):
        """API test: missing inventory profile returns 404."""
        comp = create_mock_component(db, name=f"NoProf Comp {_uid()}")
        supplier = create_mock_supplier(db)
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)
        po = create_mock_po(db, comp, supplier, quotation)

        response = client.get(f"/api/v1/purchase-orders/{po.id}/inventory-risk")
        assert response.status_code == 404
        assert "No inventory profile" in response.json()["detail"]
