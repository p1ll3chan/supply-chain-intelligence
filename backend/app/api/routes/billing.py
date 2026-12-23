"""Plan, usage and subscription (docs/SAAS_BILLING.md).

Members can see the plan and usage; owners and admins with `org.billing` change it. Card
details never pass through this application: checkout happens on the provider's page.
Webhooks are public URLs that authenticate the provider by signature.
"""
import json
import logging
from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import billing
from app.billing import events, providers
from app.core.config import get_settings
from app.database.session import get_db
from app.models.tenancy import Subscription

router = APIRouter(prefix="/billing", tags=["Billing"])
logger = logging.getLogger(__name__)


class PlanOut(BaseModel):
    code: str
    name: str
    description: str
    features: List[str]
    limits: Dict[str, Optional[int]]
    self_serve: bool
    available_online: bool


class SubscriptionOut(BaseModel):
    plan: str
    status: str
    provider: str
    current_period_end: Optional[datetime]
    cancel_at_period_end: bool
    can_manage_online: bool


class BillingOverview(BaseModel):
    plan: PlanOut
    usage: Dict[str, int]
    period: str
    subscription: Optional[SubscriptionOut]
    plans: List[PlanOut]
    payments_enabled: bool


def _plan_out(plan, provider) -> PlanOut:
    return PlanOut(code=plan.code, name=plan.name, description=plan.description, features=sorted(plan.features),
                   limits=plan.limits, self_serve=plan.self_serve,
                   available_online=bool(provider and plan.self_serve and providers.provider_price_id(plan, provider)))


@router.get("", response_model=BillingOverview)
def overview(db: Session = Depends(get_db)):
    provider = providers.configured_provider()
    sub = db.query(Subscription).first()
    return BillingOverview(
        plan=_plan_out(billing.current_plan(db), provider),
        usage=billing.counted_usage(db), period=billing.period(),
        subscription=SubscriptionOut(
            plan=sub.plan, status=sub.status, provider=sub.provider, current_period_end=sub.current_period_end,
            cancel_at_period_end=sub.cancel_at_period_end,
            can_manage_online=sub.provider == "stripe" and provider == "stripe" and bool(sub.provider_customer_id),
        ) if sub else None,
        plans=[_plan_out(p, provider) for p in billing.plans().values()],
        payments_enabled=provider is not None,
    )


@router.get("/ai-usage")
def ai_usage_summary(days: int = 30, db: Session = Depends(get_db)):
    """AI requests by feature and outcome over the last `days` days (tokens when the provider reports them)."""
    from app.services import ai_usage
    return ai_usage.summary(db, max(1, min(days, 366)))


class CheckoutIn(BaseModel):
    plan: str


class LinkOut(BaseModel):
    url: str


@router.post("/checkout", response_model=LinkOut)
def checkout(body: CheckoutIn, request: Request, db: Session = Depends(get_db)):
    plan = billing.plans().get(body.plan)
    if plan is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown plan.")
    ctx = request.state.org
    if plan.code == ctx.organization.plan:
        raise HTTPException(status.HTTP_409_CONFLICT, f"You're already on the {plan.name} plan.")
    sub = db.query(Subscription).first()
    try:
        link = providers.start_checkout(plan, ctx.organization.id, ctx.user.email,
                                        sub.provider_customer_id if sub and sub.provider == "stripe" else None)
    except providers.ProviderNotConfigured as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))
    except providers.ProviderError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e))
    from app.services import audit
    audit.record(db, "billing.checkout_started", organization_id=ctx.organization.id, actor_user_id=ctx.user.id,
                 details={"plan": plan.code, "provider": link.provider, "reference": link.reference}, request=request)
    db.commit()
    return LinkOut(url=link.url)


@router.post("/portal", response_model=LinkOut)
def portal(db: Session = Depends(get_db)):
    sub = db.query(Subscription).first()
    if sub is None or not sub.provider_customer_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no online subscription to manage.")
    try:
        return LinkOut(url=providers.billing_portal(sub.provider_customer_id))
    except providers.ProviderNotConfigured as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))
    except providers.ProviderError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e))


# --- webhooks (public; the signature is the authentication) ------------------------------------

async def _body(request: Request) -> bytes:
    raw = await request.body()
    if len(raw) > 512 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Too large.")
    return raw


@router.post("/webhooks/stripe")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    raw = await _body(request)
    try:
        providers.verify_stripe(raw, request.headers.get("Stripe-Signature"), get_settings().STRIPE_WEBHOOK_SECRET)
        event = json.loads(raw)
    except (providers.BadSignature, ValueError) as e:
        logger.warning("rejected Stripe webhook: %s", e)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid signature.")
    return {"result": events.apply(db, events.parse_stripe(event))}


@router.post("/webhooks/razorpay")
async def razorpay_webhook(request: Request, db: Session = Depends(get_db)):
    raw = await _body(request)
    try:
        providers.verify_razorpay(raw, request.headers.get("X-Razorpay-Signature"),
                                  get_settings().RAZORPAY_WEBHOOK_SECRET)
        event = json.loads(raw)
    except (providers.BadSignature, ValueError) as e:
        logger.warning("rejected Razorpay webhook: %s", e)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid signature.")
    return {"result": events.apply(db, events.parse_razorpay(event, request.headers.get("X-Razorpay-Event-Id")))}
