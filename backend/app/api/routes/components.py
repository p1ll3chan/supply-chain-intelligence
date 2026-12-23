from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Request, status
from sqlalchemy.orm import Session
from typing import List, Dict, Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.database.session import get_db
from app.models.component import Component
from app.models.inventory import InventoryProfile
from app.services import audit
from app.schemas.component import ComponentResponse, ComponentCreate
from app.services.excel_parser import parse_components_excel
from app.storage import StorageError, discard, save_file

router = APIRouter(prefix="/components", tags=["Components"])

@router.post("/import", response_model=List[ComponentResponse], status_code=status.HTTP_201_CREATED)
async def import_components(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    Import components from an Excel file.
    Expects columns: component_name, component_category, quantity_required, unit, required_date.
    """
    if not file.filename.endswith('.xlsx') and not file.filename.endswith('.xls'):
        raise HTTPException(status_code=400, detail="Invalid file format. Please upload an Excel file (.xlsx or .xls).")

    limit = get_settings().MAX_UPLOAD_MB * 1024 * 1024
    if file.size is not None and file.size > limit:      # refuse before reading it into memory
        raise HTTPException(status_code=413, detail=f"File is larger than {get_settings().MAX_UPLOAD_MB} MB.")
    content = await file.read()
    if len(content) > limit:
        raise HTTPException(status_code=413, detail=f"File is larger than {get_settings().MAX_UPLOAD_MB} MB.")
    from app import billing
    billing.consume(db, "bom_imports_per_month")      # rolled back with the import if it fails
    valid_components_schemas, errors = parse_components_excel(content)

    if errors:
        # If there are any errors, we reject the whole file to ensure data integrity
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Validation errors found in the uploaded file.", "errors": errors}
        )

    if not valid_components_schemas:
        raise HTTPException(status_code=400, detail="The uploaded file contains no valid components.")

    # Keep the original spreadsheet with the organization's files (audit trail of what was imported)
    try:
        stored = save_file(db, "bom_import", file.filename, content,
                           file.content_type or "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           user_id=request.state.org.user.id)
    except StorageError as e:
        raise HTTPException(status_code=413
                            if "larger" in str(e) else status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))

    # Save to database
    db_components = []
    for schema in valid_components_schemas:
        db_item = Component(**schema.model_dump())
        db.add(db_item)
        db_components.append(db_item)

    try:
        db.commit()
    except Exception:
        db.rollback()
        discard(stored)
        raise
    
    # Refresh to get IDs
    for item in db_components:
        db.refresh(item)

    return db_components

@router.get("", response_model=List[ComponentResponse])
def get_components(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    """Retrieve all components."""
    return db.query(Component).offset(skip).limit(limit).all()

@router.get("/{id}", response_model=ComponentResponse)
def get_component(id: int, db: Session = Depends(get_db)):
    """Retrieve a single component by ID."""
    component = db.query(Component).filter(Component.id == id).first()
    if not component:
        raise HTTPException(status_code=404, detail="Component not found")
    return component


# --- stock levels (used by inventory-risk predictions) -----------------------------------------

class InventoryIn(BaseModel):
    current_stock: float = Field(ge=0)
    reserved_stock: float = Field(default=0, ge=0)
    safety_stock: float = Field(default=0, ge=0)
    daily_consumption: float = Field(default=0, ge=0)


class InventoryOut(InventoryIn):
    model_config = ConfigDict(from_attributes=True)
    component_id: int


def _component_or_404(db: Session, component_id: int) -> Component:
    component = db.get(Component, component_id)
    if component is None:
        raise HTTPException(status_code=404, detail="Component not found")
    return component


@router.get("/{component_id}/inventory", response_model=InventoryOut)
def get_inventory(component_id: int, db: Session = Depends(get_db)):
    _component_or_404(db, component_id)
    profile = db.query(InventoryProfile).filter(InventoryProfile.component_id == component_id).first()
    if profile is None:
        raise HTTPException(status_code=404, detail="No stock levels recorded for this component yet.")
    return profile


@router.put("/{component_id}/inventory", response_model=InventoryOut)
def set_inventory(component_id: int, body: InventoryIn, request: Request, db: Session = Depends(get_db)):
    """Record stock levels for a component; inventory-risk predictions use them."""
    _component_or_404(db, component_id)
    if body.reserved_stock > body.current_stock:
        raise HTTPException(status_code=422, detail="Reserved stock can't exceed current stock.")
    profile = db.query(InventoryProfile).filter(InventoryProfile.component_id == component_id).first()
    if profile is None:
        profile = InventoryProfile(component_id=component_id)
        db.add(profile)
    for field, value in body.model_dump().items():
        setattr(profile, field, value)
    ctx = request.state.org
    audit.record(db, "inventory.updated", organization_id=ctx.organization.id, actor_user_id=ctx.user.id,
                 entity_type="component", entity_id=component_id, details=body.model_dump(), request=request)
    db.commit()
    db.refresh(profile)
    return profile
