"""
Accounts and sessions: register, verify email, sign in and out, password change and reset,
session management, organization switching and account deletion.

Responses never reveal whether an email address has an account (register, resend and forgot
password answer the same way either way).
"""
from datetime import timedelta
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.auth import passwords, ratelimit, sessions
from app.auth.deps import current_session, current_user
from app.auth.tokens import as_utc, hash_token, new_token, utcnow
from app.core.config import get_settings
from app.database.session import get_db
from app.models.tenancy import (
    AuthToken, Organization, OrganizationMembership, Role, User, UserSession,
)
from app.schemas.auth import (
    ActiveOrganizationIn, ChangePasswordIn, EmailIn, LoginIn, LoginOut, MeOut, MembershipOut,
    MessageOut, PasswordConfirmIn, ProfileUpdateIn, RegisterIn, ResetPasswordIn, SessionOut,
    TokenIn, UserOut,
)
from app.services import audit
from app.services.notifications.email import send_email

router = APIRouter(prefix="/auth", tags=["Authentication"])

VERIFY, RESET = "verify_email", "reset_password"
CHECK_EMAIL = "If the address can receive mail, a message is on its way. Check your inbox."


# --- helpers ---------------------------------------------------------------------------------

def _limit(request: Request) -> None:
    ratelimit.enforce(request, "auth", get_settings().AUTH_RATE_LIMIT_PER_MINUTE)


def _check_password(password: str, email: str) -> None:
    problems = passwords.password_problems(password, get_settings().PASSWORD_MIN_LENGTH, email)
    if problems:
        raise HTTPException(422, {"message": "Choose a stronger password.",
                                                                    "problems": problems})


def _issue_token(db: Session, user: User, purpose: str) -> str:
    settings = get_settings()
    ttl = (timedelta(hours=settings.VERIFY_TOKEN_TTL_HOURS) if purpose == VERIFY
           else timedelta(minutes=settings.RESET_TOKEN_TTL_MINUTES))
    # One live token per purpose: issuing a new one retires older ones.
    db.query(AuthToken).filter(AuthToken.user_id == user.id, AuthToken.purpose == purpose,
                               AuthToken.used_at.is_(None)).update({AuthToken.used_at: utcnow()})
    token = new_token()
    db.add(AuthToken(user_id=user.id, purpose=purpose, token_hash=hash_token(token),
                     expires_at=utcnow() + ttl))
    return token


def _consume_token(db: Session, token: str, purpose: str) -> User:
    row = db.query(AuthToken).filter(AuthToken.token_hash == hash_token(token),
                                     AuthToken.purpose == purpose).first()
    if row is None or row.used_at is not None or as_utc(row.expires_at) <= utcnow():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid or has expired.")
    user = db.get(User, row.user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid or has expired.")
    row.used_at = utcnow()
    return user


def _send_verification(db: Session, user: User) -> None:
    token = _issue_token(db, user, VERIFY)
    link = f"{get_settings().PUBLIC_APP_URL}/#verify-email?token={token}"
    send_email(user.email, "Confirm your email address",
               f"Confirm your email address to finish setting up your account:\n\n{link}\n\n"
               f"The link expires in {get_settings().VERIFY_TOKEN_TTL_HOURS} hours. "
               "If you did not sign up, ignore this email.")


def _active_user_by_email(db: Session, email: str) -> User | None:
    return db.query(User).filter(User.email == email, User.deleted_at.is_(None)).first()


def _memberships(db: Session, user: User) -> List[MembershipOut]:
    rows = (db.query(OrganizationMembership, Organization)
            .join(Organization, Organization.id == OrganizationMembership.organization_id)
            .filter(OrganizationMembership.user_id == user.id, OrganizationMembership.status == "active")
            .order_by(Organization.name).all())
    return [MembershipOut(organization_id=o.id, organization_name=o.name, organization_slug=o.slug,
                          role=m.role, organization_status=o.status) for m, o in rows]


def _user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, full_name=user.full_name,
                   email_verified=user.email_verified_at is not None, created_at=user.created_at)


