"""
Live shipment tracking.

Location pings arrive from a GPS device, a driver app or a carrier API. From them we derive
progress, remaining distance, a speed-based ETA, arrival, and stalls. A stall raises a
TRANSIT_DELAY supply-chain event so the ML arrival prediction updates automatically.
"""
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.models.purchase_order import PurchaseOrder, POStatus
from app.models.shipment import LocationPing, Shipment, ShipmentStatus, TransportMode
from app.models.supply_chain_event import EventType
from app.services.geo import haversine_km

ARRIVAL_RADIUS_KM = 2.0
STALL_HOURS = 6.0
STALL_MIN_MOVEMENT_KM = 2.0
# Realistic door-to-door progress per day, including stops, loading and checkposts
KM_PER_DAY = {TransportMode.ROAD: 350.0, TransportMode.RAIL: 450.0, TransportMode.AIR: 2500.0,
              TransportMode.SEA: 500.0}
ROUTE_FACTOR = {TransportMode.ROAD: 1.3, TransportMode.RAIL: 1.2, TransportMode.AIR: 1.05, TransportMode.SEA: 1.4}


def _utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def create_shipment(db: Session, po_id: int, **fields) -> Shipment:
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise ValueError(f"Purchase order {po_id} not found.")
    if db.query(Shipment).filter(Shipment.purchase_order_id == po_id).first():
        raise ValueError(f"Purchase order {po_id} already has a shipment.")
    supplier = po.supplier
    if fields.get("origin_latitude") is None and supplier is not None and supplier.latitude is not None:
        fields["origin_latitude"], fields["origin_longitude"] = supplier.latitude, supplier.longitude
        fields.setdefault("origin_name", supplier.location or supplier.supplier_name)
    if fields.get("origin_latitude") is None or fields.get("origin_longitude") is None:
        raise ValueError("Origin coordinates are required (the supplier has no location on file).")
    shipment = Shipment(purchase_order_id=po_id, **{k: v for k, v in fields.items() if v is not None})
    db.add(shipment)
    db.commit()
    db.refresh(shipment)
    return shipment


def record_ping(db: Session, shipment: Shipment, latitude: float, longitude: float,
                recorded_at: Optional[datetime] = None, speed_kmph: Optional[float] = None,
                source: Optional[str] = None) -> Dict[str, Any]:
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Invalid coordinates.")
    if shipment.status == ShipmentStatus.ARRIVED:
        raise ValueError("Shipment has already arrived.")
    recorded_at = _utc(recorded_at) or datetime.now(timezone.utc)

    ping = LocationPing(shipment_id=shipment.id, latitude=latitude, longitude=longitude,
                        speed_kmph=speed_kmph, source=source, recorded_at=recorded_at)
    db.add(ping)
    if shipment.dispatched_at is None:
        shipment.dispatched_at = recorded_at
    db.flush()

    raised_event = None
    remaining = haversine_km(latitude, longitude, shipment.destination_latitude, shipment.destination_longitude)
    if remaining <= ARRIVAL_RADIUS_KM:
        shipment.status = ShipmentStatus.ARRIVED
        shipment.arrived_at = recorded_at
    else:
        stalled_hours = _stalled_hours(db, shipment, ping)
        if stalled_hours is not None:
            if shipment.status != ShipmentStatus.STALLED:   # raise once per stall episode
                shipment.status = ShipmentStatus.STALLED
                raised_event = _raise_transit_delay(db, shipment, stalled_hours, latitude, longitude)
        else:
            shipment.status = ShipmentStatus.IN_TRANSIT
    db.commit()
    db.refresh(shipment)
    return {"ping_id": ping.id, "status": shipment.status.value, "raised_event": raised_event}


def _stalled_hours(db: Session, shipment: Shipment, latest: LocationPing) -> Optional[float]:
    """Hours without meaningful movement, if at least STALL_HOURS; else None."""
    window_start = latest.recorded_at - timedelta(hours=STALL_HOURS)
    older = (db.query(LocationPing)
             .filter(LocationPing.shipment_id == shipment.id, LocationPing.recorded_at <= window_start)
             .order_by(LocationPing.recorded_at.desc()).first())
    if older is None:
        return None
    # every ping since 'older' must be within the movement threshold of it
    recent = (db.query(LocationPing)
              .filter(LocationPing.shipment_id == shipment.id, LocationPing.recorded_at >= older.recorded_at).all())
    if any(haversine_km(older.latitude, older.longitude, p.latitude, p.longitude) > STALL_MIN_MOVEMENT_KM
           for p in recent):
        return None
    return (_utc(latest.recorded_at) - _utc(older.recorded_at)).total_seconds() / 3600


