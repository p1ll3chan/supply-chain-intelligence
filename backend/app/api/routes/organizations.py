"""
Organizations (tenants), members, invitations and the audit log.

Everything under /organizations/current acts on the session's active organization, after the
caller's membership and role have been checked (app.auth.deps). An organization id from the
client is used only by /auth/active-organization, and only after checking membership.
"""
import re
import secrets
from datetime import timedelta
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth import ratelimit
from app.auth.deps import OrgContext, current_session, current_user, require
from app.auth.permissions import ROLE_PERMISSIONS, Perm, can_assign_role
from app.auth.tokens import as_utc, hash_token, new_token, utcnow
from app.core.config import get_settings
from app.database.session import get_db
from app.models.tenancy import (
    AuditLog, Organization, OrganizationInvitation, OrganizationMembership, Role, User, UserSession,
)
from app.schemas.auth import (
    AuditLogOut, CurrentOrganizationOut, InvitationIn, InvitationOut, InvitationPreviewOut, MemberOut, MessageOut,
    OrganizationCreateIn, OrganizationOut, OrganizationUpdateIn, RoleIn, TokenIn,
)
from app import billing
from app.services import audit
from app.tenancy import preferences
from app.tenancy.preferences import Preferences
from app.services.notifications.email import send_email

router = APIRouter(tags=["Organizations"])


def _slug(db: Session, name: str) -> str:
    base = (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "organization")[:70]
    slug = base
    while db.query(Organization.id).filter(Organization.slug == slug).first() is not None:
        slug = f"{base}-{secrets.token_hex(3)}"
    return slug


def _current_out(ctx: OrgContext) -> CurrentOrganizationOut:
    data = OrganizationOut.model_validate(ctx.organization).model_dump()
    return CurrentOrganizationOut(**data, role=ctx.role,
                                  permissions=sorted(ROLE_PERMISSIONS.get(ctx.role, ())))


def _active_owner_count(db: Session, org_id: int) -> int:
    return db.query(OrganizationMembership).filter(
        OrganizationMembership.organization_id == org_id, OrganizationMembership.role == Role.OWNER,
        OrganizationMembership.status == "active").count()


def _member_in_org(db: Session, ctx: OrgContext, membership_id: int) -> OrganizationMembership:
    m = db.query(OrganizationMembership).filter(
        OrganizationMembership.id == membership_id,
        OrganizationMembership.organization_id == ctx.organization.id,      # never another org's row
        OrganizationMembership.status == "active").first()
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found.")
    return m


# --- organizations ---------------------------------------------------------------------------

@router.post("/organizations", response_model=CurrentOrganizationOut, status_code=status.HTTP_201_CREATED)
def create_organization(body: OrganizationCreateIn, request: Request, user: User = Depends(current_user),
                        session: UserSession = Depends(current_session), db: Session = Depends(get_db)):
    if get_settings().REQUIRE_EMAIL_VERIFICATION and user.email_verified_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Confirm your email address first.")
    org = Organization(
        name=body.name.strip(), slug=_slug(db, body.name), country=body.country,
        default_currency=body.default_currency or "USD", timezone=body.timezone or "UTC",
        measurement_system=body.measurement_system or "metric", tax_jurisdiction=body.tax_jurisdiction,
        settings={}, plan=billing.default_plan_code(),
    )
    db.add(org)
    db.flush()
    membership = OrganizationMembership(user_id=user.id, organization_id=org.id, role=Role.OWNER)
    db.add(membership)
    session.active_organization_id = org.id
    audit.record(db, "organization.created", organization_id=org.id, actor_user_id=user.id,
                 entity_type="organization", entity_id=org.id, request=request)
    db.commit()
    return _current_out(OrgContext(user=user, organization=org, membership=membership, session=session))


@router.get("/organizations/current", response_model=CurrentOrganizationOut)
def get_current_organization(ctx: OrgContext = Depends(require(Perm.ORG_VIEW))):
    return _current_out(ctx)


