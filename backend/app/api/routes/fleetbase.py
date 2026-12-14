"""Fleetbase integration: send POs for delivery, receive delivery webhooks, manual sync."""
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.database.session import get_db
from app.integrations import fleetbase
from app.integrations.fleetbase import FleetbaseError
from app.services.fleetbase_sync import handle_webhook, send_to_fleetbase, sync_from_fleetbase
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
        "webhook_signing": bool(s.FLEETBASE_WEBHOOK_SECRET),
    }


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
