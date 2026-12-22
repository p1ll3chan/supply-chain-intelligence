"""Append-only audit log of security and business events."""
from typing import Any, Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.auth.ratelimit import client_ip
from app.models.tenancy import AuditLog


def record(db: Session, action: str, *, organization_id: Optional[int] = None,
           actor_user_id: Optional[int] = None, entity_type: Optional[str] = None,
           entity_id: Any = None, details: Optional[dict] = None,
           request: Optional[Request] = None) -> None:
    """Add an audit entry to the session; it is committed with the caller's transaction."""
    db.add(AuditLog(
        organization_id=organization_id, actor_user_id=actor_user_id, action=action,
        entity_type=entity_type, entity_id=None if entity_id is None else str(entity_id),
        details=details, ip_address=client_ip(request) if request else None,
    ))
