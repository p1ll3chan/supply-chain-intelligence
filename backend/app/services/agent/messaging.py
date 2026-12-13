"""
Supplier communication with a human in the loop.

The agent only ever creates DRAFT messages. A person approves them, then they are sent
through a MessageSender (email/WhatsApp integrations plug in here).
"""
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.models.procurement_document import (CommunicationMessage, MessageChannel, MessageDirection,
                                             MessageStatus)
from app.models.supplier import Supplier


class MessageSender(ABC):
    @abstractmethod
    def send(self, message: CommunicationMessage, supplier: Supplier) -> bool:
        ...


class LogOnlySender(MessageSender):
    """Records the message as sent without delivering it. Replace with SMTP / WhatsApp Business API."""

    def send(self, message, supplier) -> bool:
        return True


def draft_message(db: Session, supplier_id: int, body: str, subject: Optional[str] = None,
                  channel: MessageChannel = MessageChannel.EMAIL, rfq_id: Optional[int] = None,
                  purchase_order_id: Optional[int] = None, document_id: Optional[int] = None,
                  agent_run_id: Optional[int] = None) -> CommunicationMessage:
    if not db.get(Supplier, supplier_id):
        raise ValueError(f"Supplier {supplier_id} not found.")
    msg = CommunicationMessage(supplier_id=supplier_id, direction=MessageDirection.OUTBOUND, channel=channel,
                               status=MessageStatus.DRAFT, subject=subject, body=body, rfq_id=rfq_id,
                               purchase_order_id=purchase_order_id, document_id=document_id,
                               agent_run_id=agent_run_id)
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def record_inbound(db: Session, supplier_id: int, body: str, subject: Optional[str] = None,
                   channel: MessageChannel = MessageChannel.EMAIL, rfq_id: Optional[int] = None,
                   purchase_order_id: Optional[int] = None) -> CommunicationMessage:
    if not db.get(Supplier, supplier_id):
        raise ValueError(f"Supplier {supplier_id} not found.")
    msg = CommunicationMessage(supplier_id=supplier_id, direction=MessageDirection.INBOUND, channel=channel,
                               status=MessageStatus.RECEIVED, subject=subject, body=body, rfq_id=rfq_id,
                               purchase_order_id=purchase_order_id)
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def approve_message(db: Session, msg: CommunicationMessage, body: Optional[str] = None,
                    subject: Optional[str] = None) -> CommunicationMessage:
    if msg.direction != MessageDirection.OUTBOUND or msg.status != MessageStatus.DRAFT:
        raise ValueError("Only outbound DRAFT messages can be approved.")
    if body is not None:
        msg.body = body
    if subject is not None:
        msg.subject = subject
    msg.status = MessageStatus.APPROVED
    db.commit()
    db.refresh(msg)
    return msg


def send_message(db: Session, msg: CommunicationMessage, sender: MessageSender) -> CommunicationMessage:
    if msg.status != MessageStatus.APPROVED:
        raise ValueError("A message must be approved by a person before it is sent.")
    ok = sender.send(msg, db.get(Supplier, msg.supplier_id))
    msg.status = MessageStatus.SENT if ok else MessageStatus.FAILED
    msg.sent_at = datetime.now(timezone.utc) if ok else None
    db.commit()
    db.refresh(msg)
    return msg
