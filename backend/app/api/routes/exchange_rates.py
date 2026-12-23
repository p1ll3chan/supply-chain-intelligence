"""Exchange rates an organization records (docs/SAAS_BILLING.md, "Money").

Rates are entered here by the organization, or pushed by a feed it connects; the platform
does not fetch rates itself. Purchase orders copy the rate they used when they are created,
so changing or deleting a rate never alters an existing PO.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.tokens import UTCDateTime
from app.core.money import Amount, Currency
from app.database.session import get_db
from app.models.tenancy import ExchangeRate
from app.services.audit import record as audit
from app.services.fx import find_rate, org_currency

router = APIRouter(prefix="/exchange-rates", tags=["Exchange rates"])


class RateIn(BaseModel):
    base_currency: Currency
    quote_currency: Currency
    rate: Amount = Field(..., gt=0, description="1 base_currency = rate quote_currency")
    effective_date: date
    source: str = Field(default="manual", max_length=120)

    @model_validator(mode="after")
    def _different(self):
        if self.base_currency == self.quote_currency:
            raise ValueError("Base and quote currency must differ.")
        if self.rate.as_tuple().exponent < -10:
            raise ValueError("Use at most 10 decimal places.")
        return self


class RateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    base_currency: str
    quote_currency: str
    rate: Decimal
    effective_date: date
    source: str
    created_at: UTCDateTime


class Conversion(BaseModel):
    base_currency: str
    quote_currency: str
    on: date
    rate: Optional[Decimal]
    rate_date: Optional[date]


@router.get("", response_model=List[RateOut])
def list_rates(currency: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(ExchangeRate)
    if currency:
        c = currency.upper()
        q = q.filter((ExchangeRate.base_currency == c) | (ExchangeRate.quote_currency == c))
    return q.order_by(ExchangeRate.effective_date.desc(), ExchangeRate.id.desc()).limit(500).all()


@router.get("/convert", response_model=Conversion)
def convert(base: str, quote: Optional[str] = None, on: Optional[date] = None, db: Session = Depends(get_db)):
    """The rate that applies on a date (default today) into `quote` (default: the organization's currency)."""
    from app.core.money import CurrencyError, normalize_currency
    try:
        b = normalize_currency(base)
        q = normalize_currency(quote or org_currency(db))
    except CurrencyError as e:
        raise HTTPException(status_code=422, detail=str(e))
    day = on or date.today()
    found = find_rate(db, b, q, day)
    return Conversion(base_currency=b, quote_currency=q, on=day,
                      rate=found[0] if found else None, rate_date=found[1] if found else None)


@router.post("", response_model=RateOut, status_code=status.HTTP_201_CREATED)
def add_rate(body: RateIn, request: Request, db: Session = Depends(get_db)):
    ctx = request.state.org
    row = ExchangeRate(base_currency=body.base_currency, quote_currency=body.quote_currency, rate=body.rate,
                       effective_date=body.effective_date, source=body.source, created_by_user_id=ctx.user.id)
    try:
        with db.begin_nested():          # a duplicate undoes only this insert
            db.add(row)
    except IntegrityError:
        raise HTTPException(status_code=409, detail="A rate for this pair and date already exists; delete it first.")
    audit(db, "exchange_rate.added", actor_user_id=ctx.user.id, organization_id=ctx.organization.id,
          entity_type="exchange_rate", entity_id=row.id, request=request,
          details={"pair": f"{body.base_currency}/{body.quote_currency}", "rate": str(body.rate),
                   "effective_date": body.effective_date.isoformat()})
    db.commit()
    db.refresh(row)
    return row


@router.delete("/{rate_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rate(rate_id: int, request: Request, db: Session = Depends(get_db)):
    row = db.get(ExchangeRate, rate_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Rate not found.")
    ctx = request.state.org
    audit(db, "exchange_rate.deleted", actor_user_id=ctx.user.id, organization_id=ctx.organization.id,
          entity_type="exchange_rate", entity_id=row.id, request=request,
          details={"pair": f"{row.base_currency}/{row.quote_currency}", "rate": str(row.rate),
                   "effective_date": row.effective_date.isoformat()})
    db.delete(row)
    db.commit()