@router.patch("/organizations/current", response_model=CurrentOrganizationOut)
def update_current_organization(body: OrganizationUpdateIn, request: Request,
                                ctx: OrgContext = Depends(require(Perm.ORG_MANAGE)),
                                db: Session = Depends(get_db)):
    changes = body.model_dump(exclude_none=True)
    for field, value in changes.items():
        setattr(ctx.organization, field, value.strip() if isinstance(value, str) else value)
    audit.record(db, "organization.updated", organization_id=ctx.organization.id, actor_user_id=ctx.user.id,
                 details={"fields": sorted(changes)}, request=request)
    db.commit()
    return _current_out(ctx)


# --- preferences -----------------------------------------------------------------------------

@router.get("/organizations/current/preferences", response_model=Preferences)
def get_preferences(ctx: OrgContext = Depends(require(Perm.ORG_VIEW))):
    """Scoring weights, risk thresholds, AI and procurement defaults (missing keys: defaults)."""
    return preferences.parse(ctx.organization.settings)


@router.get("/organizations/current/preferences/options")
def preference_options(ctx: OrgContext = Depends(require(Perm.ORG_VIEW))):
    """What the settings form can offer: scoring metrics and the AI models this platform allows."""
    s = get_settings()
    return {"scoring_metrics": list(preferences.SCORING_METRICS),
            "ai_models": sorted(preferences.allowed_models()),
            "default_models": {"report": s.OPENROUTER_REPORT_MODEL, "agent": s.OPENROUTER_AGENT_MODEL}}


@router.put("/organizations/current/preferences", response_model=Preferences)
def update_preferences(body: Preferences, request: Request,
                       ctx: OrgContext = Depends(require(Perm.ORG_MANAGE)), db: Session = Depends(get_db)):
    before = preferences.parse(ctx.organization.settings).model_dump()
    after = body.model_dump()
    # assign a new dict so the JSON column is marked as changed
    ctx.organization.settings = {**(ctx.organization.settings or {}), "preferences": after}
    changed = sorted(k for k in after if after[k] != before.get(k))
    audit.record(db, "organization.preferences_updated", organization_id=ctx.organization.id,
                 actor_user_id=ctx.user.id, details={"sections": changed}, request=request)
    db.commit()
    preferences.forget(db)
    return body


# --- members ---------------------------------------------------------------------------------

@router.get("/organizations/current/members", response_model=List[MemberOut])
def list_members(ctx: OrgContext = Depends(require(Perm.MEMBERS_VIEW)), db: Session = Depends(get_db)):
    rows = (db.query(OrganizationMembership, User).join(User, User.id == OrganizationMembership.user_id)
            .filter(OrganizationMembership.organization_id == ctx.organization.id,
                    OrganizationMembership.status == "active")
            .order_by(User.email).all())
    return [MemberOut(membership_id=m.id, user_id=u.id, email=u.email, full_name=u.full_name, role=m.role,
                      joined_at=m.created_at) for m, u in rows]


@router.patch("/organizations/current/members/{membership_id}", response_model=MemberOut)
def change_role(membership_id: int, body: RoleIn, request: Request,
                ctx: OrgContext = Depends(require(Perm.MEMBERS_MANAGE)), db: Session = Depends(get_db)):
    target = _member_in_org(db, ctx, membership_id)
    if not can_assign_role(ctx.role, target.role, body.role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner can grant or remove ownership.")
    if target.role == Role.OWNER and body.role != Role.OWNER and _active_owner_count(db, ctx.organization.id) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "An organization needs at least one owner. "
                                                      "Make someone else an owner first.")
    old = target.role
    target.role = body.role
    audit.record(db, "member.role_changed", organization_id=ctx.organization.id, actor_user_id=ctx.user.id,
                 entity_type="membership", entity_id=target.id, details={"from": old, "to": body.role},
                 request=request)
    db.commit()
    u = db.get(User, target.user_id)
    return MemberOut(membership_id=target.id, user_id=u.id, email=u.email, full_name=u.full_name,
                     role=target.role, joined_at=target.created_at)