def _me(db: Session, user: User, session: UserSession) -> MeOut:
    return MeOut(user=_user_out(user), memberships=_memberships(db, user),
                 active_organization_id=session.active_organization_id)


def sole_owner_of(db: Session, user_id: int) -> List[str]:
    """Names of organizations where this user is the only active owner."""
    names = []
    owned = db.query(OrganizationMembership).filter(
        OrganizationMembership.user_id == user_id, OrganizationMembership.role == Role.OWNER,
        OrganizationMembership.status == "active").all()
    for m in owned:
        others = db.query(OrganizationMembership).filter(
            OrganizationMembership.organization_id == m.organization_id,
            OrganizationMembership.role == Role.OWNER, OrganizationMembership.status == "active",
            OrganizationMembership.user_id != user_id).count()
        if others == 0:
            names.append(db.get(Organization, m.organization_id).name)
    return names


# --- registration and verification ------------------------------------------------------------

@router.post("/register", response_model=MessageOut, status_code=status.HTTP_202_ACCEPTED)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    _limit(request)
    _check_password(body.password, body.email)
    existing = _active_user_by_email(db, body.email)
    if existing is not None:
        # Same answer as a new sign-up; tell the real owner instead of the requester.
        send_email(existing.email, "Someone tried to sign up with your email",
                   "An account already exists for this address. If this was you, sign in or reset "
                   f"your password at {get_settings().PUBLIC_APP_URL}/#forgot-password.")
        return MessageOut(message=CHECK_EMAIL)
    user = User(email=body.email, password_hash=passwords.hash_password(body.password),
                full_name=(body.full_name or "").strip() or None)
    if not get_settings().REQUIRE_EMAIL_VERIFICATION:
        user.email_verified_at = utcnow()
    db.add(user)
    db.flush()
    audit.record(db, "user.registered", actor_user_id=user.id, entity_type="user", entity_id=user.id,
                 request=request)
    if user.email_verified_at is None:
        _send_verification(db, user)
    db.commit()
    return MessageOut(message=CHECK_EMAIL)


@router.post("/verify-email", response_model=MessageOut)
def verify_email(body: TokenIn, request: Request, db: Session = Depends(get_db)):
    _limit(request)
    user = _consume_token(db, body.token, VERIFY)
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
        audit.record(db, "user.email_verified", actor_user_id=user.id, entity_type="user",
                     entity_id=user.id, request=request)
    db.commit()
    return MessageOut(message="Email confirmed. You can sign in now.")


@router.post("/resend-verification", response_model=MessageOut, status_code=status.HTTP_202_ACCEPTED)
def resend_verification(body: EmailIn, request: Request, db: Session = Depends(get_db)):
    _limit(request)
    user = _active_user_by_email(db, body.email)
    if user is not None and user.email_verified_at is None:
        _send_verification(db, user)
        db.commit()
    return MessageOut(message=CHECK_EMAIL)


# --- sign in and out -------------------------------------------------------------------------

