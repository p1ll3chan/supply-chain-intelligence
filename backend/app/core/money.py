"""Money: exact decimal amounts in ISO 4217 currencies.

Rules (docs/SAAS_BILLING.md, "Money"):
- Amounts are `Decimal`, stored in NUMERIC columns (`MoneyColumn`), never float.
- Every amount travels with its currency. A purchase order keeps the currency it was
  quoted in for its whole life.
- Totals are rounded half-up to the currency's minor unit (2 for USD/INR/EUR, 0 for JPY,
  3 for KWD...) only at the end of a calculation.
- Converting to another currency uses a stored rate captured at the time (see
  app/services/fx.py), so historical figures never change when rates are updated.

Postgres stores NUMERIC exactly. SQLite (development only) keeps NUMERIC values as
floating point internally, so SQLite databases are not a source of financial truth.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any, Optional, Union

from pydantic import BeforeValidator, PlainSerializer
from sqlalchemy import Numeric

# Active ISO 4217 codes (2024 list, funds codes and precious metals excluded).
CURRENCIES = frozenset("""
AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP
BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP
GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR
KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK
MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR
SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS
UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWL
""".split())

# Minor units that differ from the usual 2 (ISO 4217 "E" column)
_MINOR_UNITS = {
    **{c: 0 for c in "BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX VND VUV XAF XOF XPF".split()},
    **{c: 3 for c in "BHD IQD JOD KWD LYD OMR TND".split()},
}

# Column type for amounts: 14 digits before the point, 4 after (unit prices can carry
# sub-cent precision; totals are rounded to the currency's minor unit before storing).
MoneyColumn = Numeric(18, 4, asdecimal=True)
RateColumn = Numeric(20, 10, asdecimal=True)


class CurrencyError(ValueError):
    pass


def normalize_currency(code: Optional[str]) -> str:
    """'inr ' -> 'INR'. Raises CurrencyError for anything that is not an active ISO 4217 code."""
    c = (code or "").strip().upper()
    if c not in CURRENCIES:
        raise CurrencyError(f"{code!r} is not an ISO 4217 currency code")
    return c


def minor_units(currency: str) -> int:
    return _MINOR_UNITS.get(currency.upper(), 2)


def to_decimal(value: Union[Decimal, int, float, str, None]) -> Optional[Decimal]:
    """Exact conversion. Floats go through their shortest repr, so 5.1 becomes Decimal('5.1')."""
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(repr(value)) if isinstance(value, float) else Decimal(str(value).strip())
    except InvalidOperation as e:
        raise ValueError(f"{value!r} is not a number") from e


def round_money(amount: Decimal, currency: str) -> Decimal:
    """Round half-up to the currency's minor unit (only at the end of a calculation)."""
    return amount.quantize(Decimal(1).scaleb(-minor_units(currency)), rounding=ROUND_HALF_UP)


def line_total(quantity: Union[Decimal, float, int], unit_price: Decimal, currency: str) -> Decimal:
    return round_money(to_decimal(quantity) * to_decimal(unit_price), currency)


def format_money(amount: Optional[Decimal], currency: str) -> str:
    """'INR 7,25,000.00'-style grouping is locale work for the web app; here: 'INR 725,000.00'."""
    if amount is None:
        return "-"
    places = minor_units(currency)
    return f"{currency} {round_money(to_decimal(amount), currency):,.{places}f}"


def _parse(v: Any) -> Any:
    if isinstance(v, bool):
        raise ValueError("not a number")
    return to_decimal(v) if isinstance(v, (int, float, str)) else v


# For API schemas: accepts numbers or numeric strings without float rounding, and returns a
# JSON number (the web app formats it with the currency). Arithmetic happens server-side
# in Decimal; JSON numbers are only for display.
Amount = Annotated[Decimal, BeforeValidator(_parse), PlainSerializer(float, return_type=float, when_used="json")]


def _currency(v: Any) -> str:
    return normalize_currency(v)


Currency = Annotated[str, BeforeValidator(_currency)]
