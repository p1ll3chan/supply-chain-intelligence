"""
Purchase orders <-> Fleetbase delivery orders.

Outbound: a PO's registered shipment is sent to Fleetbase as a delivery order from the
supplier (pickup) to the buyer's warehouse (dropoff), tagged with the PO number.

Inbound: Fleetbase webhooks (and an on-demand sync) update that shipment through the same
tracking service every other source uses, so ETA, stall detection, ML arrival prediction
and inventory risk all run on the real delivery:

    order.dispatched  -> shipment in transit, PO IN_PROGRESS, SHIPMENT_DISPATCHED event
    order.started     -> shipment in transit, PO IN_PROGRESS
    order.completed   -> shipment ARRIVED, PO DELIVERED
    order.failed      -> TRANSIT_DELAY event (1 day)
    order.canceled    -> recorded for follow-up; nothing is changed automatically
    any event         -> the assigned driver's position, if known, becomes a location ping
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.integrations.fleetbase import FleetbaseClient, point_from
from app.models.purchase_order import POStatus, PurchaseOrder
from app.models.shipment import IntegrationEventReceipt, Shipment, ShipmentStatus
from app.models.supply_chain_event import EventType
from app.services.purchase_order import update_purchase_order_status
from app.services.supply_chain_event import create_event
from app.services.tracking import record_ping

logger = logging.getLogger(__name__)

PROVIDER = "fleetbase"


def _place(name: Optional[str], lat: float, lng: float) -> Dict[str, Any]:
    # street1 + coordinates lets Fleetbase skip geocoding and use our exact point
    label = name or f"{lat:.5f}, {lng:.5f}"
    return {"name": label, "street1": label, "latitude": lat, "longitude": lng}


def build_order_body(po: PurchaseOrder, shipment: Shipment) -> Dict[str, Any]:
    supplier = po.supplier
    component = po.component
    qty = f"{po.quantity:g}"
    return {
        "internal_id": po.po_number,
        "pickup": _place(shipment.origin_name or (supplier.supplier_name if supplier else None),
                         shipment.origin_latitude, shipment.origin_longitude),
        "dropoff": _place(shipment.destination_name, shipment.destination_latitude, shipment.destination_longitude),
        "notes": (f"{po.po_number}: {qty} x {component.component_name if component else 'component'}"
                  f" from {supplier.supplier_name if supplier else 'supplier'}"),
        "meta": {
            "source": "supply-chain-intelligence",
            "purchase_order_id": po.id,
            "po_number": po.po_number,
            "shipment_id": shipment.id,
            "required_by": po.required_inventory_date.isoformat() if po.required_inventory_date else None,
        },
    }


def send_to_fleetbase(db: Session, po_id: int, client: FleetbaseClient) -> Shipment:
    """Create the Fleetbase delivery order for a PO's shipment. One order per shipment."""
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise ValueError(f"Purchase order {po_id} not found.")
    if po.status not in (POStatus.PLACED, POStatus.IN_PROGRESS):
        raise ValueError(f"Only placed or in-progress orders can be sent for delivery (this one is {po.status.value}).")
    shipment = db.query(Shipment).filter(Shipment.purchase_order_id == po_id).first()
    if not shipment:
        raise ValueError("Register the shipment (origin and destination) before sending it to Fleetbase.")
    if shipment.external_order_id:
        raise ValueError(f"Already sent to Fleetbase as order {shipment.external_order_id}.")

    order = client.create_order(build_order_body(po, shipment))
    order_id = order.get("id") or order.get("public_id")
    if not order_id:
        raise ValueError("Fleetbase accepted the order but returned no order id.")

    shipment.external_provider = PROVIDER
    shipment.external_order_id = order_id
    shipment.external_status = order.get("status")
    shipment.carrier = shipment.carrier or "Fleetbase"
    tracking = order.get("tracking_number")
    if isinstance(tracking, dict):
        tracking = tracking.get("tracking_number") or tracking.get("id")
    if tracking and not shipment.tracking_number:
        shipment.tracking_number = str(tracking)
    db.commit()
    db.refresh(shipment)
    return shipment


# ---------------------------------------------------------------- inbound

def _find_shipment(db: Session, order: Dict[str, Any]) -> Optional[Shipment]:
    order_id = order.get("id") or order.get("public_id")
    if order_id:
        shipment = (db.query(Shipment)
                    .filter(Shipment.external_provider == PROVIDER, Shipment.external_order_id == order_id).first())
        if shipment:
            return shipment
    # Fall back to the PO number we sent as internal_id (e.g. the order was created by hand)
    po_number = order.get("internal_id") or (order.get("meta") or {}).get("po_number")
    if po_number:
        po = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == po_number).first()
        if po:
            return db.query(Shipment).filter(Shipment.purchase_order_id == po.id).first()
    return None


def _advance_po(db: Session, po: PurchaseOrder, target: POStatus) -> None:
    """Move a PO forward to IN_PROGRESS or DELIVERED along its allowed transitions."""
    if po.status == POStatus.PLACED:
        update_purchase_order_status(db, po.id, POStatus.IN_PROGRESS)
        db.refresh(po)
    if target == POStatus.DELIVERED and po.status == POStatus.IN_PROGRESS:
        update_purchase_order_status(db, po.id, POStatus.DELIVERED)
        db.refresh(po)


