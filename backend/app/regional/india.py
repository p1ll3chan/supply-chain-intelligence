"""India: GST/HSN, GSTIN and Udyam, MSMED Act payment limits, Indian law and arbitration."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Optional

from app.regional.base import RegionalRules

MSME_TYPES = {"micro", "small"}   # MSMED Act s.15-16 protect micro and small enterprises

# GST rates (%) by HSN prefix, only for codes whose rate is well established. The longest
# matching prefix wins. Anything not listed gets no estimate rather than a guessed rate:
# rates differ widely by item (and changed in the 2025 rationalisation), so a wrong figure
# on a purchase order is worse than none.
GST_RATES_BY_HSN = {
    "5208": Decimal("5"), "5209": Decimal("5"), "5210": Decimal("5"), "5211": Decimal("5"),
    "5212": Decimal("5"),                                   # woven cotton fabrics
    "8532": Decimal("18"),   # capacitors
    "8533": Decimal("18"),   # resistors
    "8536": Decimal("18"),   # connectors, switches (low voltage)
    "8542": Decimal("18"),   # integrated circuits
}


class IndiaRules(RegionalRules):
    code = "IN"
    classification_label = "HSN"
    tax_name = "GST"

    def supplier_ids(self, supplier) -> List[str]:
        ids = []
        if supplier.gstin:
            ids.append(f"GSTIN: {supplier.gstin}")
        if supplier.udyam_number:
            ids.append(f"Udyam Registration: {supplier.udyam_number}")
        return ids

    def buyer_ids(self, buyer) -> List[str]:
        return [f"GSTIN: {buyer.gstin}"] if buyer is not None and buyer.gstin else []

    def verification_note(self) -> str:
        return "no GSTIN/Udyam registration on file"

    def tax_rate_pct(self, classification_code: Optional[str], terms: Dict[str, Any]) -> Optional[Decimal]:
        """GST %: an explicit gst_rate_pct (or tax_rate_pct) in the terms, else the HSN table, else None."""
        explicit = terms.get("gst_rate_pct", terms.get("tax_rate_pct"))
        if explicit is not None:
            return Decimal(str(explicit))
        code = (classification_code or "").replace(" ", "").replace(".", "")
        for length in range(len(code), 3, -1):
            if code[:length] in GST_RATES_BY_HSN:
                return GST_RATES_BY_HSN[code[:length]]
        return None

    def rfq_price_request(self) -> str:
        return "Unit price (excluding GST) and applicable GST rate"

    def price_tax_clause(self) -> str:
        return "exclusive of GST, which will be charged at the applicable rate on a valid tax invoice"

    def no_rate_line(self, classification_code: Optional[str]) -> str:
        return f"GST: charged at the applicable rate for HSN {classification_code or '(not given)'} on the tax invoice"

    def untaxed_total_label(self) -> str:
        return "Total (excl. GST)"

    def payment_terms(self, supplier, requested_days: int) -> str:
        if (supplier.enterprise_type or "").lower() in MSME_TYPES:
            days = min(requested_days, 45)
            status = (f"is a {supplier.enterprise_type} enterprise registered under Udyam number {supplier.udyam_number}"
                      if supplier.udyam_number else
                      f"has stated it is a {supplier.enterprise_type} enterprise (Udyam number to be provided before signing)")
            return (f"Payment within {days} days of acceptance of goods. The Supplier {status}; payment will not "
                    "exceed 45 days as required by Section 15 of the MSMED Act, 2006.")
        return f"Payment within {requested_days} days of acceptance of goods and receipt of a valid GST tax invoice."

    def quality_standards(self) -> str:
        return "applicable BIS/ISO standards"

    def dispatch_details(self) -> str:
        return "dispatch details (vehicle number, e-way bill, live location link)"

    def governing_law(self, jurisdiction: str) -> str:
        return "laws of India"

    def arbitration(self, jurisdiction: str) -> str:
        return ("Arbitration by a sole arbitrator under the Arbitration and Conciliation Act, 1996, seated at "
                f"{jurisdiction}, in English. Governing law: laws of India.")
