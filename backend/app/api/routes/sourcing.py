from typing import List, Optional

from app.billing import PlanLimitReached
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.supplier import Supplier
from app.schemas.platform import ImportResult, SupplierProfileResponse
from app.schemas.supplier import SupplierComponentResponse
from app.services.sourcing.importers import SUPPORTED_SOURCES, parse_supplier_records, read_table
from app.services.sourcing.registry import import_records
from app.services.sourcing.service import SourcingService

router = APIRouter(prefix="/sourcing", tags=["Sourcing"])

MAX_IMPORT_BYTES = 10 * 1024 * 1024


@router.post("/import", response_model=ImportResult, status_code=status.HTTP_201_CREATED)
async def import_suppliers(source: str = Form(...), file: UploadFile = File(...), db: Session = Depends(get_db)):
    """
    Import suppliers (and product listings) from a file exported from IndiaMART, TradeIndia, GeM,
    a Udyam/MSME dataset, or your own vendor master (source=manual). CSV or Excel.
    """
    source = source.lower().strip()
    if source not in SUPPORTED_SOURCES:
        raise HTTPException(400, f"source must be one of: {', '.join(sorted(SUPPORTED_SOURCES))}")
    content = await file.read()
    if len(content) > MAX_IMPORT_BYTES:
        raise HTTPException(413, "File too large (10 MB max).")
    try:
        df = read_table(content, file.filename or "")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except PlanLimitReached:
        raise                                   # 402, handled app-wide
    except Exception as e:
        raise HTTPException(400, f"Could not read file: {e}")
    records, errors = parse_supplier_records(df, source)
    if not records:
        raise HTTPException(400, {"message": "No valid supplier rows.", "errors": errors})
    stats = import_records(db, records)
    return ImportResult(source=source, rows_read=len(df), errors=errors, **stats)


@router.post("/components/{component_id}/discover", response_model=List[SupplierComponentResponse],
             status_code=status.HTTP_201_CREATED)
def discover(component_id: int, state: Optional[str] = None, db: Session = Depends(get_db)):
    """Search every configured source (catalog, Udyam open data, demo) and link matches to the material."""
    try:
        return SourcingService().discover_for_component(db, component_id, state=state)["links"]
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.get("/suppliers", response_model=List[SupplierProfileResponse])
def search_suppliers(q: Optional[str] = None, state: Optional[str] = None, industry: Optional[str] = None,
                     verified: Optional[bool] = None, skip: int = 0, limit: int = 50, db: Session = Depends(get_db)):
    query = db.query(Supplier)
    if q:
        query = query.filter(Supplier.supplier_name.ilike(f"%{q}%"))
    if state:
        query = query.filter(Supplier.state.ilike(state))
    if verified is not None:
        query = query.filter(Supplier.is_verified == verified)
    rows = query.order_by(Supplier.supplier_name).all()
    if industry:
        ind = industry.lower()
        rows = [s for s in rows if any(ind in (i or "").lower() for i in (s.industries or []))]
    return rows[skip: skip + min(limit, 200)]


@router.get("/suppliers/{supplier_id}", response_model=SupplierProfileResponse)
def get_supplier(supplier_id: int, db: Session = Depends(get_db)):
    s = db.get(Supplier, supplier_id)
    if not s:
        raise HTTPException(404, f"Supplier {supplier_id} not found.")
    return s
