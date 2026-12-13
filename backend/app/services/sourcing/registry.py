"""
Supplier registry: the single place supplier records enter the database.

Deduplicates across sources so the same company seen on IndiaMART, GeM and Udyam
becomes one supplier: GSTIN first, then Udyam number, then normalised name + state.
Existing values are never overwritten with blanks; empty fields are filled in.
"""
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.supplier import Supplier, SupplierListing
from app.services.geo import geocode
from app.services.sourcing.normalize import normalize_name

_LIST_FIELDS = ("industries", "certifications")


def find_existing(db: Session, data: Dict[str, Any]) -> Optional[Supplier]:
    if data.get("gstin"):
        hit = db.query(Supplier).filter(Supplier.gstin == data["gstin"]).first()
        if hit:
            return hit
    if data.get("udyam_number"):
        hit = db.query(Supplier).filter(Supplier.udyam_number == data["udyam_number"]).first()
        if hit:
            return hit
    exact = db.query(Supplier).filter(Supplier.supplier_name == data["supplier_name"]).first()
    if exact:
        return exact
    target = normalize_name(data["supplier_name"])
    state = (data.get("state") or "").lower()
    if not target:
        return None
    for s in db.query(Supplier).filter(Supplier.supplier_name.ilike(f"%{target.split(' ')[0]}%")).all():
        if normalize_name(s.supplier_name) == target and (not state or not s.state or s.state.lower() == state):
            return s
    return None


def upsert_supplier(db: Session, data: Dict[str, Any]) -> Tuple[Supplier, bool]:
    """Insert or merge a supplier. Returns (supplier, created)."""
    data = {k: v for k, v in data.items() if v is not None}
    if data.get("latitude") is None or data.get("longitude") is None:
        point = geocode(data.get("city"), data.get("state"))
        if point:
            data.setdefault("latitude", point[0])
            data.setdefault("longitude", point[1])
    if not data.get("location") and (data.get("city") or data.get("state")):
        data["location"] = ", ".join(p for p in (data.get("city"), data.get("state")) if p)

    existing = find_existing(db, data)
    if existing is None:
        supplier = Supplier(**{k: v for k, v in data.items() if hasattr(Supplier, k)})
        if data.get("gstin") or data.get("udyam_number"):
            supplier.is_verified = True  # carries a government registration id
        db.add(supplier)
        db.flush()
        return supplier, True

    for key, value in data.items():
        if key in ("supplier_name", "source") or not hasattr(Supplier, key):
            continue
        current = getattr(existing, key)
        if key in _LIST_FIELDS:
            merged = list(dict.fromkeys((current or []) + list(value)))
            setattr(existing, key, merged)
        elif current in (None, ""):
            setattr(existing, key, value)
    if existing.gstin or existing.udyam_number:
        existing.is_verified = True
    sources = set((existing.source or "").split(",")) - {""}
    if data.get("source"):
        sources.add(data["source"])
    existing.source = ",".join(sorted(sources)) or None
    db.flush()
    return existing, False


def add_listing(db: Session, supplier: Supplier, listing: Dict[str, Any]) -> SupplierListing:
    """Add a listing unless the same product from the same source already exists (then refresh price/MOQ)."""
    existing = (
        db.query(SupplierListing)
        .filter(SupplierListing.supplier_id == supplier.id,
                SupplierListing.product_name == listing["product_name"],
                SupplierListing.source == listing.get("source"))
        .first()
    )
    if existing:
        for key in ("price", "price_unit", "moq", "moq_unit", "category", "hsn_code", "source_url"):
            if listing.get(key) is not None:
                setattr(existing, key, listing[key])
        return existing
    row = SupplierListing(supplier_id=supplier.id, **{k: v for k, v in listing.items() if v is not None})
    db.add(row)
    return row


def import_records(db: Session, records: List[Dict[str, Any]]) -> Dict[str, int]:
    created = merged = listings = 0
    for rec in records:
        supplier, was_created = upsert_supplier(db, rec["supplier"])
        created += was_created
        merged += not was_created
        if rec.get("listing"):
            add_listing(db, supplier, rec["listing"])
            listings += 1
    db.commit()
    return {"suppliers_created": created, "suppliers_merged": merged, "listings_upserted": listings}
