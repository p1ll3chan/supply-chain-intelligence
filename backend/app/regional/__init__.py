"""Regional rules: tax, legal and registration wording that differ by country.

The core procurement logic is country-neutral. Anything specific to one country's law lives
in a module here and is chosen per organization (country, or tax jurisdiction such as
IN-KA). Today there are two rulebooks:

- generic (everyone by default): "taxes as applicable", HS codes, the buyer's chosen law
- india (country IN): GST/HSN estimates, GSTIN and Udyam details, MSMED Act payment limits,
  Indian law and arbitration wording, BIS standards, e-way bills

Adding a country = a new module subclassing `RegionalRules`, registered in `_RULEBOOKS`.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.regional.base import RegionalRules
from app.regional.india import IndiaRules

_RULEBOOKS = {"IN": IndiaRules()}
GENERIC = RegionalRules()


def rules_for(country: Optional[str], tax_jurisdiction: Optional[str] = None) -> RegionalRules:
    code = (tax_jurisdiction or "").split("-")[0].upper() or (country or "").upper()
    return _RULEBOOKS.get(code, GENERIC)


def rules_for_current_org(db: Session) -> RegionalRules:
    from app.models.tenancy import Organization
    from app.tenancy import get_tenant
    row = (db.query(Organization.country, Organization.tax_jurisdiction)
           .filter(Organization.id == get_tenant(db)).first())
    return rules_for(*row) if row else GENERIC
