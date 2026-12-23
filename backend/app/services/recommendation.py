"""
Buyer-perspective supplier recommendation.

Ranks the suppliers linked to a material using what *this buyer* cares about:
  1. hard constraints remove suppliers (distance, certifications, verified-only)
  2. six metrics are normalised to 0..100 across the remaining suppliers
  3. the buyer's priorities weight them; soft preferences add small bonuses
  4. RAG retrieves evidence from supplier documents using the buyer's own words,
     and risk language in that evidence lowers the score
Each result explains itself and says which metrics were estimated rather than quoted.
"""
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.regional import rules_for_current_org

from app.models.buyer import BuyerProfile
from app.models.component import Component
from app.models.purchase_order import PurchaseOrder, POStatus
from app.models.quotation import SupplierQuotation
from app.models.rfq import RFQ
from app.models.shipment import Shipment
from app.models.supplier import Supplier, SupplierComponent, SupplierListing
from app.services.embedding import EmbeddingProvider
from app.services.geo import road_distance_km
from app.services.sourcing.normalize import tokens
from app.services.vector_search import search_similar_chunks

DEFAULT_PRIORITIES = {"cost": 0.25, "speed": 0.2, "quality": 0.2, "reliability": 0.2,
                      "proximity": 0.1, "sustainability": 0.05}
METRIC_FOR_PRIORITY = {"cost": "price", "speed": "lead_time", "quality": "quality",
                       "reliability": "reliability", "proximity": "distance", "sustainability": "sustainability"}
LOWER_IS_BETTER = {"price", "lead_time", "distance"}

RISK_TERMS = {
    "delay": 4, "delayed": 4, "late delivery": 5, "strike": 6, "shutdown": 7, "fire": 7, "flood": 6,
    "insolvency": 10, "bankrupt": 10, "default": 6, "penalty": 4, "recall": 7, "rejected": 4,
    "quality issue": 6, "defect": 5, "blacklisted": 10, "debarred": 10, "fraud": 10, "gst cancelled": 10,
}
MSME_TYPES = {"micro", "small", "medium"}
ROAD_KM_PER_DAY = 400.0
DEFAULT_PRODUCTION_DAYS = 7


def _normalise_priorities(raw: Optional[Dict[str, float]]) -> Dict[str, float]:
    p = {k: max(0.0, float((raw or {}).get(k, 0.0))) for k in DEFAULT_PRIORITIES}
    total = sum(p.values())
    if total == 0:
        return dict(DEFAULT_PRIORITIES)
    return {k: v / total for k, v in p.items()}


def _latest_quote(db: Session, supplier_id: int, component_id: int) -> Optional[SupplierQuotation]:
    return (db.query(SupplierQuotation).join(RFQ)
            .filter(SupplierQuotation.supplier_id == supplier_id, RFQ.component_id == component_id)
            .order_by(SupplierQuotation.received_at.desc(), SupplierQuotation.id.desc()).first())


def _best_listing(db: Session, supplier_id: int, component: Component) -> Optional[SupplierListing]:
    want = tokens(component.component_name) | tokens(component.component_category)
    best, best_score = None, 0.0
    for l in db.query(SupplierListing).filter(SupplierListing.supplier_id == supplier_id).all():
        score = len(want & tokens(f"{l.product_name} {l.category or ''}"))
        if score > best_score:
            best, best_score = l, score
    return best


def _delivery_track_record(db: Session, supplier_id: int) -> Optional[float]:
    """Share of this supplier's tracked deliveries that arrived by the required date."""
    rows = (db.query(PurchaseOrder, Shipment).join(Shipment, Shipment.purchase_order_id == PurchaseOrder.id)
            .filter(PurchaseOrder.supplier_id == supplier_id, PurchaseOrder.status == POStatus.DELIVERED,
                    Shipment.arrived_at.isnot(None)).all())
    if not rows:
        return None
    on_time = 0
    for po, sh in rows:
        arrived, required = sh.arrived_at, po.required_inventory_date
        if arrived.tzinfo is None or required.tzinfo is None:
            arrived, required = arrived.replace(tzinfo=None), required.replace(tzinfo=None)
        on_time += arrived <= required
    return on_time / len(rows)


def _has_cert(supplier: Supplier, cert: str) -> bool:
    c = cert.lower().replace(" ", "")
    return any(c in (x or "").lower().replace(" ", "") for x in (supplier.certifications or []))


def _risk_from_evidence(chunks: List[Dict[str, Any]]) -> Dict[str, Any]:
    flags, penalty = [], 0
    for ch in chunks:
        text = (ch.get("content") or "").lower()
        for term, weight in RISK_TERMS.items():
            # skip "delay" when "delayed" is already counted, and vice versa
            if term in text and not any(term in f or f in term for f in flags):
                flags.append(term)
                penalty += weight
    return {"flags": flags, "penalty": min(penalty, 25)}


