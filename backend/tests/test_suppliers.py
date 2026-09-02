import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import date

from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent

def create_mock_component(db: Session, name="Microcontroller", category="Semiconductor"):
    comp = Component(
        component_name=name,
        component_category=category,
        quantity_required=1000,
        unit="pcs",
        required_date=date(2024, 12, 1)
    )
    db.add(comp)
    db.commit()
    db.refresh(comp)
    return comp

class TestSupplierDiscovery:
    def test_suppliers_are_returned(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        
        response = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        assert response.status_code == 201
        
        data = response.json()
        assert len(data) == 2
        assert data[0]["supplier"]["supplier_name"] == "Global Semiconductor Supply"
        assert data[0]["component_id"] == comp.id

    def test_duplicate_suppliers_are_prevented(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        
        # First discovery
        response1 = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        assert response1.status_code == 201
        assert len(response1.json()) == 2
        
        # Second discovery for the SAME component should not create duplicates
        response2 = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        assert response2.status_code == 201
        assert len(response2.json()) == 0 # no NEW links were returned
        
        # Check DB to ensure only 2 links exist for THIS component
        links = db.query(SupplierComponent).filter(SupplierComponent.component_id == comp.id).all()
        assert len(links) == 2
        
        # Ensure only 2 suppliers exist for THIS component
        suppliers = db.query(Supplier).join(SupplierComponent).filter(SupplierComponent.component_id == comp.id).all()
        assert len(suppliers) == 2

    def test_supplier_component_relationships_are_correct(self, client: TestClient, db: Session):
        comp = create_mock_component(db)
        client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        
        response = client.get(f"/api/v1/components/{comp.id}/suppliers")
        assert response.status_code == 200
        
        data = response.json()
        assert len(data) == 2
        
        # Verify nested relationship format
        supplier1 = data[0]["supplier"]
        assert "supplier_name" in supplier1
        assert "confidence_score" in data[0]

    def test_empty_discovery_results_are_handled(self, client: TestClient, db: Session):
        # The mock provider returns [] if component name contains "unknown"
        comp = create_mock_component(db, name="unknown_part")
        
        response = client.post(f"/api/v1/components/{comp.id}/discover-suppliers")
        assert response.status_code == 201
        
        data = response.json()
        assert len(data) == 0

    def test_invalid_component_ids_are_handled(self, client: TestClient):
        # 9999 does not exist
        response = client.post(f"/api/v1/components/9999/discover-suppliers")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
        
        response_get = client.get(f"/api/v1/components/9999/suppliers")
        assert response_get.status_code == 404