@router.post("/login", response_model=LoginOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    _limit(request)
    user = _active_user_by_email(db, body.email)
    wrong = HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or password is incorrect.")
    if user is not None and user.locked_until is not None and as_utc(user.locked_until) > utcnow():
        passwords.verify_password(body.password, None)    # same cost as a real attempt
        raise HTTPException(status.HTTP_423_LOCKED,
                            "Too many failed attempts. Try again later or reset your password.")
    if user is None or not passwords.verify_password(body.password, user.password_hash):
        if user is not None:
            user.failed_login_count = (user.failed_login_count or 0) + 1
            if user.failed_login_count >= settings.LOGIN_MAX_FAILURES:
                user.locked_until = utcnow() + timedelta(minutes=settings.LOGIN_LOCK_MINUTES)
                user.failed_login_count = 0
                audit.record(db, "user.locked", actor_user_id=user.id, entity_type="user",
                             entity_id=user.id, request=request)
            db.commit()
        raise wrong
    if not user.is_active:
        raise wrong
    if settings.REQUIRE_EMAIL_VERIFICATION and user.email_verified_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Confirm your email address first. "
                                                       "We can send the link again.")
    user.failed_login_count, user.locked_until = 0, None
    if passwords.needs_rehash(user.password_hash):
        user.password_hash = passwords.hash_password(body.password)
    memberships = _memberships(db, user)
    active = next((m.organization_id for m in memberships if m.organization_status == "active"), None)
    session, token = sessions.create_session(db, user, request, active_organization_id=active)
    audit.record(db, "user.login", actor_user_id=user.id, entity_type="session", entity_id=session.id,
                 request=request)
    db.commit()
    csrf = new_token()
    sessions.set_cookies(response, token, csrf)
    return LoginOut(user=_user_out(user), memberships=memberships, active_organization_id=active,
                    csrf_token=csrf)


@router.post("/logout", response_model=MessageOut)
def logout(response: Response, request: Request, session: UserSession = Depends(current_session),
           db: Session = Depends(get_db)):
    session.revoked_at = utcnow()
    audit.record(db, "user.logout", actor_user_id=session.user_id, entity_type="session",
                 entity_id=session.id, request=request)
    db.commit()
    sessions.clear_cookies(response)
    return MessageOut(message="Signed out.")


@router.post("/logout-all", response_model=MessageOut)
def logout_all(response: Response, request: Request, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    n = sessions.revoke_all(db, user.id)
    audit.record(db, "user.logout_all", actor_user_id=user.id, details={"sessions": n}, request=request)
    db.commit()
    sessions.clear_cookies(response)
    return MessageOut(message=f"Signed out of {n} session(s).")


# --- profile ---------------------------------------------------------------------------------

@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user), session: UserSession = Depends(current_session),
       db: Session = Depends(get_db)):
    return _me(db, user, session)


@router.patch("/me", response_model=MeOut)
def update_me(body: ProfileUpdateIn, user: User = Depends(current_user),
              session: UserSession = Depends(current_session), db: Session = Depends(get_db)):
    if body.full_name is not None:
        user.full_name = body.full_name.strip() or None
    db.commit()
    return _me(db, user, session)


@router.post("/active-organization", response_model=MeOut)
def switch_organization(body: ActiveOrganizationIn, request: Request, user: User = Depends(current_user),
                        session: UserSession = Depends(current_session), db: Session = Depends(get_db)):
    membership = db.query(OrganizationMembership).filter(
        OrganizationMembership.user_id == user.id,
        OrganizationMembership.organization_id == body.organization_id,
        OrganizationMembership.status == "active").first()
    org = db.get(Organization, body.organization_id) if membership else None
    if membership is None or org is None:
        # Same answer for "does not exist" and "not yours": no probing for organization ids.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found.")
    if org.status != "active":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This organization is suspended.")
    session.active_organization_id = org.id
    audit.record(db, "session.organization_switched", organization_id=org.id, actor_user_id=user.id,
                 request=request)
    db.commit()
    return _me(db, user, session)


# --- passwords -------------------------------------------------------------------------------

@router.post("/change-password", response_model=MessageOut)
def change_password(body: ChangePasswordIn, request: Request, user: User = Depends(current_user),
                    session: UserSession = Depends(current_session), db: Session = Depends(get_db)):
    _limit(request)
    if not passwords.verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your current password is incorrect.")
    _check_password(body.new_password, user.email)
    user.password_hash = passwords.hash_password(body.new_password)
    n = sessions.revoke_all(db, user.id, except_session_id=session.id)
    audit.record(db, "user.password_changed", actor_user_id=user.id, details={"other_sessions_revoked": n},
                 request=request)
    db.commit()
    return MessageOut(message="Password changed. Your other sessions were signed out.")


