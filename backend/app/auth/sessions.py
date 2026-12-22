"""Server-side sessions: create, look up, refresh, revoke."""
from datetime import timedelta
from typing import Optional

from fastapi import Request, Response
from sqlalchemy.orm import Session

from app.auth.ratelimit import client_ip
from app.auth.tokens import as_utc, hash_token, new_token, utcnow
from app.core.config import get_settings
from app.models.tenancy import User, UserSession


def create_session(db: Session, user: User, request: Request,
                   active_organization_id: Optional[int] = None) -> tuple[UserSession, str]:
    """Returns the session row and the raw token (sent to the client once, never stored)."""
    settings = get_settings()
    token = new_token()
    now = utcnow()
    session = UserSession(
        user_id=user.id, token_hash=hash_token(token), active_organization_id=active_organization_id,
        created_at=now, last_seen_at=now, expires_at=now + timedelta(hours=settings.SESSION_TTL_HOURS),
        ip_address=client_ip(request), user_agent=(request.headers.get("user-agent") or "")[:400],
    )
    db.add(session)
    db.flush()
    return session, token


def lookup(db: Session, token: str) -> Optional[UserSession]:
    """The live session for this token, or None if unknown, revoked, expired or idle too long."""
    if not token:
        return None
    session = db.query(UserSession).filter(UserSession.token_hash == hash_token(token)).first()
    if session is None or session.revoked_at is not None:
        return None
    now = utcnow()
    idle = timedelta(hours=get_settings().SESSION_IDLE_HOURS)
    if as_utc(session.expires_at) <= now or as_utc(session.last_seen_at) + idle <= now:
        return None
    if now - as_utc(session.last_seen_at) > timedelta(minutes=5):   # avoid a write on every request
        session.last_seen_at = now
        db.commit()
    return session


def revoke_all(db: Session, user_id: int, except_session_id: Optional[int] = None) -> int:
    q = db.query(UserSession).filter(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    if except_session_id is not None:
        q = q.filter(UserSession.id != except_session_id)
    return q.update({UserSession.revoked_at: utcnow()}, synchronize_session=False)


def set_cookies(response: Response, token: str, csrf_token: str) -> None:
    settings = get_settings()
    max_age = settings.SESSION_TTL_HOURS * 3600
    response.set_cookie(settings.SESSION_COOKIE_NAME, token, max_age=max_age, httponly=True,
                        secure=settings.cookie_secure, samesite="lax", path="/")
    # Readable by the frontend (not HttpOnly) so it can echo it in X-CSRF-Token: double submit.
    response.set_cookie(settings.CSRF_COOKIE_NAME, csrf_token, max_age=max_age, httponly=False,
                        secure=settings.cookie_secure, samesite="lax", path="/")


def clear_cookies(response: Response) -> None:
    settings = get_settings()
    for name in (settings.SESSION_COOKIE_NAME, settings.CSRF_COOKIE_NAME):
        response.delete_cookie(name, path="/", secure=settings.cookie_secure, samesite="lax")
