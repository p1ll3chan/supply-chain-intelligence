from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, status
from sqlalchemy.orm import Session
from typing import List, Dict, Any

from app.database.session import get_db
from app.models.component import Component
from app.schemas.component import ComponentResponse, ComponentCreate
from app.services.excel_parser import parse_components_excel

router = APIRouter(prefix="/components", tags=["Components"])

@router.post("/import", response_model=List[ComponentResponse], status_code=status.HTTP_201_CREATED)
async def import_components(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    Import components from an Excel file.
    Expects columns: component_name, component_category, quantity_required, unit, required_date.
    """
    if not file.filename.endswith('.xlsx') and not file.filename.endswith('.xls'):
        raise HTTPException(status_code=400, detail="Invalid file format. Please upload an Excel file (.xlsx or .xls).")

    content = await file.read()
    valid_components_schemas, errors = parse_components_excel(content)

    if errors:
        # If there are any errors, we reject the whole file to ensure data integrity
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Validation errors found in the uploaded file.", "errors": errors}
        )

    if not valid_components_schemas:
        raise HTTPException(status_code=400, detail="The uploaded file contains no valid components.")

    # Save to database
    db_components = []
    for schema in valid_components_schemas:
        db_item = Component(**schema.model_dump())
        db.add(db_item)
        db_components.append(db_item)
    
    db.commit()
    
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
