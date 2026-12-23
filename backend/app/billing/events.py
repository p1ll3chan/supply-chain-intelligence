"""Apply verified payment-provider events to organizations' subscriptions and plans."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.billing import Plan, default_plan_code, get_plan
from app.billing.providers import plan_for_price
from app.models.tenancy import BillingEvent, Organization, Subscription
from app.services import audit
from app.tenancy import system_scope, tenant_scope

logger = logging.getLogger(__name__)

# Statuses in which the paid plan applies. past_due/pending: payment is being retried; the
# provider ends the subscription (and we downgrade) if it keeps failing.
PAID_STATUSES = {"active", "trialing", "past_due", "pending", "authenticated"}
ENDED_STATUSES = {"canceled", "cancelled", "unpaid", "incomplete_expired", "halted", "completed", "expired"}


@dataclass
class Update:
    provider: str
    event_id: str
    event_type: str
    occurred_at: Optional[datetime]
    organization_id: Optional[int] = None
    subscription_id: Optional[str] = None
    customer_id: Optional[str] = None
    status: Optional[str] = None
    plan: Optional[Plan] = None
    price_id: Optional[str] = None
    period_end: Optional[datetime] = None
    cancel_at_period_end: Optional[bool] = None


def _ts(value) -> Optional[datetime]:
    return datetime.fromtimestamp(int(value), tz=timezone.utc) if value else None


def _org_id(value) -> Optional[int]:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def parse_stripe(event: dict) -> Update:
    obj = (event.get("data") or {}).get("object") or {}
    u = Update("stripe", str(event.get("id")), str(event.get("type")), _ts(event.get("created")))
    meta = obj.get("metadata") or {}
    if u.event_type == "checkout.session.completed":
        u.organization_id = _org_id(meta.get("organization_id") or obj.get("client_reference_id"))
        u.subscription_id, u.customer_id = obj.get("subscription"), obj.get("customer")
    elif u.event_type.startswith("customer.subscription."):
        item = ((obj.get("items") or {}).get("data") or [{}])[0]
        u.organization_id = _org_id(meta.get("organization_id"))
        u.subscription_id, u.customer_id = obj.get("id"), obj.get("customer")
        u.status = "canceled" if u.event_type.endswith(".deleted") else obj.get("status")
        u.price_id = (item.get("price") or {}).get("id")
        u.plan = plan_for_price("stripe", u.price_id)
        # current_period_end moved onto subscription items in newer Stripe API versions
        u.period_end = _ts(obj.get("current_period_end") or item.get("current_period_end"))
        u.cancel_at_period_end = bool(obj.get("cancel_at_period_end"))
    return u


def parse_razorpay(event: dict, event_id: Optional[str]) -> Update:
    entity = (((event.get("payload") or {}).get("subscription") or {}).get("entity")) or {}
    u = Update("razorpay", str(event_id or ""), str(event.get("event")), _ts(event.get("created_at")))
    if u.event_type.startswith("subscription."):
        notes = entity.get("notes") or {}
        u.organization_id = _org_id(notes.get("organization_id") if isinstance(notes, dict) else None)
        u.subscription_id, u.customer_id = entity.get("id"), entity.get("customer_id")
        u.status, u.price_id = entity.get("status"), entity.get("plan_id")
        u.plan = plan_for_price("razorpay", u.price_id)
        u.period_end = _ts(entity.get("current_end"))
        u.cancel_at_period_end = bool(entity.get("has_scheduled_changes"))
    return u


def apply(db: Session, u: Update) -> str:
    """Record and apply one event. Returns processed | duplicate | ignored. Idempotent."""
    if not u.event_id:
        return "ignored"
    record = BillingEvent(provider=u.provider, event_id=u.event_id, event_type=u.event_type)
    try:
        with db.begin_nested():
            db.add(record)
    except IntegrityError:
        return "duplicate"

    with system_scope(db):
        org_id = u.organization_id
        if org_id is not None and db.get(Organization, org_id) is None:
            org_id = None                       # never trust an id we can't find
        if org_id is None and u.subscription_id:
            sub = db.query(Subscription).filter(Subscription.provider == u.provider,
                                                Subscription.provider_subscription_id == u.subscription_id).first()
            org_id = sub.organization_id if sub else None
    if org_id is None:
        record.status, record.detail = "ignored", "no matching organization"
        db.commit()
        return "ignored"
    record.organization_id = org_id
    if u.status is None and u.subscription_id is None:
        record.status, record.detail = "ignored", "event type not used"
        db.commit()
        return "ignored"

    with tenant_scope(db, org_id):
        sub = db.query(Subscription).first()
        if sub and sub.last_event_at and u.occurred_at and u.occurred_at < _aware(sub.last_event_at):
            record.status, record.detail = "ignored", "older than the state already applied"
            db.commit()
            return "ignored"
        org = db.get(Organization, org_id)
        if sub is None:
            sub = Subscription(plan=org.plan, status=u.status or "incomplete", provider=u.provider)
            db.add(sub)
        sub.provider = u.provider
        sub.provider_subscription_id = u.subscription_id or sub.provider_subscription_id
        sub.provider_customer_id = u.customer_id or sub.provider_customer_id
        if u.period_end:
            sub.current_period_end = u.period_end
        if u.cancel_at_period_end is not None:
            sub.cancel_at_period_end = u.cancel_at_period_end
        sub.last_event_at = u.occurred_at or sub.last_event_at

        detail = None
        if u.status:
            sub.status = u.status
            if u.status in ENDED_STATUSES:
                new_plan = default_plan_code()
            elif u.status in PAID_STATUSES and u.plan is not None:
                new_plan = u.plan.code
            else:
                new_plan = org.plan
                if u.status in PAID_STATUSES:
                    detail = f"unknown price id {u.price_id!r}: plan left unchanged"
            sub.plan = new_plan
            if new_plan != org.plan:
                audit.record(db, "billing.plan_changed", organization_id=org_id,
                             details={"from": org.plan, "to": new_plan, "provider": u.provider,
                                      "status": u.status, "event": u.event_id})
                logger.info("organization %s plan %s -> %s (%s %s)", org_id, org.plan, new_plan, u.provider, u.status)
                org.plan = new_plan
        record.status, record.detail = "processed", detail
        db.commit()
    return "processed"


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def set_plan_manually(db: Session, organization_id: int, plan_code: str, actor: str) -> None:
    """Platform staff: put an organization on a plan (contracts, invoices, trials)."""
    plan = get_plan(plan_code)
    if plan.code != plan_code:
        raise ValueError(f"Unknown plan {plan_code!r}")
    with tenant_scope(db, organization_id):
        org = db.get(Organization, organization_id)
        sub = db.query(Subscription).first() or Subscription(provider="manual", status="manual", plan=plan_code)
        db.add(sub)
        before = org.plan
        org.plan = sub.plan = plan_code
        if sub.provider == "manual":
            sub.status = "manual"
        audit.record(db, "billing.plan_changed", organization_id=organization_id,
                     details={"from": before, "to": plan_code, "provider": "manual", "by": actor})
        db.commit()
