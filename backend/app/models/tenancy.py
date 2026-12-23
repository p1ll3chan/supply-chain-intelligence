"""
Identity and tenancy: users, organizations (the tenant boundary), memberships, invitations,
sessions, single-use auth tokens and the audit log.

Timestamps are stored in UTC. Secrets (session tokens, invitation and reset tokens) are never
stored; only their SHA-256 hashes are.
"""
from datetime import datetime, timezone

from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import declared_attr, relationship

from app.core.money import RateColumn
from app.database.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role:
    """Organization membership roles, highest first. Permissions live in app.auth.permissions."""
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    PROCUREMENT_MANAGER = "PROCUREMENT_MANAGER"
    PROCUREMENT_OFFICER = "PROCUREMENT_OFFICER"
    INVENTORY_MANAGER = "INVENTORY_MANAGER"
    LOGISTICS_MANAGER = "LOGISTICS_MANAGER"
    VIEWER = "VIEWER"
    ALL = (OWNER, ADMIN, PROCUREMENT_MANAGER, PROCUREMENT_OFFICER,
           INVENTORY_MANAGER, LOGISTICS_MANAGER, VIEWER)


class TenantOwned:
    """Mixin for every row that belongs to one organization.

    Required since migration 0003 (it was nullable only while 0002 assigned existing rows).
    """
    __tenant_owned__ = True

    @declared_attr
    def organization_id(cls):
        return Column(
            Integer,
            ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )


class Organization(Base):
    __tablename__ = "organizations"

    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    slug = Column(String(80), nullable=False, unique=True)            # URL-safe unique identifier
    country = Column(String(2), nullable=True)                        # ISO 3166-1 alpha-2
    default_currency = Column(String(3), nullable=False, default="USD")  # ISO 4217
    timezone = Column(String(64), nullable=False, default="UTC")      # IANA, e.g. Asia/Kolkata
    measurement_system = Column(String(10), nullable=False, default="metric")  # metric | imperial
    tax_jurisdiction = Column(String(40), nullable=True)              # e.g. IN-KA; selects regional tax module
    settings = Column(JSON, nullable=False, default=dict)
    plan = Column(String(40), nullable=False, default="starter")
    status = Column(String(20), nullable=False, default="active")     # active | suspended
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    memberships = relationship("OrganizationMembership", back_populates="organization")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String(320), nullable=False, unique=True)          # stored lower-cased
    password_hash = Column(String(255), nullable=True)                # null for OAuth-only accounts
    full_name = Column(String(200), nullable=True)
    email_verified_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    mfa_secret = Column(String(255), nullable=True)                   # encrypted TOTP secret, when enabled
    failed_login_count = Column(Integer, nullable=False, default=0)
    locked_until = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    memberships = relationship("OrganizationMembership", back_populates="user")