def recommend_suppliers(db: Session, component_id: int, buyer: Optional[BuyerProfile],
                        embedding_provider: EmbeddingProvider, query: Optional[str] = None,
                        top_n: int = 10) -> Dict[str, Any]:
    component = db.query(Component).filter(Component.id == component_id).first()
    if not component:
        raise ValueError(f"Component with ID {component_id} not found.")

    priorities = _normalise_priorities(buyer.priorities if buyer else None)
    links = db.query(SupplierComponent).filter(SupplierComponent.component_id == component_id).all()
    rag_query = " ".join(p for p in (query, buyer.requirements_notes if buyer else None,
                                     component.component_name, component.component_category) if p)

    excluded, rows = [], []
    for link in links:
        s = link.supplier
        reasons = []
        distance = None
        if buyer and buyer.delivery_latitude is not None and s.latitude is not None:
            distance = road_distance_km(s.latitude, s.longitude, buyer.delivery_latitude, buyer.delivery_longitude)
        if buyer:
            if buyer.max_distance_km and distance is not None and distance > buyer.max_distance_km:
                reasons.append(f"{distance:.0f} km away, limit is {buyer.max_distance_km:.0f} km")
            missing = [c for c in (buyer.required_certifications or []) if not _has_cert(s, c)]
            if missing:
                reasons.append(f"missing certification: {', '.join(missing)}")
            if buyer.verified_only and not s.is_verified:
                reasons.append(rules_for_current_org(db).verification_note())
        if reasons:
            excluded.append({"supplier_id": s.id, "supplier_name": s.supplier_name, "reasons": reasons})
            continue

        quote = _latest_quote(db, s.id, component_id)
        listing = _best_listing(db, s.id, component)
        estimated = []

        price = quote.price if quote else (listing.price if listing and listing.price else None)
        if not quote and price is not None:
            estimated.append("price (marketplace listing, not a quote)")
        price_currency = (quote.currency if quote else listing.currency) if price is not None else None

        if quote:
            lead_time = float(quote.lead_time_days)
        else:
            transit = (distance / ROAD_KM_PER_DAY) if distance is not None else 3.0
            lead_time = DEFAULT_PRODUCTION_DAYS + transit
            estimated.append("lead time")

        if quote:
            quality = quote.quality_score * 10 if quote.quality_score <= 10 else quote.quality_score
        else:
            quality = min(90.0, 50.0 + 10.0 * len(s.certifications or []))
            estimated.append("quality (from certifications)")

        track = _delivery_track_record(db, s.id)
        if track is not None:
            reliability = track * 100
        else:
            reliability = 40.0 + 40.0 * (link.confidence_score or 0) + (15.0 if s.is_verified else 0.0)
            estimated.append("reliability (no delivery history yet)")

        if quote:
            sustainability = quote.sustainability_score * 10 if quote.sustainability_score <= 10 else quote.sustainability_score
        else:
            sustainability = 70.0 if _has_cert(s, "ISO 14001") else 40.0
            estimated.append("sustainability")

        evidence = search_similar_chunks(db=db, query=rag_query, embedding_provider=embedding_provider,
                                         supplier_id=s.id, top_k=2)
        rows.append({
            "supplier": s, "link": link, "quote": quote, "listing": listing, "estimated": estimated,
            "price_currency": price_currency,
            "metrics": {"price": price, "lead_time": lead_time, "quality": quality, "reliability": reliability,
                        "distance": distance, "sustainability": sustainability},
            "evidence": evidence, "risk": _risk_from_evidence(evidence),
        })

    _comparable_prices(db, rows)

    # Normalise each metric to 0..100 across candidates (missing value -> neutral 50)
    for metric in ("price", "lead_time", "quality", "reliability", "distance", "sustainability"):
        values = [r["metrics"][metric] for r in rows if r["metrics"][metric] is not None]
        lo, hi = (min(values), max(values)) if values else (0, 0)
        for r in rows:
            v = r["metrics"][metric]
            if v is None:
                score = 50.0
            elif metric in ("quality", "reliability", "sustainability"):
                score = max(0.0, min(100.0, v))
            elif hi == lo:
                score = 100.0
            elif metric in LOWER_IS_BETTER:
                score = 100.0 * (hi - v) / (hi - lo)
            else:
                score = 100.0 * (v - lo) / (hi - lo)
            r.setdefault("scores", {})[metric] = round(score, 2)

    preferred_states = {x.lower() for x in (buyer.preferred_states or [])} if buyer else set()
    results = []
    for r in rows:
        s = r["supplier"]
        weighted = sum(priorities[p] * r["scores"][METRIC_FOR_PRIORITY[p]] for p in priorities)
        bonuses = {}
        if preferred_states and (s.state or "").lower() in preferred_states:
            bonuses["preferred_state"] = 5.0
        if buyer and buyer.prefer_msme and (s.enterprise_type or "").lower() in MSME_TYPES:
            bonuses["msme"] = 5.0
        final = max(0.0, min(100.0, weighted + sum(bonuses.values()) - r["risk"]["penalty"]))
        results.append({
            "supplier_id": s.id,
            "supplier_name": s.supplier_name,
            "location": s.location,
            "state": s.state,
            "enterprise_type": s.enterprise_type,
            "is_verified": s.is_verified,
            "certifications": s.certifications or [],
            "final_score": round(final, 2),
            "metric_scores": r["scores"],
            "raw_metrics": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in r["metrics"].items()},
            "has_quotation": r["quote"] is not None,
            "listing": ({"product_name": r["listing"].product_name, "price": r["listing"].price,
                         "price_unit": r["listing"].price_unit, "moq": r["listing"].moq,
                         "source": r["listing"].source} if r["listing"] else None),
            "bonuses": bonuses,
            "risk_flags": r["risk"]["flags"],
            "risk_penalty": r["risk"]["penalty"],
            "estimated_metrics": r["estimated"],
            "evidence": [{"document_id": e.get("document_id"), "title": e.get("document_title"),
                          "snippet": (e.get("content") or "")[:240], "similarity": round(e.get("similarity", 0.0), 4)}
                         for e in r["evidence"]],
            "explanation": _explain(r, priorities, bonuses),
        })
    results.sort(key=lambda x: x["final_score"], reverse=True)
    for i, res in enumerate(results, 1):
        res["rank"] = i

    return {
        "component_id": component.id,
        "component_name": component.component_name,
        "buyer_profile_id": buyer.id if buyer else None,
        "priorities_used": {k: round(v, 3) for k, v in priorities.items()},
        "rag_query": rag_query,
        "recommendations": results[:top_n],
        "excluded": excluded,
    }