@router.delete("/organizations/current/members/{membership_id}", response_model=MessageOut)
def remove_member(membership_id: int, request: Request,
                  ctx: OrgContext = Depends(require(Perm.ORG_VIEW)), db: Session = Depends(get_db)):
    """Members manage others with members.manage; anyone may remove themselves (leave)."""
    target = _member_in_org(db, ctx, membership_id)
    leaving = target.user_id == ctx.user.id
    if not leaving:
        if not ctx.can(Perm.MEMBERS_MANAGE):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Your role ({ctx.role}) does not allow this.")
        if target.role == Role.OWNER and ctx.role != Role.OWNER:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner can remove an owner.")
    if target.role == Role.OWNER and _active_owner_count(db, ctx.organization.id) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "An organization needs at least one owner. "
                                                      "Make someone else an owner first.")
    target.status = "revoked"
    # Sessions pointing at this organization lose it; the membership check would refuse them anyway.
    db.query(UserSession).filter(UserSession.user_id == target.user_id,
                                 UserSession.active_organization_id == ctx.organization.id) \
        .update({UserSession.active_organization_id: None})
    audit.record(db, "member.left" if leaving else "member.removed", organization_id=ctx.organization.id,
                 actor_user_id=ctx.user.id, entity_type="membership", entity_id=target.id, request=request)
    db.commit()
    return MessageOut(message="You left the organization." if leaving else "Member removed.")


# --- invitations -----------------------------------------------------------------------------

@router.post("/organizations/current/invitations", response_model=InvitationOut,
             status_code=status.HTTP_201_CREATED)
