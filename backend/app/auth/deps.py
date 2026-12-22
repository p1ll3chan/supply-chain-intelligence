"""
FastAPI dependencies that authenticate the caller and authorize them inside an organization.

- `current_session` / `current_user`: a valid session from the HttpOnly cookie (browsers) or an
  `Authorization: Bearer` header (API clients). Cookie-authenticated requests that change data
  must also send the CSRF token in `X-CSRF-Token` (double submit).
- `current_org`: the organization comes from the session's active organization and is checked
  against an active membership on every request. A client-supplied organization id is never
  trusted.
- `require(permission)`: 403 unless the member's role grants it.
"""
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth import sessions
from app.auth.permissions import has_permission
from app.auth.tokens import tokens_match
from app.core.config import get_settings
from app.database.session import get_db
from app.models.tenancy import Organization, OrganizationMembership, User, UserSession

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _unauthorized(detail: str = "Sign in to continue.") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def current_session(request: Request, db: Session = Depends(get_db)) -> UserSession:
    settings = get_settings()
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token, via_cookie = auth[7:].strip(), False
    else:
        token, via_cookie = request.cookies.get(settings.SESSION_COOKIE_NAME, ""), True
    session = sessions.lookup(db, token)
    if session is None:
        raise _unauthorized()
    if via_cookie and request.method in UNSAFE_METHODS:
        if not tokens_match(request.headers.get("x-csrf-token"), request.cookies.get(settings.CSRF_COOKIE_NAME)):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing or invalid CSRF token.")
    request.state.session = session
    return session


def current_user(session: UserSession = Depends(current_session), db: Session = Depends(get_db)) -> User:
    user = db.get(User, session.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise _unauthorized()
    return user


@dataclass
class OrgContext:
    user: User
    organization: Organization
    membership: OrganizationMembership
    session: UserSession

    @property
    def role(self) -> str:
        return self.membership.role

    def can(self, permission: str) -> bool:
        return has_permission(self.membership.role, permission)


def current_org(session: UserSession = Depends(current_session), user: User = Depends(current_user),
                db: Session = Depends(get_db)) -> OrgContext:
    if session.active_organization_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Choose or create an organization first.")
    membership = db.query(OrganizationMembership).filter(
        OrganizationMembership.user_id == user.id,
        OrganizationMembership.organization_id == session.active_organization_id,
        OrganizationMembership.status == "active",
    ).first()
    if membership is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not a member of this organization.")
    org = db.get(Organization, membership.organization_id)
    if org is None or org.status != "active":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This organization is suspended.")
    return OrgContext(user=user, organization=org, membership=membership, session=session)


def require(permission: str):
    def checker(ctx: OrgContext = Depends(current_org)) -> OrgContext:
        if not ctx.can(permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Your role ({ctx.role}) does not allow this.")
        return ctx
    checker.__name__ = f"require_{permission.replace('.', '_')}"
    return checker