def _explain(row: Dict[str, Any], priorities: Dict[str, float], bonuses: Dict[str, float]) -> str:
    labels = {"price": "price", "lead_time": "lead time", "quality": "quality", "reliability": "reliability",
              "distance": "distance to you", "sustainability": "sustainability"}
    # contribution of each metric to the final score, for what this buyer weights
    contrib = sorted(((priorities[p] * row["scores"][METRIC_FOR_PRIORITY[p]], METRIC_FOR_PRIORITY[p])
                      for p in priorities if priorities[p] > 0), reverse=True)
    strong = [labels[m] for _, m in contrib if row["scores"][m] >= 70][:2]
    weak = [labels[m] for _, m in sorted(contrib, key=lambda x: row["scores"][x[1]])
            if row["scores"][m] < 40 and priorities[[p for p in priorities if METRIC_FOR_PRIORITY[p] == m][0]] >= 0.1][:2]
    parts = []
    if strong:
        parts.append("Strong on " + " and ".join(strong) + ", which you weight highly")
    if weak:
        parts.append("weaker on " + " and ".join(weak))
    if bonuses:
        parts.append("matches your preference for " + " and ".join(
            {"preferred_state": "your preferred states", "msme": "MSME suppliers"}[b] for b in bonuses))
    if row["risk"]["flags"]:
        parts.append("documents mention: " + ", ".join(row["risk"]["flags"]))
    if row["estimated"]:
        parts.append("estimated (request a quote to confirm): " + ", ".join(row["estimated"]))
    return ("; ".join(parts) + ".") if parts else "Average across your priorities."


def _comparable_prices(db: Session, rows) -> None:
    """Make prices comparable for ranking. All in one currency: compare as they are. Mixed:
    convert into the organization's currency at today's recorded rate; a price with no rate is
    left out (neutral score) and the row says why. Ranking only: nothing here is stored."""
    from datetime import date
    from app.services.fx import find_rate, org_currency
    currencies = {r["price_currency"] for r in rows if r["metrics"]["price"] is not None}
    if len(currencies) <= 1:
        for r in rows:
            if r["metrics"]["price"] is not None:
                r["metrics"]["price"] = float(r["metrics"]["price"])
        return
    target, today = org_currency(db), date.today()
    for r in rows:
        if r["metrics"]["price"] is None:
            continue
        found = find_rate(db, r["price_currency"], target, today)
        if found is None:
            r["metrics"]["price"] = None
            r["estimated"].append(f"price left out (quoted in {r['price_currency']}, no exchange rate to {target})")
        else:
            r["metrics"]["price"] = float(r["metrics"]["price"] * found[0])
