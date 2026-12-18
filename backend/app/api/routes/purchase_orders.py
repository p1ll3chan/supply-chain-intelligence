from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List

from app.database.session import get_db
from app.schemas.purchase_order import PurchaseOrderCreate, PurchaseOrderResponse, StatusUpdate
from app.models.quotation import SupplierQuotation
from app.models.rfq import RFQ
from app.services.purchase_order import (
    create_purchase_order,
    update_purchase_order_status,
    get_purchase_order,
    list_purchase_orders,
    delete_purchase_order,
)

router = APIRouter(prefix="/purchase-orders", tags=["Purchase Orders"])


@router.post("", response_model=PurchaseOrderResponse, status_code=status.HTTP_201_CREATED)
def create_po(po_in: PurchaseOrderCreate, db: Session = Depends(get_db)):
    """
    Create a new purchase order.
    The user makes the final decision on supplier selection.
    """
    try:
        po = create_purchase_order(
            db=db,
            component_id=po_in.component_id,
            supplier_id=po_in.supplier_id,
            quotation_id=po_in.quotation_id,
            quantity=po_in.quantity,
            unit_price=po_in.unit_price,
            required_inventory_date=po_in.required_inventory_date,
            promised_delivery_date=po_in.promised_delivery_date,
        )
        return po
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create purchase order: {str(e)}")


@router.get("", response_model=List[PurchaseOrderResponse])
def get_pos(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    """
    List all purchase orders.
    """
    return list_purchase_orders(db, skip=skip, limit=limit)


@router.get("/{po_id}", response_model=PurchaseOrderResponse)
def get_po(po_id: int, db: Session = Depends(get_db)):
    """
    Get a specific purchase order by ID.
    """
    try:
        po = get_purchase_order(db, po_id)
        return po
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{po_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_po(po_id: int, db: Session = Depends(get_db)):
    """
    Delete a purchase order.
    Only DRAFT or CANCELLED orders can be deleted.
    """
    try:
        delete_purchase_order(db, po_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/{po_id}/status", response_model=PurchaseOrderResponse)
def update_po_status(po_id: int, status_in: StatusUpdate, db: Session = Depends(get_db)):
    """
    Update the status of a purchase order.
    Validates status transitions.
    """
    try:
        po = update_purchase_order_status(db, po_id, status_in.status)
        return po
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/quotations/by-supplier/{component_id}/{supplier_id}")
def get_quotation_for_supplier(component_id: int, supplier_id: int, db: Session = Depends(get_db)):
    """
    Get the quotation for a specific supplier-component pair.
    Used by the frontend to create purchase orders after supplier selection.
    """
    rfq = (
        db.query(RFQ)
        .filter(RFQ.component_id == component_id, RFQ.supplier_id == supplier_id)
        .first()
    )
    if not rfq:
        raise HTTPException(status_code=404, detail="No RFQ found for this supplier-component pair.")

    quotation = (
        db.query(SupplierQuotation)
        .filter(SupplierQuotation.rfq_id == rfq.id)
        .first()
    )
    if not quotation:
        raise HTTPException(status_code=404, detail="No quotation found for this RFQ.")

    return {
        "quotation_id": quotation.id,
        "price": quotation.price,
        "currency": quotation.currency,
        "lead_time_days": quotation.lead_time_days,
        "quality_score": quotation.quality_score,
        "moq": quotation.moq,
    }
