"""Job handlers. Importing this module registers them (the worker and the API both do)."""
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.jobs import enqueue, job
from app.services.notifications.email import send_email


@job("email.send")
def send_email_job(db: Session, payload: Dict[str, Any]) -> None:
    """Notification emails (no secrets in the payload; account emails with tokens are sent directly)."""
    send_email(payload["to"], payload["subject"], payload["body"])


@job("fleetbase.sync_open")
def fleetbase_sync_open(db: Session, payload: Dict[str, Any]) -> None:
    """Platform job: find every open Fleetbase delivery and queue one sync per order, each in its organization."""
    from app.integrations import fleetbase
    from app.services.fleetbase_sync import open_fleetbase_po_ids
    if not fleetbase.is_configured():
        return
    for org_id, po_id in open_fleetbase_po_ids(db):
        enqueue(db, "fleetbase.sync_po", {"po_id": po_id}, organization_id=org_id, max_attempts=1)


@job("fleetbase.sync_po")
def fleetbase_sync_po(db: Session, payload: Dict[str, Any]) -> None:
    """Runs inside the PO's organization; applying the same Fleetbase state twice changes nothing."""
    from app.integrations import fleetbase
    from app.services.fleetbase_sync import sync_from_fleetbase
    client = fleetbase.get_client()
    try:
        sync_from_fleetbase(db, payload["po_id"], client)
    finally:
        client.close()
