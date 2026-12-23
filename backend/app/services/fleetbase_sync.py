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
    order.failed / order.delivery_attempt_failed -> TRANSIT_DELAY event (1 day)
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
from app.models.shipment import IntegrationEventReceipt, LocationPing, Shipment, ShipmentStatus
from app.models.supply_chain_event import EventType, SupplyChainEvent
from app.services.geo import haversine_km
from app.services.purchase_order import update_purchase_order_status
from app.services.supply_chain_event import create_event
from app.services.tracking import record_ping
from app.tenancy import system_scope, tenant_scope

logger = logging.getLogger(__name__)

PROVIDER = "fleetbase"
# A driver reported at the same spot (within 20 m) as a ping under 5 minutes old is not a new ping
REPEAT_POINT_KM = 0.02
REPEAT_POINT_SECONDS = 300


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
    """Find the shipment a Fleetbase order belongs to, in whichever organization owns it.

    Runs across organizations (the webhook does not say which tenant it is for), so it only
    returns a match that is unambiguous; the caller then works inside that shipment's tenant.
    """
    with system_scope(db):
        order_id = order.get("id") or order.get("public_id")
        if order_id:
            shipment = (db.query(Shipment)
                        .filter(Shipment.external_provider == PROVIDER, Shipment.external_order_id == order_id).first())
            if shipment:
                return shipment
        # Fall back to the PO number we sent as internal_id (e.g. the order was created by hand).
        # PO numbers are unique per organization only, so use it only if exactly one matches.
        po_number = order.get("internal_id") or (order.get("meta") or {}).get("po_number")
        if po_number:
            pos = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == po_number).limit(2).all()
            if len(pos) == 1:
                return db.query(Shipment).filter(Shipment.purchase_order_id == pos[0].id,
                                                 Shipment.organization_id == pos[0].organization_id).first()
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


def _is_repeat_point(db: Session, shipment: Shipment, lat: float, lng: float, at: datetime) -> bool:
    """True when the driver has not moved since the last ping a few minutes ago (polling noise).
    Pings older than that are kept even if unmoved, so stall detection still sees a stopped truck."""
    last = (db.query(LocationPing).filter(LocationPing.shipment_id == shipment.id)
            .order_by(LocationPing.recorded_at.desc()).first())
    if last is None:
        return False
    last_at = last.recorded_at if last.recorded_at.tzinfo else last.recorded_at.replace(tzinfo=timezone.utc)
    return (haversine_km(last.latitude, last.longitude, lat, lng) <= REPEAT_POINT_KM
            and (at - last_at).total_seconds() < REPEAT_POINT_SECONDS)


def _remember_driver(shipment: Shipment, order: Dict[str, Any]) -> None:
    driver = order.get("driver_assigned")
    if isinstance(driver, dict) and driver.get("id"):
        shipment.external_driver_id = driver.get("id")
        shipment.external_driver_name = driver.get("name")
    elif "driver_assigned" in order and not driver:
        shipment.external_driver_id = shipment.external_driver_name = None


def apply_order_update(db: Session, shipment: Shipment, event: str, order: Dict[str, Any],
                       occurred_at: Optional[datetime] = None, failure_reason: Optional[str] = None) -> str:
    """Apply one Fleetbase order state to our shipment. Returns a short outcome label."""
    occurred_at = occurred_at or datetime.now(timezone.utc)
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == shipment.purchase_order_id).first()
    outcomes = []

    if order.get("status"):
        shipment.external_status = order["status"]
    _remember_driver(shipment, order)
    shipment.external_synced_at = datetime.now(timezone.utc)

    # Position first, so arrival/stall logic sees the latest point
    point = _driver_point(order)
    if point and shipment.status != ShipmentStatus.ARRIVED and event != "order.completed" \
            and not _is_repeat_point(db, shipment, point[0], point[1], occurred_at):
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
            if event == "order.dispatched" and not _already_dispatched(db, po.id):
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

    elif event in ("order.failed", "order.delivery_attempt_failed"):
        db.commit()
        if po_open:
            create_event(db, po.id, EventType.TRANSIT_DELAY,
                         {"delay_days": 1, "reason": failure_reason or "Delivery attempt failed in Fleetbase",
                          "source": PROVIDER}, occurred_at)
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

    shipment = _find_shipment(db, order)
    if shipment is None:
        # No tenant to file it under, so nothing is stored.
        return {"status": "ignored", "reason": "order is not linked to a purchase order", "event_id": event_id}
    with tenant_scope(db, shipment.organization_id):
        return _process_webhook(db, shipment, payload, event, event_id, order)


def _process_webhook(db: Session, shipment: Shipment, payload: Dict[str, Any], event: str, event_id: str,
                     order: Dict[str, Any]) -> Dict[str, Any]:
    # Claim the event id first: the unique constraint turns a concurrent retry into a duplicate
    receipt = IntegrationEventReceipt(provider=PROVIDER, event_id=event_id, event=event, outcome="processing")
    db.add(receipt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"status": "duplicate", "event_id": event_id}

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