def invite(body: InvitationIn, request: Request, ctx: OrgContext = Depends(require(Perm.MEMBERS_MANAGE)),
           db: Session = Depends(get_db)):
    if not can_assign_role(ctx.role, None, body.role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner can invite another owner.")
    already = (db.query(OrganizationMembership).join(User, User.id == OrganizationMembership.user_id)
               .filter(User.email == body.email, OrganizationMembership.organization_id == ctx.organization.id,
                       OrganizationMembership.status == "active").first())
    if already is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This person is already a member.")
    # a re-invitation replaces the pending one below, so it doesn't need a second seat
    reinvite = (db.query(OrganizationInvitation)
                .filter(OrganizationInvitation.organization_id == ctx.organization.id,
                        OrganizationInvitation.email == body.email, OrganizationInvitation.accepted_at.is_(None),
                        OrganizationInvitation.revoked_at.is_(None), OrganizationInvitation.expires_at > utcnow())
                .first() is not None)
    billing.check_count(db, "members", billing.seats_used(db, ctx.organization.id), adding=0 if reinvite else 1)
    now = utcnow()
    db.query(OrganizationInvitation).filter(   # one pending invitation per address
        OrganizationInvitation.organization_id == ctx.organization.id, OrganizationInvitation.email == body.email,
        OrganizationInvitation.accepted_at.is_(None), OrganizationInvitation.revoked_at.is_(None),
    ).update({OrganizationInvitation.revoked_at: now})
    token = new_token()
    inv = OrganizationInvitation(
        organization_id=ctx.organization.id, email=body.email, role=body.role, token_hash=hash_token(token),
        invited_by_user_id=ctx.user.id, expires_at=now + timedelta(days=get_settings().INVITATION_TTL_DAYS))
    db.add(inv)
    db.flush()
    audit.record(db, "invitation.created", organization_id=ctx.organization.id, actor_user_id=ctx.user.id,
                 entity_type="invitation", entity_id=inv.id, details={"email": body.email, "role": body.role},
                 request=request)
    db.commit()
    link = f"{get_settings().PUBLIC_APP_URL}/#accept-invitation?token={token}"
    inviter = ctx.user.full_name or ctx.user.email
    send_email(body.email, f"You're invited to {ctx.organization.name}",
               f"{inviter} invited you to join {ctx.organization.name} as {body.role.replace('_', ' ').title()}.\n\n"
               f"Accept the invitation (sign up first with this email address if you have no account):\n\n"
               f"{link}\n\nThe invitation expires in {get_settings().INVITATION_TTL_DAYS} days.")
    return inv


@router.get("/organizations/current/invitations", response_model=List[InvitationOut])
def list_invitations(ctx: OrgContext = Depends(require(Perm.MEMBERS_MANAGE)), db: Session = Depends(get_db)):
    now = utcnow()
    rows = db.query(OrganizationInvitation).filter(
        OrganizationInvitation.organization_id == ctx.organization.id,
        OrganizationInvitation.accepted_at.is_(None), OrganizationInvitation.revoked_at.is_(None),
    ).order_by(OrganizationInvitation.created_at.desc()).all()
    return [r for r in rows if as_utc(r.expires_at) > now]


@router.delete("/organizations/current/invitations/{invitation_id}", response_model=MessageOut)
def revoke_invitation(invitation_id: int, request: Request,
                      ctx: OrgContext = Depends(require(Perm.MEMBERS_MANAGE)), db: Session = Depends(get_db)):
    inv = db.query(OrganizationInvitation).filter(
        OrganizationInvitation.id == invitation_id, OrganizationInvitation.organization_id == ctx.organization.id,
        OrganizationInvitation.accepted_at.is_(None), OrganizationInvitation.revoked_at.is_(None)).first()
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found.")
    inv.revoked_at = utcnow()
    audit.record(db, "invitation.revoked", organization_id=ctx.organization.id, actor_user_id=ctx.user.id,
                 entity_type="invitation", entity_id=inv.id, request=request)
    db.commit()
    return MessageOut(message="Invitation revoked.")


def _open_invitation(db: Session, token: str) -> OrganizationInvitation:
    inv = db.query(OrganizationInvitation).filter(OrganizationInvitation.token_hash == hash_token(token)).first()
    if (inv is None or inv.accepted_at is not None or inv.revoked_at is not None
            or as_utc(inv.expires_at) <= utcnow()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This invitation is invalid or has expired.")
    return inv


@router.post("/invitations/preview", response_model=InvitationPreviewOut)
def preview_invitation(body: TokenIn, request: Request, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    """What an invitation is for, so the invitee knows what they are accepting. Needs the secret
    token from the email and a signed-in account; changes nothing."""
    ratelimit.enforce(request, "auth", get_settings().AUTH_RATE_LIMIT_PER_MINUTE)
    inv = _open_invitation(db, body.token)
    org = db.get(Organization, inv.organization_id)
    if org is None or org.status != "active":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This invitation is invalid or has expired.")
    return InvitationPreviewOut(organization_name=org.name, role=inv.role, email=inv.email,
                                for_you=inv.email == user.email, expires_at=inv.expires_at)


@router.post("/invitations/accept", response_model=CurrentOrganizationOut)
def accept_invitation(body: TokenIn, request: Request, user: User = Depends(current_user),
                      session: UserSession = Depends(current_session), db: Session = Depends(get_db)):
    inv = _open_invitation(db, body.token)
    if inv.email != user.email:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This invitation was sent to a different email address.")
    if user.email_verified_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Confirm your email address first.")
    org = db.get(Organization, inv.organization_id)
    if org is None or org.status != "active":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This organization is suspended.")
    membership = db.query(OrganizationMembership).filter(
        OrganizationMembership.user_id == user.id, OrganizationMembership.organization_id == org.id).first()
    if membership is None:
        membership = OrganizationMembership(user_id=user.id, organization_id=org.id, role=inv.role)
        db.add(membership)
    else:
        membership.role, membership.status = inv.role, "active"
    inv.accepted_at = utcnow()
    session.active_organization_id = org.id
    db.flush()
    from app.services.notifications.inbox import notify
    from app.tenancy import tenant_scope
    with tenant_scope(db, org.id):
        notify(db, "member.joined", f"{user.full_name or user.email} joined {org.name}",
               permissions=[Perm.MEMBERS_MANAGE], body=f"Role: {inv.role.replace('_', ' ').title()}.",
               link="#team", exclude_user_ids=[user.id])
    audit.record(db, "invitation.accepted", organization_id=org.id, actor_user_id=user.id,
                 entity_type="membership", entity_id=membership.id, details={"role": inv.role}, request=request)
    db.commit()
    return _current_out(OrgContext(user=user, organization=org, membership=membership, session=session))


# --- audit log -------------------------------------------------------------------------------

@router.get("/organizations/current/audit-log", response_model=List[AuditLogOut])
def audit_log(limit: int = 100, before_id: int | None = None,
              ctx: OrgContext = Depends(require(Perm.AUDIT_VIEW)), db: Session = Depends(get_db)):
    q = db.query(AuditLog).filter(AuditLog.organization_id == ctx.organization.id)
    if before_id is not None:
        q = q.filter(AuditLog.id < before_id)
    return q.order_by(AuditLog.id.desc()).limit(max(1, min(limit, 500))).all()
