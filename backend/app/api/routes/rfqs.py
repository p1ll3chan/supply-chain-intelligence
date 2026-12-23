from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.rfq import RFQCreate, RFQResponse
from app.schemas.quotation import QuotationCreate, QuotationResponse
from app.services.rfq_service import RFQService
from app.services.automation.adapter import MockN8nAdapter
from app.models.rfq import RFQ
from app.models.quotation import SupplierQuotation
from app.services.fx import org_currency

router = APIRouter(prefix="/rfqs", tags=["RFQs"])

# Initialize the service with the mock adapter for Phase 3
adapter = MockN8nAdapter()
rfq_service = RFQService(adapter)

@router.post("", response_model=RFQResponse, status_code=status.HTTP_201_CREATED)
def create_rfq(rfq_in: RFQCreate, db: Session = Depends(get_db)):
    """
    Create a new RFQ in DRAFT status.
    """
    try:
        new_rfq = rfq_service.create_rfq(
            db=db,
            component_id=rfq_in.component_id,
            supplier_id=rfq_in.supplier_id,
            quantity=rfq_in.quantity_requested
        )
        return new_rfq
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to create RFQ: {str(e)}")

@router.post("/{rfq_id}/send", response_model=RFQResponse)
def send_rfq(rfq_id: int, db: Session = Depends(get_db)):
    """
    Send a specific RFQ using the configured automation adapter.
    """
    try:
        updated_rfq = rfq_service.send_rfq(db, rfq_id)
        return updated_rfq
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to send RFQ: {str(e)}")

@router.post("/{rfq_id}/response", response_model=QuotationResponse, status_code=status.HTTP_201_CREATED)
def submit_quotation(rfq_id: int, quotation_in: QuotationCreate, db: Session = Depends(get_db)):
    """
    Submit a supplier quotation for a specific RFQ.
    """
    rfq = db.query(RFQ).filter(RFQ.id == rfq_id).first()
    if not rfq:
        raise HTTPException(status_code=404, detail=f"RFQ {rfq_id} not found.")

    quotation = SupplierQuotation(
        rfq_id=rfq_id,
        supplier_id=rfq.supplier_id,
        price=quotation_in.price,
        currency=quotation_in.currency or org_currency(db),
        lead_time_days=quotation_in.lead_time_days,
        quality_score=quotation_in.quality_score,
        moq=quotation_in.moq,
        financial_stability_score=quotation_in.financial_stability_score,
        sustainability_score=quotation_in.sustainability_score,
        payment_terms=quotation_in.payment_terms,
        capacity_flexibility_score=quotation_in.capacity_flexibility_score,
    )
    db.add(quotation)
    db.commit()
    db.refresh(quotation)
    return quotation
