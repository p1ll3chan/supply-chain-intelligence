"""Exchange rates recorded by each organization, and the snapshots POs take of them.

There is no built-in rate feed: rates are entered by the organization (or pushed by a feed
they connect through the API), each with the date it applies from. A purchase order copies
the rate it used when it is created, so later rate changes never rewrite history.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.core.money import normalize_currency, round_money
from app.models.tenancy import ExchangeRate, Organization
from app.tenancy import get_tenant

ONE = Decimal(1)


def org_currency(db: Session) -> str:
    """The current organization's reporting currency (ISO 4217)."""
    return db.query(Organization.default_currency).filter(Organization.id == get_tenant(db)).scalar()


def find_rate(db: Session, base: str, quote: str, on: date) -> Optional[Tuple[Decimal, date]]:
    """Rate for 1 `base` in `quote` that applied on `on`: the latest rate dated on or before it.
    Uses the inverse of a recorded quote->base rate if that is all there is. None if unknown."""
    base, quote = normalize_currency(base), normalize_currency(quote)
    if base == quote:
        return ONE, on

    def latest(b, q):
        return (db.query(ExchangeRate)
                .filter(ExchangeRate.base_currency == b, ExchangeRate.quote_currency == q,
                        ExchangeRate.effective_date <= on)
                .order_by(ExchangeRate.effective_date.desc()).first())

    direct, inverse = latest(base, quote), latest(quote, base)
    # the more recent of the two wins; direct wins a tie
    if direct and (not inverse or direct.effective_date >= inverse.effective_date):
        return Decimal(direct.rate), direct.effective_date
    if inverse:
        return (ONE / Decimal(inverse.rate)).quantize(Decimal("1e-10")), inverse.effective_date
    return None


def snapshot(db: Session, amount: Decimal, currency: str, on: date) -> dict:
    """Fields to copy onto a PO: the organization's currency, the rate used and the converted
    total. Empty rate and total when no rate is on file (shown as 'no rate' in the app)."""
    target = org_currency(db)
    found = find_rate(db, currency, target, on)
    if found is None:
        return {"org_currency": target, "fx_rate": None, "fx_rate_date": None, "total_value_org": None}
    rate, rate_date = found
    return {"org_currency": target, "fx_rate": rate, "fx_rate_date": rate_date,
            "total_value_org": round_money(amount * rate, target)}
