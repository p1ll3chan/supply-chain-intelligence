"""The generic rulebook, used unless a country module applies."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Optional


class RegionalRules:
    code = "generic"
    classification_label = "HS code"          # Harmonized System, the international customs code
    tax_name = "Tax"

    # --- parties -------------------------------------------------------------------------
    def supplier_ids(self, supplier) -> List[str]:
        """Registration lines printed under a supplier's name."""
        ids = []
        if getattr(supplier, "tax_id", None):
            ids.append(f"Tax ID: {supplier.tax_id}")
        return ids

    def buyer_ids(self, buyer) -> List[str]:
        return [f"Tax ID: {buyer.tax_id}"] if buyer is not None and getattr(buyer, "tax_id", None) else []

    def verification_note(self) -> str:
        """Why an unverified supplier was excluded when the buyer wants verified suppliers only."""
        return "no business registration on file"

    # --- tax -----------------------------------------------------------------------------
    def tax_rate_pct(self, classification_code: Optional[str], terms: Dict[str, Any]) -> Optional[Decimal]:
        """Estimated tax % for a line. Generic: only a rate the user gave explicitly."""
        rate = terms.get("tax_rate_pct")
        return Decimal(str(rate)) if rate is not None else None

    def rfq_price_request(self) -> str:
        return "Unit price (excluding taxes) and the taxes that will apply"

    def price_tax_clause(self) -> str:
        return "exclusive of taxes, which will be charged as applicable on a valid invoice"

    def untaxed_total_label(self) -> str:
        return f"Total (excl. {self.tax_name.lower()})"

    def no_rate_line(self, classification_code: Optional[str]) -> str:
        return "Taxes: charged as applicable on the invoice"

    # --- commercial and legal ------------------------------------------------------------
    def payment_terms(self, supplier, requested_days: int) -> str:
        return f"Payment within {requested_days} days of acceptance of goods and receipt of a valid invoice."

    def quality_standards(self) -> str:
        return "applicable national and international (ISO) standards"

    def dispatch_details(self) -> str:
        return "dispatch details (carrier, tracking or vehicle number, live location link)"

    def governing_law(self, jurisdiction: str) -> str:
        return f"the laws applicable at {jurisdiction}"

    def arbitration(self, jurisdiction: str) -> str:
        return (f"Arbitration by a sole arbitrator under rules agreed by the parties, seated at {jurisdiction}, "
                f"in English. Governing law: {self.governing_law(jurisdiction)}.")