def _driver_point(order: Dict[str, Any]):
    for key in ("driver_assigned", "vehicle_assigned"):
        assigned = order.get(key)
        if isinstance(assigned, dict):
            point = point_from(assigned.get("location"))
            if point:
                return point
    return None


def apply_order_update(db: Session, shipment: Shipment, event: str, order: Dict[str, Any],
                       occurred_at: Optional[datetime] = None) -> str:
    """Apply one Fleetbase order state to our shipment. Returns a short outcome label."""
    occurred_at = occurred_at or datetime.now(timezone.utc)
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == shipment.purchase_order_id).first()
    outcomes = []

    if order.get("status"):
        shipment.external_status = order["status"]

    # Position first, so arrival/stall logic sees the latest point
    point = _driver_point(order)
    if point and shipment.status != ShipmentStatus.ARRIVED and event != "order.completed":
        result = record_ping(db, shipment, point[0], point[1], recorded_at=occurred_at, source="fleetbase")
        outcomes.append("ping")
        if result.get("raised_event"):
            outcomes.append("stall_event")

    po_open = po is not None and po.status not in (POStatus.DELIVERED, POStatus.CANCELLED)

    if event in ("order.dispatched", "order.started") and shipment.status != ShipmentStatus.ARRIVED:
        if shipment.status == ShipmentStatus.PENDING:
            shipment.status = ShipmentStatus.IN_TRANSIT
        shipment.dispatched_at = shipment.dispatched_at or occurred_at
        db.commit()
        if po_open:
            _advance_po(db, po, POStatus.IN_PROGRESS)
            if event == "order.dispatched":
                create_event(db, po.id, EventType.SHIPMENT_DISPATCHED,
                             {"dispatch_time": occurred_at.isoformat(), "source": PROVIDER}, occurred_at)
                outcomes.append("dispatched_event")
        outcomes.append("in_transit")

    elif event == "order.completed":
        if shipment.status != ShipmentStatus.ARRIVED:
            shipment.status = ShipmentStatus.ARRIVED
            shipment.arrived_at = occurred_at
        db.commit()
        if po_open:
            _advance_po(db, po, POStatus.DELIVERED)
        outcomes.append("delivered")

    elif event == "order.failed":
        db.commit()
        if po_open:
            create_event(db, po.id, EventType.TRANSIT_DELAY,
                         {"delay_days": 1, "reason": "Delivery failed in Fleetbase", "source": PROVIDER}, occurred_at)
            outcomes.append("delay_event")

    elif event == "order.canceled":
        db.commit()
        outcomes.append("canceled_needs_attention")

    else:
        db.commit()

    return ",".join(outcomes) or "no_change"


def handle_webhook(db: Session, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Process one verified Fleetbase webhook. Safe to call again for the same event id."""
    event = str(payload.get("event") or "")
    event_id = str(payload.get("id") or "")
    order = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    if not event.startswith("order.") or not order:
        return {"status": "ignored", "reason": f"not an order event: {event or 'unknown'}"}
    if not event_id:
        return {"status": "ignored", "reason": "event has no id"}

    # Claim the event id first: the unique constraint turns a concurrent retry into a duplicate
    receipt = IntegrationEventReceipt(provider=PROVIDER, event_id=event_id, event=event, outcome="processing")
    db.add(receipt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"status": "duplicate", "event_id": event_id}

    shipment = _find_shipment(db, order)
    if shipment is None:
        _finish_receipt(db, receipt, None, "unknown_order")
        return {"status": "ignored", "reason": "order is not linked to a purchase order", "event_id": event_id}

    occurred_at = _parse_time(payload.get("created_at"))
    try:
        outcome = apply_order_update(db, shipment, event, order, occurred_at)
    except ValueError as e:
        # e.g. an event for a PO that was closed by hand; record it and move on
        db.rollback()
        outcome = f"skipped: {e}"
    _finish_receipt(db, receipt, shipment.id, outcome)
    return {"status": "processed", "event_id": event_id, "event": event,
            "shipment_id": shipment.id, "outcome": outcome}


def sync_from_fleetbase(db: Session, po_id: int, client: FleetbaseClient) -> Dict[str, Any]:
    """Pull the order's current state from Fleetbase (for when webhooks cannot reach us)."""
    shipment = db.query(Shipment).filter(Shipment.purchase_order_id == po_id).first()
    if not shipment or not shipment.external_order_id:
        raise ValueError("This purchase order has not been sent to Fleetbase.")
    order = client.get_order(shipment.external_order_id)
    status = str(order.get("status") or "").lower()
    event = {"dispatched": "order.dispatched", "started": "order.started", "enroute": "order.started",
             "driver_enroute": "order.started", "completed": "order.completed",
             "failed": "order.failed", "canceled": "order.canceled"}.get(status, "order.updated")
    outcome = apply_order_update(db, shipment, event, order)
    return {"order_id": shipment.external_order_id, "fleetbase_status": order.get("status"), "outcome": outcome}


def _finish_receipt(db: Session, receipt: IntegrationEventReceipt, shipment_id: Optional[int], outcome: str) -> None:
    db.refresh(receipt)
    receipt.shipment_id = shipment_id
    receipt.outcome = outcome[:250]
    db.commit()


def _parse_time(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)
