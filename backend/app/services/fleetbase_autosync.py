"""
Background polling of active Fleetbase deliveries.

Fleetbase only sends webhooks to public URLs, so a local or private deployment never hears
about dispatches, driver movement or completion on its own. This loop pulls every open
Fleetbase delivery every FLEETBASE_SYNC_SECONDS and applies it exactly like a webhook would.
Status changes are applied once (see fleetbase_sync._apply_current_state), and unmoved
driver positions are not stored again, so polling does not inflate events or pings.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.integrations import fleetbase
from app.services.fleetbase_sync import open_fleetbase_po_ids, sync_from_fleetbase
from app.tenancy import tenant_scope

logger = logging.getLogger(__name__)

# Read by GET /integrations/fleetbase/status; written only by the loop below
STATE: Dict[str, Any] = {"running": False, "interval_seconds": 0, "last_run_at": None,
                         "last_synced": 0, "last_error": None}


def sync_once() -> Dict[str, Any]:
    """Sync every open Fleetbase delivery once. Returns a small summary."""
    if not fleetbase.is_configured():
        return {"synced": 0, "errors": 0, "skipped": "not configured"}
    db = SessionLocal()
    client = fleetbase.get_client()
    synced, errors, last_error = 0, 0, None
    try:
        for org_id, po_id in open_fleetbase_po_ids(db):
            try:
                with tenant_scope(db, org_id):   # each job runs as the organization that owns it
                    sync_from_fleetbase(db, po_id, client)
                synced += 1
            except Exception as e:  # one bad order must not stop the others
                db.rollback()
                errors += 1
                last_error = f"PO {po_id}: {e}"
                logger.warning("fleetbase autosync failed for PO %s: %s", po_id, e)
    finally:
        client.close()
        db.close()
    return {"synced": synced, "errors": errors, "last_error": last_error}


async def run_forever(interval: int) -> None:
    STATE.update(running=True, interval_seconds=interval)
    try:
        while True:
            await asyncio.sleep(interval)
            try:
                result = await asyncio.to_thread(sync_once)
                STATE.update(last_run_at=datetime.now(timezone.utc).isoformat(),
                             last_synced=result.get("synced", 0), last_error=result.get("last_error"))
            except Exception as e:  # keep polling even if Fleetbase is briefly down
                STATE.update(last_run_at=datetime.now(timezone.utc).isoformat(), last_error=str(e))
                logger.warning("fleetbase autosync run failed: %s", e)
    finally:
        STATE["running"] = False


def start() -> Optional[asyncio.Task]:
    interval = get_settings().FLEETBASE_SYNC_SECONDS
    if interval <= 0:
        return None
    return asyncio.get_running_loop().create_task(run_forever(interval))
