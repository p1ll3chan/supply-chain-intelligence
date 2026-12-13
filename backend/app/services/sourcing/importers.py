"""
Import supplier records from the files each Indian source gives you.

None of IndiaMART, TradeIndia or GeM offer a public buyer-side search API, and their
terms of use forbid scraping. Supported, legal inputs are:
  * exports or saved lists you download from your own account (CSV / XLSX)
  * open data from data.gov.in (Udyam / MSME registrations), see providers.py
  * your own vendor master

Each source names its columns differently; COLUMN_ALIASES maps them all to one schema.
Unknown columns are ignored. Rows without a company name are reported as errors.
"""
from io import BytesIO
from typing import Any, Dict, List, Tuple

import pandas as pd

from app.services.sourcing.normalize import clean_gstin, clean_udyam, state_from_gstin

SUPPORTED_SOURCES = {"indiamart", "tradeindia", "gem", "udyam", "manual"}

# canonical field -> accepted column headers (compared case-insensitively, spaces/underscores ignored)
COLUMN_ALIASES: Dict[str, List[str]] = {
    "supplier_name": ["supplier_name", "company_name", "company", "seller_name", "seller", "enterprise_name",
                      "name_of_enterprise", "name_of_unit", "vendor_name", "business_name", "firm_name"],
    "contact_email": ["contact_email", "email", "email_id", "seller_email"],
    "contact_phone": ["contact_phone", "phone", "mobile", "mobile_no", "contact_number", "phone_number"],
    "website": ["website", "url", "company_url", "profile_url", "seller_url"],
    "address": ["address", "full_address", "office_address", "address_of_enterprise"],
    "city": ["city", "town", "seller_city"],
    "district": ["district", "district_name"],
    "state": ["state", "state_name", "seller_state"],
    "pincode": ["pincode", "pin", "pin_code", "postal_code"],
    "gstin": ["gstin", "gst", "gst_no", "gst_number", "gstin_no"],
    "udyam_number": ["udyam_number", "udyam_registration_number", "udyam_no", "urn", "registration_number"],
    "enterprise_type": ["enterprise_type", "msme_category", "category_of_enterprise", "enterprise_category"],
    "business_type": ["business_type", "nature_of_business", "seller_type", "major_activity", "type_of_business"],
    "industries": ["industries", "industry", "sector", "nic_description", "nic_2_digit_description"],
    "certifications": ["certifications", "certificates", "certification"],
    "year_established": ["year_established", "established", "year_of_establishment", "date_of_incorporation"],
    "latitude": ["latitude", "lat"],
    "longitude": ["longitude", "lng", "lon", "long"],
    # listing fields
    "product_name": ["product_name", "product", "item", "item_name", "product_title", "catalogue_name"],
    "category": ["category", "product_category", "sub_category"],
    "hsn_code": ["hsn_code", "hsn"],
    "price": ["price", "listed_price", "unit_price", "price_inr", "offer_price"],
    "price_unit": ["price_unit", "unit", "per_unit", "uom"],
    "moq": ["moq", "minimum_order_quantity", "min_order_qty", "minimum_order"],
    "moq_unit": ["moq_unit", "min_order_unit"],
    "source_url": ["source_url", "product_url", "listing_url"],
    "source_ref": ["source_ref", "seller_id", "company_id", "vendor_code"],
}

LISTING_FIELDS = {"product_name", "category", "hsn_code", "price", "price_unit", "moq", "moq_unit", "source_url"}


def _key(col: str) -> str:
    return "".join(ch for ch in str(col).lower() if ch.isalnum())


def _build_column_map(columns) -> Dict[str, str]:
    """Map each canonical field to the first matching column in the file."""
    by_key = {_key(c): c for c in columns}
    mapping = {}
    for field, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if _key(alias) in by_key:
                mapping[field] = by_key[_key(alias)]
                break
    return mapping


def _value(row, col):
    if col is None:
        return None
    v = row.get(col)
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def _number(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    digits = "".join(ch for ch in str(v) if ch.isdigit() or ch == ".")
    try:
        return float(digits) if digits else None
    except ValueError:
        return None


def _list(v) -> List[str] | None:
    if v is None:
        return None
    parts = [p.strip() for p in str(v).replace(";", ",").replace("|", ",").split(",")]
    return [p for p in parts if p] or None


def read_table(content: bytes, filename: str) -> pd.DataFrame:
    name = filename.lower()
    if name.endswith(".csv"):
        return pd.read_csv(BytesIO(content), dtype=str)
    if name.endswith((".xlsx", ".xls")):
        return pd.read_excel(BytesIO(content), dtype=str)
    raise ValueError("Unsupported file type. Upload .csv, .xlsx or .xls")


def parse_supplier_records(df: pd.DataFrame, source: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Convert a source table into canonical supplier records.

    Returns (records, errors). Each record: {"supplier": {...}, "listing": {...} | None}
    """
    if source not in SUPPORTED_SOURCES:
        raise ValueError(f"Unknown source '{source}'. Use one of: {', '.join(sorted(SUPPORTED_SOURCES))}")

    colmap = _build_column_map(df.columns)
    if "supplier_name" not in colmap:
        return [], [{"row": 0, "error": "No company/supplier name column found."}]

    records, errors = [], []
    for idx, raw in enumerate(df.to_dict(orient="records")):
        row_num = idx + 2
        get = lambda f: _value(raw, colmap.get(f))  # noqa: E731
        name = get("supplier_name")
        if not name:
            errors.append({"row": row_num, "error": "Missing company name."})
            continue

        gstin = clean_gstin(get("gstin"))
        enterprise_type = get("enterprise_type")
        year = _number(get("year_established"))
        if year and year > 3000:      # a full date was supplied; keep the year only
            year = None
        supplier = {
            "supplier_name": str(name),
            "contact_email": get("contact_email"),
            "contact_phone": str(get("contact_phone")) if get("contact_phone") else None,
            "website": get("website"),
            "address": get("address"),
            "city": get("city"),
            "district": get("district"),
            "state": get("state") or state_from_gstin(gstin),
            "pincode": str(get("pincode")) if get("pincode") else None,
            "gstin": gstin,
            "udyam_number": clean_udyam(get("udyam_number")),
            "enterprise_type": str(enterprise_type).lower() if enterprise_type else None,
            "business_type": str(get("business_type")).lower() if get("business_type") else None,
            "industries": _list(get("industries")),
            "certifications": _list(get("certifications")),
            "year_established": int(year) if year else None,
            "latitude": _number(get("latitude")),
            "longitude": _number(get("longitude")),
            "source": source,
            "source_ref": get("source_ref"),
        }
        listing = None
        if get("product_name"):
            listing = {
                "product_name": str(get("product_name")),
                "category": get("category"),
                "hsn_code": str(get("hsn_code")) if get("hsn_code") else None,
                "price": _number(get("price")),
                "price_unit": get("price_unit"),
                "moq": _number(get("moq")),
                "moq_unit": get("moq_unit"),
                "source": source,
                "source_url": get("source_url"),
            }
        records.append({"supplier": supplier, "listing": listing})
    return records, errors
