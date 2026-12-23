from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Request, status
from sqlalchemy.orm import Session
from typing import List, Dict, Any

from app.core.config import get_settings
from app.database.session import get_db
from app.models.component import Component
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
