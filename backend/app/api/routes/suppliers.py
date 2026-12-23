from app.billing import PlanLimitReached
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List

from app.database.session import get_db
from app.models.component import Component
from app.models.supplier import SupplierComponent
from app.schemas.supplier import SupplierComponentResponse
from app.services.discovery.mock_provider import MockSupplierDiscoveryProvider
from app.services.discovery.service import SupplierDiscoveryService

router = APIRouter(prefix="/components", tags=["Suppliers"])

# Initialize the service with the mock provider for Phase 2
provider = MockSupplierDiscoveryProvider()
discovery_service = SupplierDiscoveryService(provider)

@router.post("/{component_id}/discover-suppliers", response_model=List[SupplierComponentResponse], status_code=status.HTTP_201_CREATED)
def discover_suppliers_for_component(component_id: int, db: Session = Depends(get_db)):
    """
    Trigger discovery of potential suppliers for a specific component.
    """
    try:
        new_links = discovery_service.discover_and_link_suppliers(db, component_id)
        return new_links
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PlanLimitReached:
        raise                                   # 402, handled app-wide
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Discovery failed: {str(e)}")


@router.get("/{component_id}/suppliers", response_model=List[SupplierComponentResponse])
def get_suppliers_for_component(component_id: int, db: Session = Depends(get_db)):
    """
    Retrieve all suppliers linked to a specific component.
    """
    component = db.query(Component).filter(Component.id == component_id).first()
    if not component:
        raise HTTPException(status_code=404, detail=f"Component with ID {component_id} not found.")

    links = db.query(SupplierComponent).filter(SupplierComponent.component_id == component_id).all()
    return links