STATUS_EVENTS = {"dispatched": "order.dispatched", "started": "order.started", "enroute": "order.started",
                 "driver_enroute": "order.started", "completed": "order.completed",
                 "failed": "order.failed", "canceled": "order.canceled"}


def _linked_shipment(db: Session, po_id: int) -> Shipment:
    shipment = db.query(Shipment).filter(Shipment.purchase_order_id == po_id).first()
    if not shipment or not shipment.external_order_id:
        raise ValueError("This purchase order has not been sent to Fleetbase.")
    return shipment


def _apply_current_state(db: Session, shipment: Shipment, order: Dict[str, Any],
                         failure_reason: Optional[str] = None, force_event: Optional[str] = None) -> str:
    """Apply a freshly read order. Only a status *change* counts as an event, so polling the
    same 'dispatched' order every few seconds does not record a new dispatch each time."""
    previous = (shipment.external_status or "").lower()
    status = str(order.get("status") or "").lower()
    event = force_event or (STATUS_EVENTS.get(status, "order.updated") if status != previous else "order.updated")
    return apply_order_update(db, shipment, event, order, failure_reason=failure_reason)


def sync_from_fleetbase(db: Session, po_id: int, client: FleetbaseClient) -> Dict[str, Any]:
    """Pull the order's current state from Fleetbase (for when webhooks cannot reach us)."""
    shipment = _linked_shipment(db, po_id)
    order = client.get_order(shipment.external_order_id)
    outcome = _apply_current_state(db, shipment, order)
    return {"order_id": shipment.external_order_id, "fleetbase_status": order.get("status"), "outcome": outcome}


# ---------------------------------------------------------------- dispatch actions

def dispatch_delivery(db: Session, po_id: int, client: FleetbaseClient, driver_id: str) -> Dict[str, Any]:
    """Assign a Fleetbase driver and dispatch the delivery."""
    shipment = _linked_shipment(db, po_id)
    if shipment.status == ShipmentStatus.ARRIVED:
        raise ValueError("This delivery has already arrived.")
    client.assign_driver(shipment.external_order_id, driver_id)
    order = client.dispatch_order(shipment.external_order_id)
    if not order.get("driver_assigned"):
        order = client.get_order(shipment.external_order_id)  # dispatch may not echo the driver
    outcome = _apply_current_state(db, shipment, order)
    return {"order_id": shipment.external_order_id, "fleetbase_status": order.get("status"), "outcome": outcome}


def complete_delivery(db: Session, po_id: int, client: FleetbaseClient) -> Dict[str, Any]:
    """Mark the delivery done in Fleetbase; the PO becomes DELIVERED."""
    shipment = _linked_shipment(db, po_id)
    order = client.complete_order(shipment.external_order_id)
    outcome = _apply_current_state(db, shipment, order, force_event="order.completed")
    return {"order_id": shipment.external_order_id, "fleetbase_status": order.get("status"), "outcome": outcome}


def fail_delivery(db: Session, po_id: int, client: FleetbaseClient, reason: str, outcome: str) -> Dict[str, Any]:
    """Record a failed delivery attempt in Fleetbase and a one-day transit delay here."""
    from app.integrations.fleetbase import FAIL_OUTCOMES, FAIL_REASONS
    if reason not in FAIL_REASONS:
        raise ValueError(f"reason must be one of: {', '.join(FAIL_REASONS)}")
    if outcome not in FAIL_OUTCOMES:
        raise ValueError(f"outcome must be one of: {', '.join(FAIL_OUTCOMES)}")
    shipment = _linked_shipment(db, po_id)
    client.fail_order(shipment.external_order_id, reason, outcome)
    order = client.get_order(shipment.external_order_id)
    label = f"Delivery attempt failed: {FAIL_REASONS[reason]} ({FAIL_OUTCOMES[outcome].lower()})"
    result = _apply_current_state(db, shipment, order, failure_reason=label,
                                  force_event="order.delivery_attempt_failed")
    return {"order_id": shipment.external_order_id, "fleetbase_status": order.get("status"), "outcome": result}


def _already_dispatched(db: Session, po_id: int) -> bool:
    return any((e.payload or {}).get("source") == PROVIDER
               for e in db.query(SupplyChainEvent).filter(SupplyChainEvent.purchase_order_id == po_id,
                                                          SupplyChainEvent.event_type == EventType.SHIPMENT_DISPATCHED))


def open_fleetbase_po_ids(db: Session) -> list:
    """POs whose Fleetbase delivery is still worth polling, as (organization_id, po_id) pairs.

    Lists across organizations; each sync then runs inside its own organization.
    """
    with system_scope(db):
        rows = (db.query(Shipment.organization_id, Shipment.purchase_order_id)
                .join(PurchaseOrder, PurchaseOrder.id == Shipment.purchase_order_id)
                .filter(Shipment.external_provider == PROVIDER,
                        Shipment.status != ShipmentStatus.ARRIVED,
                        PurchaseOrder.status.notin_([POStatus.DELIVERED, POStatus.CANCELLED]))
                .all())
    return [(org_id, po_id) for org_id, po_id in rows]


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
