"""
Discovery providers. Each one answers: "who can supply this material?"

  CatalogProvider      searches suppliers and listings already imported (IndiaMART/TradeIndia/GeM exports...)
  DataGovUdyamProvider queries an Udyam/MSME dataset on data.gov.in's open-data API
  DemoIndiaProvider    fictional multi-industry suppliers for demos and tests

Providers return candidate dicts: {"supplier": {...}, "listing": {...}|None, "confidence": 0..1, "provider": str}
"""
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.supplier import Supplier, SupplierListing
from app.services.sourcing.normalize import tokens


class SourcingProvider(ABC):
    name: str = "base"

    @abstractmethod
    def search(self, db: Session, material: str, category: str, industry: Optional[str] = None,
               state: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        ...


def _match_score(query_tokens: set, text: str) -> float:
    t = tokens(text)
    if not query_tokens or not t:
        return 0.0
    return len(query_tokens & t) / len(query_tokens)


class CatalogProvider(SourcingProvider):
    """Search the local supplier catalog built from imports."""
    name = "catalog"

    def search(self, db, material, category, industry=None, state=None, limit=20):
        q_material = tokens(material)
        q_category = tokens(category)
        results: Dict[int, Dict[str, Any]] = {}

        for listing in db.query(SupplierListing).all():
            score = 0.7 * _match_score(q_material, listing.product_name) + \
                0.3 * _match_score(q_category, f"{listing.category or ''} {listing.product_name}")
            if score < 0.3:
                continue
            prev = results.get(listing.supplier_id)
            if prev is None or score > prev["confidence"]:
                results[listing.supplier_id] = {"supplier_id": listing.supplier_id, "listing_id": listing.id,
                                                "confidence": round(min(score, 1.0), 3), "provider": self.name}

        # Suppliers whose declared industries match, even without a product listing
        if industry or q_category:
            want = tokens(industry or "") | q_category
            for s in db.query(Supplier).filter(Supplier.industries.isnot(None)).all():
                if s.id in results:
                    continue
                overlap = _match_score(want, " ".join(s.industries or []))
                if overlap >= 0.5:
                    results[s.id] = {"supplier_id": s.id, "listing_id": None,
                                     "confidence": round(0.4 * overlap, 3), "provider": self.name}

        ranked = sorted(results.values(), key=lambda r: r["confidence"], reverse=True)
        if state:
            ids = {s.id for s in db.query(Supplier).filter(Supplier.state.ilike(state)).all()}
            ranked = [r for r in ranked if r["supplier_id"] in ids] + [r for r in ranked if r["supplier_id"] not in ids]
        return ranked[:limit]


class DataGovUdyamProvider(SourcingProvider):
    """
    Udyam registrations from data.gov.in (Open Government Data platform).
    Needs DATA_GOV_IN_API_KEY (free signup) and DATA_GOV_IN_UDYAM_RESOURCE_ID (the dataset's resource id).
    Udyam data is company-level: it tells you who manufactures in a sector, not product stock or prices.
    """
    name = "udyam"
    BASE_URL = "https://api.data.gov.in/resource/{resource_id}"

    def __init__(self, api_key: str, resource_id: str, client: Optional[httpx.Client] = None):
        self.api_key = api_key
        self.resource_id = resource_id
        self.client = client or httpx.Client(timeout=15)

    def search(self, db, material, category, industry=None, state=None, limit=20):
        params = {"api-key": self.api_key, "format": "json", "limit": limit}
        if state:
            params["filters[state]"] = state.upper()
        resp = self.client.get(self.BASE_URL.format(resource_id=self.resource_id), params=params)
        resp.raise_for_status()
        want = tokens(f"{material} {category} {industry or ''}")
        out = []
        for rec in resp.json().get("records", []):
            lower = {k.lower(): v for k, v in rec.items()}
            name = lower.get("enterprise_name") or lower.get("name_of_enterprise") or lower.get("name")
            if not name:
                continue
            activity = " ".join(str(v) for k, v in lower.items() if "nic" in k or "activity" in k)
            score = _match_score(want, activity)
            if want and score == 0:
                continue
            out.append({
                "supplier": {
                    "supplier_name": name,
                    "state": (lower.get("state") or "").title() or None,
                    "district": (lower.get("district") or "").title() or None,
                    "udyam_number": lower.get("udyam_registration_number") or lower.get("udyam_number"),
                    "enterprise_type": (lower.get("enterprise_type") or lower.get("category") or "").lower() or None,
                    "industries": [activity] if activity else None,
                    "source": "udyam",
                },
                "listing": None,
                "confidence": round(0.3 + 0.5 * score, 3),
                "provider": self.name,
            })
        return out


# Fictional suppliers spanning several industries. Names are invented; do not present them as real.
DEMO_SUPPLIERS = [
    ("Demo Steelworks Ludhiana", "Ludhiana", "Punjab", ["Metals", "Automotive", "Construction"], "medium",
     [("MS Steel Sheet 2mm", "Metals", "7208", 62.0, "kg", 1000)], ["ISO 9001", "BIS"]),
    ("Demo Fabrics Tiruppur", "Tiruppur", "Tamil Nadu", ["Textiles", "Apparel"], "small",
     [("Cotton Fabric 180 GSM", "Textiles", "5208", 145.0, "metre", 500),
      ("Polyester Yarn", "Textiles", "5402", 210.0, "kg", 200)], ["OEKO-TEX", "GOTS"]),
    ("Demo Polymers Vadodara", "Vadodara", "Gujarat", ["Plastics", "Packaging", "Chemicals"], "medium",
     [("HDPE Granules", "Plastics", "3901", 98.0, "kg", 2000),
      ("Food Grade PET Bottles 500ml", "Packaging", "3923", 4.2, "piece", 10000)], ["ISO 9001", "FSSAI"]),
    ("Demo Packaging Pune", "Pune", "Maharashtra", ["Packaging", "FMCG"], "small",
     [("Corrugated Boxes 5 Ply", "Packaging", "4819", 28.0, "piece", 1000)], ["ISO 9001"]),
    ("Demo Auto Components Chennai", "Chennai", "Tamil Nadu", ["Automotive", "Metals"], "large",
     [("Forged Steel Flange", "Automotive", "7307", 340.0, "piece", 200)], ["IATF 16949", "ISO 14001"]),
    ("Demo Electronics Noida", "Noida", "Uttar Pradesh", ["Electronics", "Semiconductor", "Passive"], "small",
     [("SMD Resistor 10k 0603", "Passive", "8533", 0.12, "piece", 5000),
      ("Microcontroller 32-bit", "Semiconductor", "8542", 95.0, "piece", 100)], ["ISO 9001", "RoHS"]),
    ("Demo Cement & Aggregates Raipur", "Raipur", "Chhattisgarh", ["Construction", "Cement"], "medium",
     [("OPC 53 Grade Cement", "Construction", "2523", 380.0, "bag", 100)], ["BIS"]),
    ("Demo Agro Foods Indore", "Indore", "Madhya Pradesh", ["Food Processing", "FMCG", "Agriculture"], "micro",
     [("Soybean Oil Refined", "Food Processing", "1507", 118.0, "litre", 500)], ["FSSAI"]),
]


class DemoIndiaProvider(SourcingProvider):
    """Deterministic fictional suppliers so the full flow works without any external account."""
    name = "demo"

    def search(self, db, material, category, industry=None, state=None, limit=20):
        want = tokens(f"{material} {category} {industry or ''}")
        out = []
        for name, city, st, industries, size, products, certs in DEMO_SUPPLIERS:
            best = None
            for prod, cat, hsn, price, unit, moq in products:
                score = _match_score(want, f"{prod} {cat} {' '.join(industries)}")
                if best is None or score > best[0]:
                    best = (score, prod, cat, hsn, price, unit, moq)
            if best[0] < 0.2:
                continue
            score, prod, cat, hsn, price, unit, moq = best
            slug = name.lower().replace(" ", "").replace("&", "")
            out.append({
                "supplier": {
                    "supplier_name": name, "city": city, "state": st, "industries": industries,
                    "enterprise_type": size, "business_type": "manufacturer", "certifications": certs,
                    "contact_email": f"sales@{slug}.example.in", "website": f"https://{slug}.example.in",
                    "source": "demo",
                },
                "listing": {"product_name": prod, "category": cat, "hsn_code": hsn, "price": price,
                            "price_unit": unit, "moq": moq, "moq_unit": unit, "source": "demo"},
                "confidence": round(min(1.0, 0.4 + 0.6 * score), 3),
                "provider": self.name,
            })
        if state:
            out.sort(key=lambda c: c["supplier"]["state"].lower() != state.lower())
        return out[:limit]


def default_providers() -> List[SourcingProvider]:
    settings = get_settings()
    providers: List[SourcingProvider] = [CatalogProvider()]
    if settings.DATA_GOV_IN_API_KEY and settings.DATA_GOV_IN_UDYAM_RESOURCE_ID:
        providers.append(DataGovUdyamProvider(settings.DATA_GOV_IN_API_KEY, settings.DATA_GOV_IN_UDYAM_RESOURCE_ID))
    providers.append(DemoIndiaProvider())
    return providers
