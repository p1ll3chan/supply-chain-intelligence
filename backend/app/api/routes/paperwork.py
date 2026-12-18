from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.procurement_document import CommunicationMessage, MessageStatus, ProcurementDocument
from app.schemas.platform import (DocumentGenerate, DocumentStatusUpdate, InboundMessage, MessageApprove,
                                  MessageResponse, ProcurementDocumentResponse)
from app.services.agent.messaging import LogOnlySender, approve_message, record_inbound, send_message
from app.services.paperwork import generate_document, update_document_status

router = APIRouter(tags=["Paperwork & Communication"])
sender = LogOnlySender()


@router.post("/paperwork", response_model=ProcurementDocumentResponse, status_code=status.HTTP_201_CREATED)
def create_document(body: DocumentGenerate, db: Session = Depends(get_db)):
    try:
        return generate_document(db, body.doc_type, body.supplier_id, component_id=body.component_id,
                                 purchase_order_id=body.purchase_order_id, rfq_id=body.rfq_id,
                                 buyer_profile_id=body.buyer_profile_id, terms=body.terms, created_by="user")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/paperwork", response_model=List[ProcurementDocumentResponse])
def list_documents(supplier_id: Optional[int] = None, purchase_order_id: Optional[int] = None,
                   db: Session = Depends(get_db)):
    q = db.query(ProcurementDocument)
    if supplier_id is not None:
        q = q.filter(ProcurementDocument.supplier_id == supplier_id)
    if purchase_order_id is not None:
        q = q.filter(ProcurementDocument.purchase_order_id == purchase_order_id)
    return q.order_by(ProcurementDocument.id.desc()).all()


@router.get("/paperwork/{doc_id}", response_model=ProcurementDocumentResponse)
def get_document(doc_id: int, db: Session = Depends(get_db)):
    doc = db.get(ProcurementDocument, doc_id)
    if not doc:
        raise HTTPException(404, f"Document {doc_id} not found.")
    return doc


@router.patch("/paperwork/{doc_id}/status", response_model=ProcurementDocumentResponse)
def set_document_status(doc_id: int, body: DocumentStatusUpdate, db: Session = Depends(get_db)):
    doc = db.get(ProcurementDocument, doc_id)
    if not doc:
        raise HTTPException(404, f"Document {doc_id} not found.")
    try:
        return update_document_status(db, doc, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/messages", response_model=List[MessageResponse])
def list_messages(supplier_id: Optional[int] = None, status_filter: Optional[MessageStatus] = None,
                  purchase_order_id: Optional[int] = None, db: Session = Depends(get_db)):
    q = db.query(CommunicationMessage)
    if supplier_id is not None:
        q = q.filter(CommunicationMessage.supplier_id == supplier_id)
    if status_filter is not None:
        q = q.filter(CommunicationMessage.status == status_filter)
    if purchase_order_id is not None:
        q = q.filter(CommunicationMessage.purchase_order_id == purchase_order_id)
    return q.order_by(CommunicationMessage.id.desc()).all()


@router.post("/messages/inbound", response_model=MessageResponse, status_code=status.HTTP_201_CREATED)
def log_inbound(body: InboundMessage, db: Session = Depends(get_db)):
    """Record a supplier's reply (e.g. forwarded by an email/WhatsApp webhook)."""
    try:
        return record_inbound(db, body.supplier_id, body.body, subject=body.subject, channel=body.channel,
                              rfq_id=body.rfq_id, purchase_order_id=body.purchase_order_id)
    except ValueError as e:
        raise HTTPException(404, str(e))


def _get_message(db, message_id) -> CommunicationMessage:
    msg = db.get(CommunicationMessage, message_id)
    if not msg:
        raise HTTPException(404, f"Message {message_id} not found.")
    return msg


@router.post("/messages/{message_id}/approve", response_model=MessageResponse)
def approve(message_id: int, body: MessageApprove = MessageApprove(), db: Session = Depends(get_db)):
    try:
        return approve_message(db, _get_message(db, message_id), body=body.body, subject=body.subject)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/messages/{message_id}/send", response_model=MessageResponse)
def send(message_id: int, db: Session = Depends(get_db)):
    try:
        return send_message(db, _get_message(db, message_id), sender)
    except ValueError as e:
        raise HTTPException(400, str(e))
