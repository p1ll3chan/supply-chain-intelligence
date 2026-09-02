from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from app.database.session import get_db
from app.models.purchase_order import PurchaseOrder, POStatus
from app.models.inventory import InventoryProfile
from app.schemas.inventory import InventoryRiskResponse
from app.services.inventory_risk import calculate_inventory_risk

router = APIRouter(prefix="/purchase-orders", tags=["Inventory Risk"])


@router.get("/{po_id}/inventory-risk", response_model=InventoryRiskResponse)
def get_inventory_risk(po_id: int, db: Session = Depends(get_db)):
    """
    Calculate inventory and production risk for a purchase order.

    Uses current inventory state and predicted arrival date to determine
    stockout risk, safety stock violations, and production units at risk.
    """
    # Get purchase order
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise HTTPException(status_code=404, detail=f"Purchase order {po_id} not found.")

    # Only calculate for active orders
    if po.status in [POStatus.DELIVERED, POStatus.CANCELLED]:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot calculate risk for {po.status.value} orders."
        )

    # Get inventory profile for this component
    profile = db.query(InventoryProfile).filter(
        InventoryProfile.component_id == po.component_id
    ).first()
    if not profile:
        raise HTTPException(
            status_code=404,
            detail=f"No inventory profile found for component {po.component_id}."
        )

    # Get component name
    from app.models.component import Component
    component = db.query(Component).filter(Component.id == po.component_id).first()
    component_name = component.component_name if component else "Unknown"

    # Calculate days until arrival
    # Use ML prediction if available, otherwise use required_inventory_date
    now = datetime.now(timezone.utc)

    # Try to get predicted arrival from prediction history
    from app.models.supply_chain_event import PredictionHistory
    latest_prediction = (
        db.query(PredictionHistory)
        .filter(PredictionHistory.purchase_order_id == po_id)
        .order_by(PredictionHistory.created_at.desc())
        .first()
    )

    if latest_prediction:
        predicted_arrival = latest_prediction.predicted_arrival_date
    elif po.promised_delivery_date:
        predicted_arrival = po.promised_delivery_date
    else:
        predicted_arrival = po.required_inventory_date

    # Ensure timezone aware
    if predicted_arrival.tzinfo is None:
        predicted_arrival = predicted_arrival.replace(tzinfo=timezone.utc)

    days_until_arrival = max(0, (predicted_arrival - now).days)

    # Calculate risk
    risk = calculate_inventory_risk(
        current_stock=profile.current_stock,
        reserved_stock=profile.reserved_stock,
        safety_stock=profile.safety_stock,
        daily_consumption=profile.daily_consumption,
        days_until_arrival=days_until_arrival,
        order_quantity=po.quantity,
        required_production_quantity=po.quantity,
    )

    return InventoryRiskResponse(
        purchase_order_id=po.id,
        po_number=po.po_number,
        component_id=po.component_id,
        component_name=component_name,
        projected_stock_at_arrival=risk["projected_stock_at_arrival"],
        available_stock=risk["available_stock"],
        days_until_stockout=risk["days_until_stockout"],
        days_until_arrival=days_until_arrival,
        stockout_risk=risk["stockout_risk"],
        safety_stock_violation=risk["safety_stock_violation"],
        production_units_at_risk=risk["production_units_at_risk"],
        is_critical=risk["is_critical"],
        risk_summary=risk["risk_summary"],
        inventory_profile={
            "current_stock": profile.current_stock,
            "reserved_stock": profile.reserved_stock,
            "safety_stock": profile.safety_stock,
            "daily_consumption": profile.daily_consumption,
        },
    )
