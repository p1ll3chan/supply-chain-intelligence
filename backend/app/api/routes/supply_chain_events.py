from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List

from app.database.session import get_db
from app.models.supply_chain_event import EventType
from app.schemas.supply_chain_event import (
    SupplyChainEventCreate,
    SupplyChainEventResponse,
    EventProcessingResponse,
    PredictionHistoryResponse,
    PAYLOAD_SCHEMAS,
)
from app.services.supply_chain_event import (
    create_event,
    get_events_for_po,
    get_prediction_history,
)

router = APIRouter(prefix="/purchase-orders", tags=["Supply Chain Events"])


@router.post("/{po_id}/events", response_model=EventProcessingResponse, status_code=status.HTTP_201_CREATED)
def create_supply_chain_event(po_id: int, event_in: SupplyChainEventCreate, db: Session = Depends(get_db)):
    """
    Create a supply chain event for a purchase order.

    Validates the payload against the event type-specific schema,
    stores the event, recalculates the ML prediction, and stores prediction history.
    """
    # Validate payload against event type-specific schema
    payload_schema = PAYLOAD_SCHEMAS.get(event_in.event_type)
    if not payload_schema:
        raise HTTPException(status_code=400, detail=f"Unknown event type: {event_in.event_type}")

    try:
        validated_payload = payload_schema.model_validate(event_in.payload).model_dump(mode='json')
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid payload for {event_in.event_type.value}: {str(e)}")

    try:
        event, prediction = create_event(
            db=db,
            po_id=po_id,
            event_type=event_in.event_type,
            payload=validated_payload,
            event_timestamp=event_in.event_timestamp,
        )
        return EventProcessingResponse(
            event_id=event.id,
            purchase_order_id=po_id,
            event_type=event_in.event_type,
            status="processed",
            updated_prediction=prediction,
        )
    except ValueError as e:
        detail = str(e)
        if "not found" in detail:
            raise HTTPException(status_code=404, detail=detail)
        raise HTTPException(status_code=400, detail=detail)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Event processing failed: {str(e)}")


@router.get("/{po_id}/events", response_model=List[SupplyChainEventResponse])
def list_supply_chain_events(po_id: int, db: Session = Depends(get_db)):
    """
    Get all supply chain events for a purchase order.
    """
    try:
        events = get_events_for_po(db, po_id)
        return events
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{po_id}/prediction-history", response_model=List[PredictionHistoryResponse])
def list_prediction_history(po_id: int, db: Session = Depends(get_db)):
    """
    Get prediction history for a purchase order.
    """
    try:
        history = get_prediction_history(db, po_id)
        return history
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
