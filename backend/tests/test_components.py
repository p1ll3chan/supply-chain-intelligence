import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
import pandas as pd
import io
from datetime import date

from app.models.component import Component

def generate_excel_file(data: dict) -> bytes:
    df = pd.DataFrame(data)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False)
    return output.getvalue()

class TestComponentImport:
    def test_valid_excel_import(self, client: TestClient, db: Session):
        data = {
            "component_name": ["Resistor 10k", "Capacitor 10uF"],
            "component_category": ["Passive", "Passive"],
            "quantity_required": [1000, 500],
            "unit": ["pcs", "pcs"],
            "required_date": [date(2024, 12, 1), date(2024, 12, 15)]
        }
        file_content = generate_excel_file(data)
        
        response = client.post(
            "/api/v1/components/import",
            files={"file": ("test.xlsx", file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        )
        
        assert response.status_code == 201
        assert len(response.json()) == 2

    def test_missing_column_import(self, client: TestClient):
        data = {
            "component_name": ["Resistor 10k"],
            # Missing component_category
            "quantity_required": [1000],
            "unit": ["pcs"],
            "required_date": [date(2024, 12, 1)]
        }
        file_content = generate_excel_file(data)
        
        response = client.post(
            "/api/v1/components/import",
            files={"file": ("test.xlsx", file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        )
        
        assert response.status_code == 400
        assert "Missing required columns" in response.json()["detail"]["errors"][0]["error"]

    def test_invalid_quantity_import(self, client: TestClient):
        data = {
            "component_name": ["Resistor 10k"],
            "component_category": ["Passive"],
            "quantity_required": [-10], # Invalid negative quantity
            "unit": ["pcs"],
            "required_date": [date(2024, 12, 1)]
        }
        file_content = generate_excel_file(data)
        
        response = client.post(
            "/api/v1/components/import",
            files={"file": ("test.xlsx", file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        )
        
        assert response.status_code == 400
        assert "quantity_required" in response.json()["detail"]["errors"][0]["error"]

    def test_invalid_date_import(self, client: TestClient):
        data = {
            "component_name": ["Resistor 10k"],
            "component_category": ["Passive"],
            "quantity_required": [1000],
            "unit": ["pcs"],
            "required_date": ["Not-A-Date"] # Invalid date
        }
        file_content = generate_excel_file(data)
        
        response = client.post(
            "/api/v1/components/import",
            files={"file": ("test.xlsx", file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        )
        
        assert response.status_code == 400
        assert "required_date" in response.json()["detail"]["errors"][0]["error"]

    def test_empty_component_name_import(self, client: TestClient):
        data = {
            "component_name": ["   "], # Empty / whitespace name
            "component_category": ["Passive"],
            "quantity_required": [1000],
            "unit": ["pcs"],
            "required_date": [date(2024, 12, 1)]
        }
        file_content = generate_excel_file(data)
        
        response = client.post(
            "/api/v1/components/import",
            files={"file": ("test.xlsx", file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        )
        
        assert response.status_code == 400
        assert "component_name" in response.json()["detail"]["errors"][0]["error"]
        
    def test_database_persistence_and_retrieval(self, client: TestClient, db: Session):
        # Clear existing components
        db.query(Component).delete()
        db.commit()

        data = {
            "component_name": ["Transistor"],
            "component_category": ["Active"],
            "quantity_required": [300],
            "unit": ["pcs"],
            "required_date": [date(2025, 1, 1)]
        }
        file_content = generate_excel_file(data)
        
        # Upload
        client.post(
            "/api/v1/components/import",
            files={"file": ("test.xlsx", file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        )
        
        # Retrieve via GET list
        response_list = client.get("/api/v1/components")
        assert response_list.status_code == 200
        components = response_list.json()
        assert len(components) == 1
        assert components[0]["component_name"] == "Transistor"
        
        # Retrieve via GET single
        comp_id = components[0]["id"]
        response_single = client.get(f"/api/v1/components/{comp_id}")
        assert response_single.status_code == 200
        assert response_single.json()["quantity_required"] == 300


# --- stock levels ------------------------------------------------------------------------------

def _component(db):
    from datetime import date
    from app.models.component import Component
    c = Component(component_name="Gear", component_category="x", quantity_required=10, unit="pcs",
                  required_date=date(2027, 1, 1))
    db.add(c)
    db.commit()
    return c


def test_stock_levels_can_be_recorded_and_updated(client, db):
    comp = _component(db)
    assert client.get(f"/api/v1/components/{comp.id}/inventory").status_code == 404
    body = {"current_stock": 1000, "reserved_stock": 200, "safety_stock": 100, "daily_consumption": 20}
    r = client.put(f"/api/v1/components/{comp.id}/inventory", json=body)
    assert r.status_code == 200 and r.json() == {**body, "component_id": comp.id}
    r = client.put(f"/api/v1/components/{comp.id}/inventory", json={**body, "current_stock": 500})
    assert client.get(f"/api/v1/components/{comp.id}/inventory").json()["current_stock"] == 500
    assert client.put(f"/api/v1/components/{comp.id}/inventory",
                      json={**body, "reserved_stock": 2000}).status_code == 422
    assert client.put("/api/v1/components/999999/inventory", json=body).status_code == 404


def test_only_inventory_roles_change_stock_levels(client, db, tenant):
    from app.models.tenancy import Role
    from tests.test_tenant_isolation import member_client
    comp = _component(db)
    body = {"current_stock": 10}
    officer = member_client(tenant["organization_id"], "officer@example.com", Role.PROCUREMENT_OFFICER)
    inventory = member_client(tenant["organization_id"], "stock@example.com", Role.INVENTORY_MANAGER)
    assert officer.put(f"/api/v1/components/{comp.id}/inventory", json=body).status_code == 403
    assert inventory.put(f"/api/v1/components/{comp.id}/inventory", json=body).status_code == 200
    assert officer.get(f"/api/v1/components/{comp.id}/inventory").status_code == 200
    officer.close()
    inventory.close()
