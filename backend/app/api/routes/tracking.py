from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.buyer import BuyerProfile
from app.models.shipment import Shipment
from app.schemas.platform import LocationPingIn, ShipmentCreate
from app.services.disruption import assess_disruption
from app.services.tracking import create_shipment, record_ping, tracking_summary

router = APIRouter(tags=["Live Tracking & Disruptions"])


@router.post("/purchase-orders/{po_id}/shipment", status_code=status.HTTP_201_CREATED)
def register_shipment(po_id: int, body: ShipmentCreate, db: Session = Depends(get_db)):
    """Register the shipment for a PO. Origin defaults to the supplier's location."""
    fields = body.model_dump(exclude={"buyer_profile_id"})
    if fields["destination_latitude"] is None or fields["destination_longitude"] is None:
        buyer = db.get(BuyerProfile, body.buyer_profile_id) if body.buyer_profile_id else None
        if not buyer or buyer.delivery_latitude is None:
            raise HTTPException(400, "Give destination coordinates or a buyer_profile_id with a delivery location.")
        fields["destination_latitude"], fields["destination_longitude"] = buyer.delivery_latitude, buyer.delivery_longitude
        fields["destination_name"] = fields["destination_name"] or buyer.delivery_city
    try:
        shipment = create_shipment(db, po_id, **fields)
    except ValueError as e:
        raise HTTPException(400 if "already" in str(e) or "required" in str(e) else 404, str(e))
    return tracking_summary(db, shipment)


@router.post("/shipments/{shipment_id}/pings", status_code=status.HTTP_201_CREATED)
def add_ping(shipment_id: int, body: LocationPingIn, db: Session = Depends(get_db)):
    """Receive a GPS position from a tracker, driver app or carrier API."""
    shipment = db.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(404, f"Shipment {shipment_id} not found.")
    try:
        result = record_ping(db, shipment, body.latitude, body.longitude, recorded_at=body.recorded_at,
                             speed_kmph=body.speed_kmph, source=body.source)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {**result, "tracking": tracking_summary(db, shipment)}


@router.get("/purchase-orders/{po_id}/tracking")
def get_tracking(po_id: int, db: Session = Depends(get_db)):
    shipment = db.query(Shipment).filter(Shipment.purchase_order_id == po_id).first()
    if not shipment:
        raise HTTPException(404, f"No shipment registered for purchase order {po_id}.")
    return tracking_summary(db, shipment)


@router.get("/purchase-orders/{po_id}/disruption")
def get_disruption(po_id: int, db: Session = Depends(get_db)):
    """Expected delay, stock impact and ranked recovery options for a purchase order."""
    try:
        return assess_disruption(db, po_id)
    except ValueError as e:
        raise HTTPException(404 if "not found" in str(e) else 400, str(e))
