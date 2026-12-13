"""Multi-source discovery: ask every provider, merge into the registry, link to the material."""
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.services.sourcing.providers import SourcingProvider, default_providers
from app.services.sourcing.registry import add_listing, upsert_supplier


class SourcingService:
    def __init__(self, providers: Optional[List[SourcingProvider]] = None):
        self.providers = providers if providers is not None else default_providers()

    def discover_for_component(self, db: Session, component_id: int, state: Optional[str] = None,
                               limit: int = 20) -> Dict[str, Any]:
        component = db.query(Component).filter(Component.id == component_id).first()
        if not component:
            raise ValueError(f"Component with ID {component_id} not found.")

        found: Dict[int, Dict[str, Any]] = {}
        provider_errors = []
        for provider in self.providers:
            try:
                candidates = provider.search(db, component.component_name, component.component_category,
                                             industry=component.industry, state=state, limit=limit)
            except Exception as exc:  # one failing source must not block the others
                provider_errors.append({"provider": provider.name, "error": str(exc)})
                continue
            for cand in candidates:
                if "supplier_id" in cand:
                    supplier = db.get(Supplier, cand["supplier_id"])
                else:
                    supplier, _ = upsert_supplier(db, cand["supplier"])
                    if cand.get("listing"):
                        add_listing(db, supplier, cand["listing"])
                prev = found.get(supplier.id)
                if prev is None or cand["confidence"] > prev["confidence"]:
                    found[supplier.id] = {"supplier": supplier, "confidence": cand["confidence"],
                                          "provider": cand["provider"]}

        links = []
        for item in sorted(found.values(), key=lambda x: x["confidence"], reverse=True)[:limit]:
            supplier = item["supplier"]
            link = db.query(SupplierComponent).filter_by(supplier_id=supplier.id, component_id=component_id).first()
            if link is None:
                link = SupplierComponent(supplier_id=supplier.id, component_id=component_id)
                db.add(link)
            link.confidence_score = max(link.confidence_score or 0.0, item["confidence"])
            link.discovery_source = item["provider"]
            link.verification_status = "verified" if supplier.is_verified else (link.verification_status or "pending")
            links.append(link)
        db.commit()
        for link in links:
            db.refresh(link)
        return {"links": links, "provider_errors": provider_errors}
