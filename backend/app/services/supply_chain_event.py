from sqlalchemy.orm import Session
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from app.models.purchase_order import PurchaseOrder, POStatus
from app.models.supply_chain_event import SupplyChainEvent, PredictionHistory, EventType
from app.ml.feature_engineering import extract_features_from_po
from app.ml.event_feature_updates import apply_event_to_features
from app.ml.prediction import predict_from_features, determine_risk_level


# Events that someone should hear about without opening the order
PROBLEM_EVENTS = {"SUPPLIER_DELAY", "QUALITY_FAILURE", "TRANSIT_DELAY", "WAREHOUSE_DELAY"}


def create_event(
    db: Session,
    po_id: int,
    event_type: EventType,
    payload: Dict[str, Any],
    event_timestamp: Optional[datetime] = None,
) -> tuple[SupplyChainEvent, Dict[str, Any]]:
    """
    Process a supply chain event: store it, update features, recalculate prediction.

    Returns:
        Tuple of (stored event, updated prediction dict)
    """
    # Fetch purchase order
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise ValueError(f"Purchase order {po_id} not found.")

    # Validate PO is in an active state
    if po.status in [POStatus.DELIVERED, POStatus.CANCELLED]:
        raise ValueError(f"Cannot process events for {po.status.value} orders.")

    # Handle timestamp
    if event_timestamp is None:
        event_timestamp = datetime.now(timezone.utc)
    elif event_timestamp.tzinfo is None:
        event_timestamp = event_timestamp.replace(tzinfo=timezone.utc)
    elif event_timestamp.tzinfo != timezone.utc:
        event_timestamp = event_timestamp.astimezone(timezone.utc)

    # Store event
    event = SupplyChainEvent(
        purchase_order_id=po_id,
        event_type=event_type,
        event_timestamp=event_timestamp,
        payload=payload,
    )
    db.add(event)
    event_name = getattr(event_type, "value", event_type)
    if event_name in PROBLEM_EVENTS:
        from app.auth.permissions import Perm
        from app.services.notifications.inbox import notify
        label = event_name.replace("_", " ").lower()
        notify(db, "delivery.problem", f"{po.po_number}: {label}",
               permissions=[Perm.LOGISTICS_MANAGE, Perm.PO_APPROVE],
               body=(payload or {}).get("reason") or (payload or {}).get("description")
               or "The arrival forecast has been updated.", link="#prediction")
    db.commit()
    db.refresh(event)

    # Extract base features
    base_features = extract_features_from_po(db, po)

    # Apply event adjustments
    adjusted_features = apply_event_to_features(base_features, event_type, payload)

    # Get prediction from adjusted features
    result = predict_from_features(adjusted_features)

    # Calculate predicted arrival date
    order_date = po.order_date or datetime.now(timezone.utc)
    if order_date.tzinfo is None:
        order_date = order_date.replace(tzinfo=timezone.utc)
    predicted_arrival_date = order_date + __import__("datetime").timedelta(
        days=max(1, int(__import__("numpy").ceil(result["predicted_days"])))
    )

    # Calculate days remaining
    now = datetime.now(timezone.utc)
    days_remaining = max(0, (predicted_arrival_date - now).days)

    # Determine risk level
    risk_level = result["risk_level"]

    # Check if late
    required_date = po.required_inventory_date
    if required_date and required_date.tzinfo is None:
        required_date = required_date.replace(tzinfo=timezone.utc)
    is_late = predicted_arrival_date > required_date if required_date else False

    # Store prediction history
    prediction_entry = PredictionHistory(
        purchase_order_id=po_id,
        predicted_arrival_date=predicted_arrival_date,
        predicted_days_remaining=float(days_remaining),
        delay_probability=result["delay_probability"],
        risk_level=risk_level,
        is_predicted_late=is_late,
        triggering_event_id=event.id,
        model_info={
            "regression_model": "event-triggered",
            "classification_model": "event-triggered",
            "data_label": "SYNTHETIC DATA - For demonstration purposes only",
        },
    )
    db.add(prediction_entry)
    db.commit()

    prediction_dict = {
        "predicted_arrival_date": predicted_arrival_date.isoformat(),
        "predicted_days_remaining": days_remaining,
        "delay_probability": round(result["delay_probability"], 4),
        "risk_level": risk_level,
        "is_predicted_late": is_late,
    }

    return event, prediction_dict


def get_events_for_po(db: Session, po_id: int) -> list[SupplyChainEvent]:
    """Get all events for a purchase order, ordered by timestamp ascending."""
    # Verify PO exists
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise ValueError(f"Purchase order {po_id} not found.")

    return (
        db.query(SupplyChainEvent)
        .filter(SupplyChainEvent.purchase_order_id == po_id)
        .order_by(SupplyChainEvent.event_timestamp.asc())
        .all()
    )


def get_prediction_history(db: Session, po_id: int) -> list[PredictionHistory]:
    """Get prediction history for a purchase order, ordered by created_at ascending."""
    # Verify PO exists
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise ValueError(f"Purchase order {po_id} not found.")

    return (
        db.query(PredictionHistory)
        .filter(PredictionHistory.purchase_order_id == po_id)
        .order_by(PredictionHistory.created_at.asc())
        .all()
    )