def _raise_transit_delay(db, shipment, stalled_hours, lat, lon) -> Optional[Dict[str, Any]]:
    from app.services.supply_chain_event import create_event
    po = shipment.purchase_order if hasattr(shipment, "purchase_order") else None
    po = po or db.query(PurchaseOrder).filter(PurchaseOrder.id == shipment.purchase_order_id).first()
    if po is None or po.status in (POStatus.DELIVERED, POStatus.CANCELLED):
        return None
    delay_days = max(1, math.ceil(stalled_hours / 24))
    db.commit()  # persist ping/status before the event service commits on its own session work
    event, prediction = create_event(db, po.id, EventType.TRANSIT_DELAY, {
        "delay_days": delay_days, "reason": f"Vehicle stationary for {stalled_hours:.1f} h",
        "location": {"latitude": lat, "longitude": lon}, "source": "live_tracking",
    })
    return {"event_id": event.id, "event_type": event.event_type.value, "delay_days": delay_days,
            "prediction": prediction}


def tracking_summary(db: Session, shipment: Shipment, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = _utc(now) or datetime.now(timezone.utc)
    pings = sorted(shipment.pings, key=lambda p: _utc(p.recorded_at))
    factor = ROUTE_FACTOR[shipment.mode]
    total_km = haversine_km(shipment.origin_latitude, shipment.origin_longitude,
                            shipment.destination_latitude, shipment.destination_longitude) * factor
    if pings:
        cur = pings[-1]
        current = {"latitude": cur.latitude, "longitude": cur.longitude, "recorded_at": _utc(cur.recorded_at).isoformat()}
        remaining_km = haversine_km(cur.latitude, cur.longitude, shipment.destination_latitude,
                                    shipment.destination_longitude) * factor
    else:
        current, remaining_km = None, total_km

    # Observed pace over the trip so far, bounded to a plausible range for the mode
    planned = KM_PER_DAY[shipment.mode]
    km_per_day = planned
    if len(pings) >= 2:
        hours = (_utc(pings[-1].recorded_at) - _utc(pings[0].recorded_at)).total_seconds() / 3600
        covered = sum(haversine_km(a.latitude, a.longitude, b.latitude, b.longitude) for a, b in zip(pings, pings[1:])) * factor
        if hours >= 2 and covered > 0:
            km_per_day = max(planned * 0.25, min(planned * 2, covered / hours * 24))

    if shipment.status == ShipmentStatus.ARRIVED:
        eta, remaining_km = _utc(shipment.arrived_at), 0.0
    else:
        base = _utc(pings[-1].recorded_at) if pings else now
        eta = max(now, base + timedelta(days=remaining_km / km_per_day))

    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == shipment.purchase_order_id).first()
    required = _utc(po.required_inventory_date) if po else None
    slack_days = round((required - eta).total_seconds() / 86400, 2) if required and eta else None
    return {
        "shipment_id": shipment.id,
        "purchase_order_id": shipment.purchase_order_id,
        "status": shipment.status.value,
        "mode": shipment.mode.value,
        "carrier": shipment.carrier,
        "vehicle_number": shipment.vehicle_number,
        "origin": {"name": shipment.origin_name, "latitude": shipment.origin_latitude,
                   "longitude": shipment.origin_longitude},
        "destination": {"name": shipment.destination_name, "latitude": shipment.destination_latitude,
                        "longitude": shipment.destination_longitude},
        "current_position": current,
        "total_distance_km": round(total_km, 1),
        "remaining_distance_km": round(remaining_km, 1),
        "progress_pct": round(100 * (1 - remaining_km / total_km), 1) if total_km > 0 else 100.0,
        "pace_km_per_day": round(km_per_day, 1),
        "eta": eta.isoformat() if eta else None,
        "required_inventory_date": required.isoformat() if required else None,
        "slack_days": slack_days,
        "on_track": slack_days is None or slack_days >= 0,
        "path": [{"latitude": p.latitude, "longitude": p.longitude, "recorded_at": _utc(p.recorded_at).isoformat()}
                 for p in pings],
    }
