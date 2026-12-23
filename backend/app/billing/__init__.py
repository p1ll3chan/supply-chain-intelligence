"""Plans, entitlements and usage limits (docs/SAAS_BILLING.md).

- Plans come from a JSON file (app/billing/plans.json, or PLANS_FILE): features and limits,
  no prices. Prices live in the payment provider.
- An organization's plan is `organizations.plan`, changed only by verified provider webhooks
  or platform staff (scripts/set_plan.py).
- `require_feature` and the limit checks raise `PlanLimitReached`, which the API turns into
  402 Payment Required with a message saying what to do.
- Monthly allowances are counted in `usage_counters` with a single conditional UPDATE, so
  concurrent requests can't both slip past a limit.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Dict, FrozenSet, Optional

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.tenancy import get_tenant

DEFAULT_PLANS_FILE = Path(__file__).with_name("plans.json")


@dataclass(frozen=True)
class Plan:
    code: str
    name: str
    description: str
    features: FrozenSet[str]
    limits: Dict[str, Optional[int]]
    providers: Dict[str, dict] = field(default_factory=dict)
    self_serve: bool = True

    def limit(self, key: str) -> Optional[int]:
        """None means unlimited; an unknown key is unlimited too (new limits roll out explicitly)."""
        return self.limits.get(key)


class PlanLimitReached(Exception):
    """Raised when the organization's plan does not include something or its allowance is used."""

    def __init__(self, message: str, *, code: str, plan: str, key: str, limit: Optional[int] = None):
        super().__init__(message)
        self.message, self.code, self.plan, self.key, self.limit = message, code, plan, key, limit

    def to_dict(self) -> dict:
        return {"detail": self.message, "code": self.code, "plan": self.plan, "key": self.key, "limit": self.limit}


@lru_cache
def _catalog() -> tuple:
    path = Path(get_settings().PLANS_FILE or DEFAULT_PLANS_FILE)
    raw = json.loads(path.read_text())
    plans = {p["code"]: Plan(code=p["code"], name=p["name"], description=p.get("description", ""),
                             features=frozenset(p.get("features", [])), limits=dict(p.get("limits", {})),
                             providers=p.get("providers", {}), self_serve=p.get("self_serve", True))
             for p in raw["plans"]}
    if raw["default_plan"] not in plans:
        raise ValueError(f"default_plan {raw['default_plan']!r} is not defined in {path}")
    return plans, raw["default_plan"]


def plans() -> Dict[str, Plan]:
    return _catalog()[0]


def default_plan_code() -> str:
    return _catalog()[1]


def get_plan(code: Optional[str]) -> Plan:
    """The plan with this code; an unknown code (e.g. removed from the file) gets the default."""
    catalog, default = _catalog()
    return catalog.get(code or "", catalog[default])


def current_plan(db: Session) -> Plan:
    from app.models.tenancy import Organization
    code = db.query(Organization.plan).filter(Organization.id == get_tenant(db)).scalar()
    return get_plan(code)


FEATURE_NAMES = {
    "ai_supplier_intelligence": "AI supplier intelligence and the procurement agent",
    "delivery_predictions": "delivery predictions",
    "roq_automation": "reorder-quantity automation",
    "dedicated_integrations": "dedicated integrations",
    "advanced_analytics": "advanced analytics",
}
LIMIT_NAMES = {
    "members": "team members",
    "suppliers": "suppliers",
    "bom_imports_per_month": "BOM imports this month",
    "predictions_per_month": "delivery predictions this month",
    "ai_requests_per_month": "AI requests this month",
}


def _upgrade_hint(plan: Plan) -> str:
    return "The organization's owner can change the plan under Settings → Plan and usage."


def require_feature(db: Session, feature: str) -> None:
    plan = current_plan(db)
    if feature not in plan.features:
        raise PlanLimitReached(
            f"{FEATURE_NAMES.get(feature, feature).capitalize()} is not included in the {plan.name} plan. "
            + _upgrade_hint(plan), code="feature_not_in_plan", plan=plan.code, key=feature)


