"""Fleetbase integration: send POs for delivery, receive delivery webhooks, manual sync."""
import json
import logging

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.database.session import get_db
from app.integrations import fleetbase
from app.integrations.fleetbase import FleetbaseError
from app.services import fleetbase_autosync
from app.services.deliveries import list_deliveries
from app.services.fleetbase_sync import (complete_delivery, dispatch_delivery, fail_delivery, handle_webhook,
                                         send_to_fleetbase, sync_from_fleetbase)
from app.services.tracking import tracking_summary

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Fleetbase Integration"])


def _client():
    try:
        return fleetbase.get_client()
    except FleetbaseError as e:
        raise HTTPException(503, str(e))


def _fleetbase_error(e: FleetbaseError) -> HTTPException:
    # Fleetbase rejecting our request (4xx) is a bad gateway for our caller; unreachable is 503
    return HTTPException(503 if e.status_code is None else 502, str(e))


@router.get("/integrations/fleetbase/status")
def fleetbase_status():
    """Whether the integration is configured (never returns the secrets)."""
    s = get_settings()
    return {
        "configured": fleetbase.is_configured(),
        "api_url": s.FLEETBASE_API_URL or None,
        "console_url": s.FLEETBASE_CONSOLE_URL or None,
        "webhook_signing": bool(s.FLEETBASE_WEBHOOK_SECRET),
        "autosync": dict(fleetbase_autosync.STATE),
        "fail_reasons": fleetbase.FAIL_REASONS,
        "fail_outcomes": fleetbase.FAIL_OUTCOMES,
    }


# ---------------------------------------------------------------- drivers

def _driver_out(d: dict) -> dict:
    point = fleetbase.point_from(d.get("location"))
    return {
        "id": d.get("id") or d.get("public_id"),
        "name": d.get("name"),
        "phone": d.get("phone"),
        "online": bool(d.get("online")),
        "status": d.get("current_status") or d.get("status"),
        "vehicle_name": d.get("vehicle_name"),
        "current_order": d.get("current_order_reference"),
        "location": {"latitude": point[0], "longitude": point[1]} if point else None,
        "updated_at": d.get("updated_at"),
    }


@router.get("/integrations/fleetbase/drivers")
def list_drivers():
    """Fleetbase drivers with their online state and last known position."""
    client = _client()
    try:
        return [_driver_out(d) for d in client.list_drivers() if isinstance(d, dict)]
    except FleetbaseError as e:
        raise _fleetbase_error(e)
    finally:
        client.close()


@router.post("/integrations/fleetbase/drivers", status_code=201)
def add_driver(body: DriverCreate):
    """Add a driver in Fleetbase. Name only is fine; they sign in to the driver app later."""
    client = _client()
    try:
        return _driver_out(client.create_driver(body.name.strip(), body.phone))
    except FleetbaseError as e:
        raise _fleetbase_error(e)
    finally:
        client.close()


# ---------------------------------------------------------------- dispatch actions

def _with_client(call):
    """Run call(client), mapping our validation errors to 400 and Fleetbase errors to 502/503."""
    client = _client()
    try:
        return call(client)
    except ValueError as e:
        raise HTTPException(404 if "not found" in str(e) else 400, str(e))
    except FleetbaseError as e:
        raise _fleetbase_error(e)
    finally:
        client.close()


class DispatchRequest(BaseModel):
    driver_id: str = Field(..., min_length=1, description="Fleetbase driver id, e.g. driver_abc123")


class FailRequest(BaseModel):
    reason: str = Field(..., description="One of the fail_reasons from /integrations/fleetbase/status")
    outcome: str = Field("try_later", description="One of the fail_outcomes")


class DriverCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=191)
    phone: Optional[str] = Field(None, max_length=32)


@router.post("/purchase-orders/{po_id}/fleetbase-dispatch")
def dispatch(po_id: int, body: DispatchRequest, db: Session = Depends(get_db)):
    """Assign a Fleetbase driver to this PO's delivery and dispatch it."""
    return _with_client(lambda c: dispatch_delivery(db, po_id, c, body.driver_id))


@router.post("/purchase-orders/{po_id}/fleetbase-complete")
def complete(po_id: int, db: Session = Depends(get_db)):
    """Mark the delivery done in Fleetbase; the PO becomes DELIVERED."""
    return _with_client(lambda c: complete_delivery(db, po_id, c))


@router.post("/purchase-orders/{po_id}/fleetbase-fail")
def fail(po_id: int, body: FailRequest, db: Session = Depends(get_db)):
    """Record a failed delivery attempt in Fleetbase; raises a one-day TRANSIT_DELAY here."""
    return _with_client(lambda c: fail_delivery(db, po_id, c, body.reason, body.outcome))


@router.get("/deliveries")
def deliveries(db: Session = Depends(get_db)):
    """All shipments for the map (route, trail, ETA, driver) and placed POs not yet shipped."""
    return list_deliveries(db)


@router.post("/purchase-orders/{po_id}/fleetbase-order", status_code=201)
def create_fleetbase_order(po_id: int, db: Session = Depends(get_db)):
    """Create a Fleetbase delivery order for this PO's shipment (supplier -> warehouse)."""
    client = _client()
    try:
        shipment = send_to_fleetbase(db, po_id, client)
    except ValueError as e:
        raise HTTPException(404 if "not found" in str(e) else 400, str(e))
    except FleetbaseError as e:
        raise _fleetbase_error(e)
    finally:
        client.close()
    return {"fleetbase_order_id": shipment.external_order_id,
            "fleetbase_status": shipment.external_status,
            "tracking": tracking_summary(db, shipment)}


@router.post("/purchase-orders/{po_id}/fleetbase-sync")
def sync_fleetbase_order(po_id: int, db: Session = Depends(get_db)):
    """Pull the delivery's current status and driver position from Fleetbase."""
    client = _client()
    try:
        result = sync_from_fleetbase(db, po_id, client)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except FleetbaseError as e:
        raise _fleetbase_error(e)
    finally:
        client.close()
    return result


@router.post("/integrations/fleetbase/webhook")
async def fleetbase_webhook(request: Request, db: Session = Depends(get_db)):
    """Receive Fleetbase webhooks. Only signed deliveries are accepted."""
    secret = get_settings().FLEETBASE_WEBHOOK_SECRET
    if not secret:
        # Refuse rather than accept unsigned data that moves POs and predictions
        raise HTTPException(503, "Webhook signing secret is not configured (FLEETBASE_WEBHOOK_SECRET).")
    raw = await request.body()
    if not fleetbase.verify_signature(raw, request.headers.get(fleetbase.SIGNATURE_HEADER), secret):
        raise HTTPException(401, "Invalid or expired webhook signature.")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Body is not valid JSON.")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Body must be a JSON object.")
    result = await run_in_threadpool(handle_webhook, db, payload)
    logger.info("fleetbase webhook %s %s -> %s", payload.get("event"), payload.get("id"), result.get("status"))
    return result