class OrganizationMembership(Base):
    __tablename__ = "organization_memberships"
    __table_args__ = (UniqueConstraint("user_id", "organization_id", name="uq_membership_user_org"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    role = Column(String(40), nullable=False, default=Role.VIEWER)
    status = Column(String(20), nullable=False, default="active")     # active | revoked
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="memberships")
    organization = relationship("Organization", back_populates="memberships")


class OrganizationInvitation(Base):
    __tablename__ = "organization_invitations"

    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    email = Column(String(320), nullable=False, index=True)
    role = Column(String(40), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    invited_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class UserSession(Base):
    """Server-side session. The cookie holds a random token; only its hash is stored."""
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    active_organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"),
                                    nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_seen_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(400), nullable=True)


class AuthToken(Base):
    """Single-use token for email verification or password reset (hash stored, not the token)."""
    __tablename__ = "auth_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose = Column(String(30), nullable=False)                      # verify_email | reset_password
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class AuditLog(Base):
    """Append-only record of security-relevant and business actions."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"),
                             nullable=True, index=True)               # null for account-level events
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action = Column(String(80), nullable=False, index=True)           # e.g. member.role_changed
    entity_type = Column(String(60), nullable=True)
    entity_id = Column(String(60), nullable=True)
    details = Column(JSON, nullable=True)
    ip_address = Column(String(45), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)


class BackgroundJob(Base):
    """A unit of work for the worker process (`python -m app.worker`).

    Created in the same transaction as the change that needs it, so a job exists exactly when
    that change was committed. organization_id is the tenant the job runs as (null for
    platform jobs); the worker runs each job inside tenant_scope(organization_id).
    Payloads hold ids, never secrets: account emails with tokens are sent directly.
    """
    __tablename__ = "background_jobs"

    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"),
                             nullable=True, index=True)
    kind = Column(String(80), nullable=False, index=True)
    payload = Column(JSON, nullable=False, default=dict)
    status = Column(String(16), nullable=False, default="queued", index=True)  # queued|running|done|failed|dead
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=5)
    run_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    locked_by = Column(String(120), nullable=True)
    locked_until = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    idempotency_key = Column(String(200), nullable=True, unique=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at = Column(DateTime(timezone=True), nullable=True)


class WorkerHeartbeat(Base):
    """Each worker process updates its row every poll; readiness checks look at it."""
    __tablename__ = "worker_heartbeats"

    worker_id = Column(String(120), primary_key=True)
    hostname = Column(String(200), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_seen_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    jobs_done = Column(Integer, nullable=False, default=0)


class StoredFile(TenantOwned, Base):
    """A file kept in object storage. The storage key always starts with the organization."""
    __tablename__ = "stored_files"

    id = Column(Integer, primary_key=True)
    key = Column(String(500), nullable=False, unique=True)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(120), nullable=False, default="application/octet-stream")
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    purpose = Column(String(40), nullable=False, index=True)      # e.g. bom_import
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class Notification(TenantOwned, Base):
    """An in-app notice for one member of an organization."""
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(60), nullable=False)                     # e.g. po.needs_approval
    title = Column(String(200), nullable=False)
    body = Column(Text, nullable=True)
    link = Column(String(300), nullable=True)                     # app hash route, e.g. #orders
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)


class ExchangeRate(TenantOwned, Base):
    """A conversion rate an organization recorded: 1 `base_currency` = `rate` `quote_currency`,
    valid from `effective_date`. Rates are entered by the organization (or a feed they set up);
    purchase orders copy the rate they used, so editing rates never rewrites history."""
    __tablename__ = "exchange_rates"
    __table_args__ = (UniqueConstraint("organization_id", "base_currency", "quote_currency", "effective_date",
                                       name="uq_exchange_rates_org_pair_date"),)

    id = Column(Integer, primary_key=True)
    base_currency = Column(String(3), nullable=False)
    quote_currency = Column(String(3), nullable=False)
    rate = Column(RateColumn, nullable=False)
    effective_date = Column(Date, nullable=False)
    source = Column(String(120), nullable=False, default="manual")
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class UsageCounter(TenantOwned, Base):
    """How much of a monthly allowance an organization used (billing/entitlements)."""
    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("organization_id", "metric", "period", name="uq_usage_counters_org_metric_period"),)

    id = Column(Integer, primary_key=True)
    metric = Column(String(60), nullable=False)          # e.g. ai_requests_per_month
    period = Column(String(7), nullable=False)           # YYYY-MM, UTC
    count = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class Subscription(TenantOwned, Base):
    """The organization's subscription as last reported by the payment provider. The provider is
    the source of truth; this row is updated only from verified webhooks or by platform staff."""
    __tablename__ = "subscriptions"
    __table_args__ = (UniqueConstraint("organization_id", name="uq_subscriptions_org"),)

    id = Column(Integer, primary_key=True)
    plan = Column(String(40), nullable=False)
    status = Column(String(30), nullable=False)          # trialing, active, past_due, canceled, manual...
    provider = Column(String(20), nullable=False)        # stripe, razorpay, manual
    provider_customer_id = Column(String(120), nullable=True)
    provider_subscription_id = Column(String(120), nullable=True, index=True)
    current_period_end = Column(DateTime(timezone=True), nullable=True)
    cancel_at_period_end = Column(Boolean, nullable=False, default=False)
    # When the provider created the last event applied here: older events arriving late are skipped
    last_event_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class AIUsageEvent(TenantOwned, Base):
    """One AI request: who, which feature and model, outcome, time and tokens (when reported).
    Prompts and answers are not stored here; they may contain supplier or business data."""
    __tablename__ = "ai_usage_events"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    feature = Column(String(40), nullable=False)        # agent | supplier_report
    provider = Column(String(40), nullable=True)
    model = Column(String(120), nullable=True)
    status = Column(String(20), nullable=False)         # ok | error | offline
    latency_ms = Column(Integer, nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)


class BillingEvent(Base):
    """Every payment-provider webhook received (platform table). The unique event id makes
    processing idempotent: providers retry, and a replayed event is recorded once."""
    __tablename__ = "billing_events"
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_billing_events_provider_event"),)

    id = Column(Integer, primary_key=True)
    provider = Column(String(20), nullable=False)
    event_id = Column(String(120), nullable=False)
    event_type = Column(String(80), nullable=False)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    status = Column(String(20), nullable=False, default="received")   # processed, ignored, failed
    detail = Column(Text, nullable=True)
    received_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