@router.post("/forgot-password", response_model=MessageOut, status_code=status.HTTP_202_ACCEPTED)
def forgot_password(body: EmailIn, request: Request, db: Session = Depends(get_db)):
    _limit(request)
    user = _active_user_by_email(db, body.email)
    if user is not None and user.is_active:
        token = _issue_token(db, user, RESET)
        link = f"{get_settings().PUBLIC_APP_URL}/#reset-password?token={token}"
        send_email(user.email, "Reset your password",
                   f"Reset your password with this link:\n\n{link}\n\nIt expires in "
                   f"{get_settings().RESET_TOKEN_TTL_MINUTES} minutes and works once. "
                   "If you did not ask for this, ignore this email; your password is unchanged.")
        audit.record(db, "user.password_reset_requested", actor_user_id=user.id, request=request)
        db.commit()
    return MessageOut(message=CHECK_EMAIL)


@router.post("/reset-password", response_model=MessageOut)
def reset_password(body: ResetPasswordIn, request: Request, db: Session = Depends(get_db)):
    _limit(request)
    user = _consume_token(db, body.token, RESET)
    _check_password(body.new_password, user.email)
    user.password_hash = passwords.hash_password(body.new_password)
    user.failed_login_count, user.locked_until = 0, None
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()     # the reset link proved they control the address
    n = sessions.revoke_all(db, user.id)
    audit.record(db, "user.password_reset", actor_user_id=user.id, details={"sessions_revoked": n},
                 request=request)
    db.commit()
    return MessageOut(message="Password reset. Sign in with your new password.")


# --- sessions --------------------------------------------------------------------------------

@router.get("/sessions", response_model=List[SessionOut])
def list_sessions(user: User = Depends(current_user), session: UserSession = Depends(current_session),
                  db: Session = Depends(get_db)):
    now = utcnow()
    rows = db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.revoked_at.is_(None)) \
        .order_by(UserSession.last_seen_at.desc()).all()
    return [SessionOut(id=s.id, created_at=s.created_at, last_seen_at=s.last_seen_at, expires_at=s.expires_at,
                       ip_address=s.ip_address, user_agent=s.user_agent, current=s.id == session.id)
            for s in rows if as_utc(s.expires_at) > now]


@router.delete("/sessions/{session_id}", response_model=MessageOut)
def revoke_session(session_id: int, request: Request, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    row = db.query(UserSession).filter(UserSession.id == session_id, UserSession.user_id == user.id,
                                       UserSession.revoked_at.is_(None)).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found.")
    row.revoked_at = utcnow()
    audit.record(db, "session.revoked", actor_user_id=user.id, entity_type="session", entity_id=row.id,
                 request=request)
    db.commit()
    return MessageOut(message="Session signed out.")


# --- account deletion ------------------------------------------------------------------------

@router.delete("/me", response_model=MessageOut)
def delete_account(body: PasswordConfirmIn, request: Request, response: Response,
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    _limit(request)
    if not passwords.verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your password is incorrect.")
    blocking = sole_owner_of(db, user.id)
    if blocking:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            {"message": "Make someone else an owner of these organizations first.",
                             "organizations": blocking})
    # Soft delete: personal data is removed, the row stays so audit history keeps its references.
    db.query(OrganizationMembership).filter(OrganizationMembership.user_id == user.id) \
        .update({OrganizationMembership.status: "revoked"})
    sessions.revoke_all(db, user.id)
    audit.record(db, "user.deleted", actor_user_id=user.id, entity_type="user", entity_id=user.id,
                 request=request)
    user.email = f"deleted-user-{user.id}@deleted.invalid"
    user.full_name, user.password_hash, user.mfa_secret = None, None, None
    user.is_active, user.deleted_at = False, utcnow()
    db.commit()
    sessions.clear_cookies(response)
    return MessageOut(message="Your account has been deleted.")