def check_count(db: Session, key: str, current: int, adding: int = 1) -> None:
    """For limits on how many things exist (members, suppliers): refuse if this would exceed it."""
    plan = current_plan(db)
    limit = plan.limit(key)
    if limit is not None and current + adding > limit:
        raise PlanLimitReached(
            f"The {plan.name} plan allows {limit} {LIMIT_NAMES.get(key, key)}; you have {current}. "
            + _upgrade_hint(plan), code="plan_limit", plan=plan.code, key=key, limit=limit)


def seats_used(db: Session, organization_id: int) -> int:
    """Active members plus open invitations (an invitation holds a seat until it is used or revoked)."""
    from app.auth.tokens import utcnow
    from app.models.tenancy import OrganizationInvitation, OrganizationMembership
    members = (db.query(OrganizationMembership)
               .filter(OrganizationMembership.organization_id == organization_id,
                       OrganizationMembership.status == "active").count())
    pending = (db.query(OrganizationInvitation)
               .filter(OrganizationInvitation.organization_id == organization_id,
                       OrganizationInvitation.accepted_at.is_(None), OrganizationInvitation.revoked_at.is_(None),
                       OrganizationInvitation.expires_at > utcnow()).count())
    return members + pending


def period(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def consume(db: Session, key: str, amount: int = 1) -> None:
    """Use `amount` of a monthly allowance, or raise PlanLimitReached without using any.

    One conditional UPDATE does check-and-increment atomically, so two requests racing for the
    last unit can't both get it. The row for the month is created on first use. The caller's
    transaction carries the increment: if the request fails and rolls back, nothing is used.
    """
    org, plan = get_tenant(db), current_plan(db)
    limit = plan.limit(key)
    month = period()
    params = {"org": org, "metric": key, "period": month, "n": amount, "limit": limit}
    cap = "" if limit is None else " AND count + :n <= :limit"
    for _ in range(2):
        done = db.execute(text("UPDATE usage_counters SET count = count + :n, updated_at = CURRENT_TIMESTAMP "
                               "WHERE organization_id = :org AND metric = :metric AND period = :period" + cap),
                          params).rowcount
        if done:
            return
        exists = db.execute(text("SELECT count FROM usage_counters WHERE organization_id = :org "
                                 "AND metric = :metric AND period = :period"), params).first()
        if exists is not None:
            break                                    # the row is there: the cap refused it
        if limit is not None and amount > limit:
            break
        try:
            with db.begin_nested():
                db.execute(text("INSERT INTO usage_counters (organization_id, metric, period, count, updated_at) "
                                "VALUES (:org, :metric, :period, :n, CURRENT_TIMESTAMP)"), params)
            return
        except IntegrityError:
            continue                                 # someone else created it first; try the UPDATE again
    used = usage(db, key)
    raise PlanLimitReached(
        f"You've used {used} of {limit} {LIMIT_NAMES.get(key, key)} on the {plan.name} plan. "
        "The allowance resets on the 1st. " + _upgrade_hint(plan),
        code="plan_limit", plan=plan.code, key=key, limit=limit)


def usage(db: Session, key: str, month: Optional[str] = None) -> int:
    row = db.execute(text("SELECT count FROM usage_counters WHERE organization_id = :org AND metric = :m "
                          "AND period = :p"), {"org": get_tenant(db), "m": key, "p": month or period()}).first()
    return row[0] if row else 0


def counted_usage(db: Session) -> Dict[str, int]:
    """Current counts for every limit, for the plan page."""
    from app.models.supplier import Supplier
    org = get_tenant(db)
    out = {"members": seats_used(db, org), "suppliers": db.query(Supplier).count()}
    for key in ("bom_imports_per_month", "predictions_per_month", "ai_requests_per_month"):
        out[key] = usage(db, key)
    return out
