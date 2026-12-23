from sqlalchemy.orm import Session
from typing import List
from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.services.discovery.provider import SupplierDiscoveryProvider

class SupplierDiscoveryService:
    def __init__(self, provider: SupplierDiscoveryProvider):
        self.provider = provider

    def discover_and_link_suppliers(self, db: Session, component_id: int) -> List[SupplierComponent]:
        """
        Discovers potential suppliers for a given component and links them.
        """
        # 1. Get Component
        component = db.query(Component).filter(Component.id == component_id).first()
        if not component:
            raise ValueError(f"Component with ID {component_id} not found.")

        # 2. Supplier Discovery
        candidates = self.provider.discover_suppliers(
            component_name=component.component_name,
            component_category=component.component_category
        )

        linked_suppliers = []

        # 3. Candidate Validation & Save
        for candidate in candidates:
            # Check for duplicate supplier by name
            supplier_name = candidate["supplier_name"]
            supplier = db.query(Supplier).filter(Supplier.supplier_name == supplier_name).first()
            
            if not supplier:
                from app import billing
                billing.check_count(db, "suppliers", db.query(Supplier).count())
                supplier = Supplier(
                    supplier_name=supplier_name,
                    website=candidate.get("website"),
                    contact_email=candidate.get("contact_email"),
                    contact_phone=candidate.get("contact_phone"),
                    location=candidate.get("location")
                )
                db.add(supplier)
                db.flush() # flush to get the supplier.id

            # 4. Link Supplier to Component
            # Prevent duplicate links
            link = db.query(SupplierComponent).filter(
                SupplierComponent.supplier_id == supplier.id,
                SupplierComponent.component_id == component.id
            ).first()

            if not link:
                link = SupplierComponent(
                    supplier_id=supplier.id,
                    component_id=component.id,
                    confidence_score=candidate.get("confidence_score", 0.0),
                    discovery_source="mock_provider",
                    verification_status="pending"
                )
                db.add(link)
                linked_suppliers.append(link)

        db.commit()
        return linked_suppliers
