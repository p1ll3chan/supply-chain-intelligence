"""The signed-in member's notifications in the active organization."""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy.orm import Session

from app.auth.tokens import as_utc, utcnow
from app.database.session import get_db
from app.models.tenancy import Notification

router = APIRouter(prefix="/notifications", tags=["Notifications"])


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kind: str
    title: str
    body: Optional[str]
    link: Optional[str]
    read_at: Optional[datetime]
    created_at: datetime

    @field_validator("read_at", "created_at")
    @classmethod
    def _utc(cls, v: Optional[datetime]) -> Optional[datetime]:
        # SQLite hands back naive UTC; say so, or browsers read it as local time
        return as_utc(v) if v is not None else None


class NotificationList(BaseModel):
    unread: int
    items: List[NotificationOut]


def _mine(db: Session, request: Request):
    return db.query(Notification).filter(Notification.user_id == request.state.org.user.id)


@router.get("", response_model=NotificationList)
def list_notifications(request: Request, db: Session = Depends(get_db)):
    q = _mine(db, request)
    return NotificationList(unread=q.filter(Notification.read_at.is_(None)).count(),
                            items=q.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(50).all())


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, request: Request, db: Session = Depends(get_db)):
    n = _mine(db, request).filter(Notification.id == notification_id).first()
    if n is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found.")
    if n.read_at is None:
        n.read_at = utcnow()
        db.commit()
    return n


@router.post("/read-all")
def mark_all_read(request: Request, db: Session = Depends(get_db)) -> dict:
    count = _mine(db, request).filter(Notification.read_at.is_(None)).update(
        {Notification.read_at: utcnow()}, synchronize_session=False)
    db.commit()
    return {"marked_read": count}
